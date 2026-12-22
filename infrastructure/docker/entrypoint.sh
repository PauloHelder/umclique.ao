#!/bin/sh
# Entrypoint da imagem umclique (uma imagem para web, worker e beat — PRD 9.2).
# Prepara o arranque e passa a palavra ao comando do serviço:
#   web    → gunicorn config.wsgi:application
#   worker → celery -A config worker -l info
#   beat   → celery -A config beat -l info --schedule /tmp/celerybeat-schedule
set -e

# Preparação de deploy: só o serviço web executa este bloco.
# Worker e beat devem arrancar com RUN_DJANGO_SETUP=false para evitar corridas
# em migrations/seeds e para não precisarem das credenciais de bootstrap.
if [ "${RUN_DJANGO_SETUP:-true}" = "true" ]; then
  # Migrações: só um serviço deve aplicá-las (AUTO_MIGRATE=false é uma salvaguarda).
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

  # Superadministrador opcional (primeiro arranque). A password é bootstrap:
  # a command só a define para uma conta nova/sem password utilizável; não a repõe
  # quando já existe uma password que o utilizador possa ter alterado.
  if [ -n "${DJANGO_SUPERUSER_EMAIL:-}" ]; then
    echo "[entrypoint] bootstrap superadmin ${DJANGO_SUPERUSER_EMAIL}"
    python manage.py bootstrap_platform_admin
  fi
else
  echo "[entrypoint] preparação Django omitida (RUN_DJANGO_SETUP=false)"
fi

exec "$@"
