# Deployment / Launch (Sprint 16)

## Arquitetura de produção (Easypanel)
Serviços (mesma imagem Docker, comandos diferentes):
- **web**: `gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3`
- **worker**: `celery -A config worker -l info`
- **beat**: `celery -A config beat -l info --schedule /tmp/celerybeat-schedule`
- **db**: PostgreSQL 16 + pgvector (`pgvector/pgvector:pg16`)
- **redis**: Redis 7

Imagem: build a partir de `infrastructure/docker/Dockerfile` (contexto raiz do repo).
A imagem é **multi-stage**: o estágio `assets` (Node) corre `npm run build` (Tailwind +
vendor) a partir das templates, para que o CSS esteja compilado **antes** de o
`collectstatic` do entrypoint gerar o manifesto WhiteNoise.

O `infrastructure/docker/entrypoint.sh` faz a preparação de deploy no `web`:
`migrate`, `collectstatic`, `seed_roles`, `seed_plans` e bootstrap opcional do superadmin.
Define `RUN_DJANGO_SETUP=false` e `AUTO_MIGRATE=false` no `worker` e no `beat`; assim
estes serviços não repetem a preparação nem correm migrations em paralelo.
Os comandos `gunicorn`/`celery` não precisam de alterações.

**Passo a passo completo:** [`infrastructure/easypanel/README.md`](../infrastructure/easypanel/README.md).

## Variáveis de ambiente (produção)
Definir no Easypanel (não commitar segredos):
- `DJANGO_SETTINGS_MODULE=config.settings.production`
- `DJANGO_SECRET_KEY=<gerar>`
- `DJANGO_DEBUG=False`
- `DJANGO_ALLOWED_HOSTS=app.bomclique.com`
- `DJANGO_CSRF_TRUSTED_ORIGINS=https://app.bomclique.com`
- `PUBLIC_BASE_URL=https://app.bomclique.com` (links públicos de cancelamento de marketing)
- `DATABASE_URL=postgresql://...`
- `REDIS_URL=redis://...`
- `CELERY_BROKER_URL=redis://...`
- `WHATSAPP_ENCRYPTION_KEY=<fernet>`
- `META_APP_SECRET`, `META_WEBHOOK_VERIFY_TOKEN`, `META_ACCESS_TOKEN` (quando aplicável)
- `SENTRY_DSN` (monitorização)
- `EMAIL_*`, `S3_*`
- `RUN_DJANGO_SETUP=true` e `AUTO_MIGRATE=true` no `web`
- `RUN_DJANGO_SETUP=false` e `AUTO_MIGRATE=false` no `worker` e `beat`
- `DJANGO_SUPERUSER_*` só temporariamente no `web`, para o primeiro bootstrap; remover
  depois de confirmar o login

## Domínio + SSL
- Domínios do projecto: aplicação em `app.bomclique.com`, painel Easypanel em
  `easypanel.bomclique.com` (apex `bomclique.com`).
- No Easypanel, associar `app.bomclique.com` ao serviço `web`.
- Activar SSL/Let's Encrypt no domínio.
- Forçar HTTPS (DJANGO/Proxy).

## Estáticos (cuidado obrigatório)
- Não montar volumes em `/app/staticfiles`: o manifesto é gerado pelo `collectstatic`
  no arranque e um volume escondê-lo-ia (site sem CSS).
- Volume permitido: `/app/media` (uploads).
- A fonte Tailwind está em `backend/frontend/src/input.css`, fora de `STATICFILES_DIRS`;
  o Docker compila-a em `backend/static/css/app.css` antes do `collectstatic`.

## Webhooks
- Endpoint Meta: `https://app.bomclique.com/webhooks/meta/whatsapp/`
- Configurar `META_WEBHOOK_VERIFY_TOKEN` e `META_APP_SECRET`.
- Garantir que serviço `web` está público e `worker` está a correr.

## Processos assíncronos
- `worker` e `beat` devem estar em serviços separados no Easypanel.
- Healthcheck web: `GET /health/`.

## Backups
- Agendar backup diário PostgreSQL (ver `docs/OPERATIONS.md` e `scripts/backup_db.sh`).
- Guardar backups fora do container (volume/object storage).
- Testar restauro periodicamente.

## Ambiente de demonstração
- Criar app/staging separado no Easypanel com DB isolada.
- Usar `DJANGO_SETTINGS_MODULE=config.settings.staging` (ou production com hosts separados).
- Carregar dados demo com utilizador admin e organização de exemplo.
- Manter credenciais Meta/WhatsApp em modo sandbox/simulado.

## Checklist de lançamento
- [ ] Migrações aplicadas (entrypoint: `python manage.py migrate`)
- [ ] `collectstatic` executado (sem 404 em CSS/JS)
- [ ] `AUTO_MIGRATE=false` definido em `worker` e `beat`
- [ ] Superadmin criado (entrypoint, via `DJANGO_SUPERUSER_EMAIL`)
- [ ] Domínio + SSL activos
- [ ] Web/worker/beat saudáveis
- [ ] Webhook Meta validado (quando credenciais reais disponíveis)
- [ ] Backup agendado e restauro testado
- [ ] Sentry/monitorização activa
