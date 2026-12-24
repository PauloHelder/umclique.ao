# Easypanel (umclique) — passo a passo de deploy

Este guia leva o repositório do zero até produção no Easypanel. Arquitectura:
**5 serviços** (mesma imagem Docker para web/worker/beat — PRD 9.2):

| Serviço | Tipo | Imagem / comando |
|---|---|---|
| `db` | Postgres (Easypanel) | PostgreSQL 16 — volume persistente |
| `redis` | Redis (Easypanel) | Redis 7 — password gerada pelo Easypanel |
| `web` | App | `gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 3` |
| `worker` | App | `celery -A config worker -l info` |
| `beat` | App | `celery -A config beat -l info --schedule /tmp/celerybeat-schedule` |

> O `pgvector` **não é obrigatório**: os embeddings são guardados como JSON
> (`apps/knowledge/models.py`), por isso o Postgres do Easypanel chega.

O `entrypoint.sh` da imagem (ver `infrastructure/docker/Dockerfile`) executa a preparação
de deploy apenas no `web`: `migrate` → `collectstatic` → `seed_roles` + `seed_plans` →
bootstrap opcional do superadmin → comando do serviço. `worker` e `beat` arrancam sem
repetir estas operações.

**Frontend:** a imagem tem um estágio `assets` (Node) que corre `npm run build`
(Tailwind + vendor) **antes** de o `collectstatic` gerar o manifesto — o CSS é compilado
a partir de `backend/frontend/src/input.css` e das templates actuais em cada build.
A fonte com `@import "tailwindcss"` está fora de `backend/static/`, por isso o
`collectstatic` só vê os assets prontos.

**Volumes:** monta **apenas** `/app/media`. **Nunca** montes um volume em
`/app/staticfiles` — esconderia o manifesto gerado pelo `collectstatic` no arranque e o
site ficaria sem CSS (503/404 em todos os estáticos).

---

## 0. Pré-requisitos

- Servidor com Easypanel instalado (painel em `http://IP:3000` ou `https://easypanel.bomclique.com` via proxy), portas 80/443 livres.
- Repositório no GitHub (público, ou token SSH configurado no Easypanel).
- Domínios apontados para o IP do servidor (registos A): `app.bomclique.com` (aplicação), `easypanel.bomclique.com` (painel) e `bomclique.com` (apex).

## 1. Gerar os segredos (no teu computador)

```powershell
# Chave secreta do Django
openssl rand -hex 32            # → DJANGO_SECRET_KEY

# Chave Fernet para cifrar credenciais WhatsApp (opcional no início)
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Guarda tudo num cofre — **nunca commits**.

## 2. Criar o projecto e as bases de dados

1. **New Project** → nome: `umclique` → **Create**.
2. **+ Service → Postgres** → nome `db` (importante: o nome é o host nas ligações),
   escolher **PostgreSQL 16**, definir password (ou deixar o Easypanel gerar).
   Na página do serviço copia as credenciais (`user`, `password`, `database`).
3. **+ Service → Redis** → nome `redis`. Copia a password gerada.

## 3. Serviço `web`

1. **+ Service → App** → nome `web` → criar.
2. **Source** → **GitHub** → `owner/umclique`, branch `main`, **Build Path** `/`
   (raiz do repositório — o Dockerfile está em `infrastructure/docker/Dockerfile`).
   *Repositório privado:* configura o GitHub token do servidor primeiro.
3. **Build** → **Dockerfile** → caminho: `infrastructure/docker/Dockerfile`
   (o argumento `REQUIREMENTS` já tem `production.txt` por omissão).
4. **Environment** → colar o bloco da secção 6 abaixo.
5. **Domains** → domínio `app.bomclique.com`, **target port `8000`**, protocolo
   interno `http`, HTTPS activo (resolver `letsencrypt`), marcar como primário.
6. **Storage** → **Volume** em `/app/media` (uploads: anexos, imagens, exports —
   sem volume, os ficheiros perdem-se no redeploy).
7. **Deploy settings** → deixa o comando por omissão (o CMD do Dockerfile).
   Política de restart: **Always** (omissão).
8. **Deploy** → espera o build; ao terminar abre **Logs** e confirma
   `[entrypoint] migrate`, `[entrypoint] collectstatic` e o gunicorn a escutar.

## 4. Serviços `worker` e `beat`

Repetir para cada um: **+ Service → App**, **mesmo Source e Build** do `web`,
**sem domínio e sem portas**.

| Serviço | Deploy settings → **command override** | Variáveis de ambiente específicas |
|---|---|---|
| `worker` | `celery -A config worker -l info` | `RUN_DJANGO_SETUP=false`, `AUTO_MIGRATE=false`; não definir `DJANGO_SUPERUSER_*` |
| `beat` | `celery -A config beat -l info --schedule /tmp/celerybeat-schedule` | `RUN_DJANGO_SETUP=false`, `AUTO_MIGRATE=false`; não definir `DJANGO_SUPERUSER_*` |

`RUN_DJANGO_SETUP=false` impede worker/beat de correr migrations, `collectstatic`, seeds
ou o bootstrap do superadmin. `AUTO_MIGRATE=false` é uma salvaguarda adicional. Mantém
os comandos acima; **não é necessário alterar o command override**.

Ordem de arranque: **db → redis → web → worker → beat**.

## 5. Variáveis de ambiente

Configura os valores comuns nos três serviços (`web`, `worker`, `beat`). Substitui
os valores `<...>`:

```dotenv
# --- Obrigatórios (a app falha sem eles) -------------------------------------
DJANGO_SETTINGS_MODULE=config.settings.production
DJANGO_SECRET_KEY=<openssl rand -hex 32>
DJANGO_ALLOWED_HOSTS=app.bomclique.com
DJANGO_CSRF_TRUSTED_ORIGINS=https://app.bomclique.com
PUBLIC_BASE_URL=https://app.bomclique.com
DATABASE_URL=postgresql://<user>:<password>@db:5432/<database>
REDIS_URL=redis://:<password>@redis:6379/0
CELERY_BROKER_URL=redis://:<password>@redis:6379/1

