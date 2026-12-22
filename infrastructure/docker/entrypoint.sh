#!/bin/sh
# Entrypoint da imagem umclique (uma imagem para web, worker e beat — PRD 9.2).
# Prepara o arranque e passa a palavra ao comando do serviço:
#   web    → gunicorn config.wsgi:application
#   worker → celery -A config worker -l info
#   beat   → celery -A config beat -l info --schedule /tmp/celerybeat-schedule
set -e

# Migrações: só um serviço deve aplicá-las (definir AUTO_MIGRATE=false no worker e no beat,
# para evitar corridas com o web). Obrigatório no primeiro arranque.
if [ "${AUTO_MIGRATE:-true}" = "true" ]; then
  echo "[entrypoint] migrate"
  python manage.py migrate --noinput
else
  echo "[entrypoint] migrate omitido (AUTO_MIGRATE=false)"
fi

# Estáticos: obrigatório em produção (WhiteNoise usa o manifesto com hash).
# `--ignore`: `static/src/input.css` é FONTE do Tailwind (contém `@import "tailwindcss"`),
# não um activo — recolhê-lo faz o post-processor do manifesto falhar em `MissingFileError`.
echo "[entrypoint] collectstatic"
python manage.py collectstatic --noinput --ignore input.css --ignore 'src/*'

# Seeds idempotentes: papéis/permissões e planos de billing.
echo "[entrypoint] seed_roles + seed_plans"
python manage.py seed_roles
python manage.py seed_plans

# Superadministrador opcional (primeiro arranque): definir DJANGO_SUPERUSER_EMAIL
# e DJANGO_SUPERUSER_PASSWORD no Easypanel. Idempotente — não repõe a password.
if [ -n "${DJANGO_SUPERUSER_EMAIL:-}" ]; then
  echo "[entrypoint] superadmin ${DJANGO_SUPERUSER_EMAIL}"
  python manage.py shell -c '
import os
from apps.accounts.models import User

email = os.environ["DJANGO_SUPERUSER_EMAIL"].strip().lower()
password = os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
full_name = os.environ.get("DJANGO_SUPERUSER_FULL_NAME", "Superadmin").strip() or "Superadmin"
user, created = User.objects.get_or_create(
    email=email,
    defaults={"full_name": full_name, "is_platform_admin": True, "is_active": True},
)
changed = False
if not created and not user.is_platform_admin:
    user.is_platform_admin = True
    changed = True
if password and (created or not user.check_password(password)):
    user.set_password(password)
    changed = True
if changed:
    user.save()
print(f"[entrypoint] superadmin {user.email} (novo={created})")
'
fi

exec "$@"
