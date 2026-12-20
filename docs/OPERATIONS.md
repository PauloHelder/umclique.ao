# Operações — umclique (Sprint 15/16)

## Saúde / Monitorização
- Endpoint de saúde: `GET /health/` retorna estado de DB, Redis e Celery (`ok`, `degraded`, `down`).
- Logging estruturado configurado em `config/settings/base.py` (`LOGGING`); erros de aplicação vão para logger padrão.
- Sentry: ativar com `SENTRY_DSN` no ambiente (configuração por env).

## Backups
- Backup PostgreSQL: `scripts/backup_db.ps1` (Windows) ou `scripts/backup_db.sh` (Linux).
- Requer `DATABASE_URL` e `pg_dump` instalado.
- Exemplo:
  - `powershell -File scripts/backup_db.ps1 -OutputDir backups`
  - `DATABASE_URL=... ./scripts/backup_db.sh backups`

## Restauro / Recuperação
- Restauro: `scripts/restore_db.ps1 -InputFile backups/umclique-YYYYMMDD-HHMMSS.dump`
- Requer `pg_restore` e `DATABASE_URL`.
- Procedimento:
  1. Colocar aplicação em manutenção.
  2. Confirmar o ficheiro de backup.
  3. Restaurar com `pg_restore --clean --if-exists`.
  4. Executar `python manage.py migrate`.
  5. Validar `/health/` e fluxos críticos (login, inbox, WhatsApp webhook, billing).

## Segurança operacional
- Webhooks WhatsApp: validação de assinatura/segredo no módulo `apps.whatsapp`.
- Uploads: limitar tamanho/tipo no storage/proxy; validar no backend antes de aceitar.
- Segredos apenas por variáveis de ambiente (`.env`/Easypanel), nunca no repositório.
- Permissões por papel aplicadas no servidor (`apps.organizations.permissions`).

## Qualidade
- Testes automatizados: `cd backend && .venv\Scripts\python.exe -m pytest`
- Lint: `cd backend && .venv\Scripts\python.exe -m ruff check .`
- Verificação Django: `python manage.py check`