# --- Email SMTP (sem isto, convites e confirmações não são enviados) ---------
EMAIL_HOST=smtp.bomclique.com
EMAIL_PORT=587
EMAIL_HOST_USER=<utilizador>
EMAIL_HOST_PASSWORD=<password>
EMAIL_USE_TLS=true
DEFAULT_FROM_EMAIL=umclique <no-reply@bomclique.com>

# --- Recomendados ------------------------------------------------------------
WHATSAPP_ENCRYPTION_KEY=<chave Fernet>
SENTRY_DSN=
```

No serviço **web**, define também:

```dotenv
RUN_DJANGO_SETUP=true
AUTO_MIGRATE=true
DJANGO_SUPERUSER_EMAIL=admin@bomclique.com
DJANGO_SUPERUSER_PASSWORD=<password-forte>
DJANGO_SUPERUSER_FULL_NAME=Superadmin
```

Nos serviços **worker** e **beat**, define:

```dotenv
RUN_DJANGO_SETUP=false
AUTO_MIGRATE=false
```

Não copies `DJANGO_SUPERUSER_*` para worker/beat. Depois do primeiro arranque e de
confirmar o acesso ao superadmin, remove essas três variáveis do `web` — são credenciais
de bootstrap, não uma forma de gerir ou repor passwords.

Notas:
- `PUBLIC_BASE_URL` tem de começar por `https://` (falha em produção sem isso).
- Sem SMTP configurado, o registo/convite **continua a funcionar** — o email é
  best-effort (falha apenas é registada no log).
- **Nunca** actives `AI_PROVIDER_SIMULATE=true` nem `MARKETING_CAMPAIGN_SIMULATE=true`
  em produção (o default é `false`).
- `META_APP_SECRET`, `META_WEBHOOK_VERIFY_TOKEN`, `META_ACCESS_TOKEN` só quando
  integrares a Meta WhatsApp Cloud API (nunca valides a Meta em produção sem sandbox).

## 6. Verificar o arranque

```powershell
Invoke-WebRequest -Uri "https://app.bomclique.com/health/" -UseBasicParsing
# {"status":"ok"|"degraded","db":"ok","redis":"ok","celery":"ok"}
Invoke-WebRequest -Uri "https://app.bomclique.com/auth/login/" -UseBasicParsing   # 200
```

- `degraded` → worker Celery ainda não respondeu (arranca o `worker`).
- `down` → base de dados ou Redis; verifica `DATABASE_URL`/`REDIS_URL` e os logs.
- No primeiro arranque, entrar com as credenciais de bootstrap e abrir
  **Plataforma → Utilizadores**. A password de bootstrap só é aplicada a uma conta nova
  ou sem password utilizável; não repõe uma password já definida nos arranques seguintes.

## 7. Webhooks (WhatsApp/Meta)

- Endpoint: `https://app.bomclique.com/webhooks/meta/whatsapp/`
  (o `webhooks/evolution/` para Evolution API).
- Configurar `META_WEBHOOK_VERIFY_TOKEN` e `META_APP_SECRET` no Environment e
  registar o webhook no Meta App Developer. `web` público + `beat` activo são
  obrigatórios (o `beat` dispara as tarefas).

## 8. Actualizações

1. `git push` para `main`.
2. No Easypanel: **Deploy** (ou activar **Enable Auto Deploy** para webhook do GitHub).
3. O entrypoint repete `migrate` + `collectstatic` + seeds; dados e uploads
   ficam nos volumes (`db`, `/app/media`).

## 9. Backups

- **db**: tab *Backups* do serviço Postgres (agendar para S3/Drive/FTP) + `scripts/backup_db.sh`.
- **web**: tab *Storage* → *Volume Backups* para `/app/media`.
- Testar o restauro (ver `scripts/restore_db.ps1` e `docs/OPERATIONS.md`).

## 10. Checklist de lançamento

- [ ] `https://<dominio>/health/` devolve `ok`/`degraded`
- [ ] Login do superadmin funciona
- [ ] Registo público (`/auth/signup/`) cria conta e envia email (ou falha só no log)
- [ ] Páginas com estáticos (sem 404 em CSS/JS — `collectstatic` correu)
- [ ] `worker` e `beat` arrancados; tarefas agendadas visíveis no log do `beat`
- [ ] Domínio + SSL activos, HTTPS forçado
- [ ] Backup agendado e restauro testado
- [ ] Sentry/monitorização activa (opcional)
