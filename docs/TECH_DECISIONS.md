# umclique — Technical Decisions & Environment Definition

**Versão:** 1.0
**Estado:** Para aprovação antes do Sprint 01
**Relacionado:** `PRD.md` (secções 6 e 9), `DATABASE_DESIGN.md`, `API_SPECIFICATION.md`

---

## Parte 1 — Decisões técnicas

Formato ADR simplificado. Estado: `aprovada` · `pendente` · `adiada`.

### TD-01 — Versões de base — `aprovada`

| Componente | Versão | Justificação |
|---|---|---|
| Python | **3.13** | Actual, suportado até 2029 |
| Django | **5.2 LTS** | LTS com suporte até Abril 2028 — ideal para plataforma SaaS de longo prazo |
| Django REST Framework | 3.16+ | Compatível com Django 5.2 |
| PostgreSQL | 16+ | Precisa de pgvector; 16 é estável e suportado pelo Easypanel |
| Redis | 7+ | Cache, filas, canais |
| Celery | 5.4+ | Tarefas assíncronas |

### TD-02 — Testes — `aprovada`

- **pytest + pytest-django** como framework único.
- Estrutura: `backend/tests/` espelhando `apps/` (`tests/test_contacts/…`).
- Cobertura mínima inicial: funcionalidades críticas (multi-tenancy, permissões, webhooks) — PRD 15.1.13.
- CI corre `pytest` em cada PR (TD-03).

### TD-03 — Repositório e CI — `aprovada`

- **GitHub** — repositório `https://github.com/PauloHelder/umclique.ao.git` (monorepo na raiz: `backend/`, `docs/`, `infrastructure/`, documentação de produto).
- **GitHub Actions:**
  - `test.yml`: em cada push/PR → lint (`ruff`) + `pytest` contra PostgreSQL + Redis em services.
  - Branch protection: testes verdes obrigatórios antes do merge.
- Commits: formato convencional (`feat:`, `fix:`, `docs:`, `test:`).
- Branches: `main` sempre funcional; trabalho em `feature/*`.

### TD-04 — Email transaccional — `aprovada`

- Backend SMTP do Django com configuração **por variável de ambiente** — provedor trocável sem código (Resend/Mailgun/Postmark/SMTP próprio).
- Necessário desde o Módulo 02 (verificação de email, convites, reset de senha).
- Emails transaccionais apenas (nenhuma campanha de marketing por email na v1 — PRD 17).

### TD-05 — LLM e embeddings — `aprovada`

Providers de chat configuráveis por agente:

| # | Provider | Estado por defeito | Uso |
|---|---|---|---|
| 1 | `openai` | disponível | Chat Completions |
| 2 | `gemini` | disponível | Gemini `generateContent` |
| 3 | `anthropic` | disponível | Messages API |
| 4 | `openrouter` | disponível | API OpenAI-compatible da OpenRouter |
| 5 | `openai_compatible` | disponível | Gateways compatíveis, com `base_url` próprio |
| 6 | `ollama` | disponível | Local, sem API key; exige `base_url` |

- As chaves de chat são guardadas cifradas no agente (isoladas pelo tenant); não são devolvidas pela API.
- Embeddings são uma configuração separada por organização: OpenAI, Gemini, OpenAI-compatible ou Ollama. Anthropic não fornece embeddings; um agente Anthropic usa um provider de embeddings separado.
- Mudar o modelo de embeddings exige reindexar os documentos da organização. O RAG filtra sempre por tenant/base; sem contexto relevante, o agente faz handoff em vez de inventar uma resposta.
- A configuração global `AIModelConfiguration` mantém-se como fallback para agentes/instalações legados.

### TD-06 — Multi-tenancy — `aprovada`

- Shared database + shared schema com coluna `tenant_id`, **implementação própria** (middleware + manager + serviço), sem django-tenants — conforme `DATABASE_DESIGN.md` §1.1 (4 camadas).
- Justificação: django-tenants usa schema-per-tenant, em conflito com o modelo decidido no PRD 5.3.

### TD-07 — Frontend — `aprovada`

Django Templates + HTMX + Alpine.js + Tailwind CSS + Design System próprio. Sem Next.js (PRD 15.1.3).

### TD-08 — Armazenamento de ficheiros — `pendente (produção)`

- **Development:** serviço S3-compatível local a definir — as imagens `minio/minio` (Docker Hub) e `quay.io/minio/minio` não estavam acessíveis em Dez/2026 (pull negado); ficar fora do `docker-compose.yml` até ser escolhida uma alternativa.
- **Produção:** provedor S3-compatível a escolher — opções: Cloudflare R2 (sem egress fees), Wasabi, AWS S3. Decisão até Sprint 02/09 (uploads de ficheiros) — não afecta o esquema de dados (campo `URL` genérico).

### TD-09 — Infraestrutura — `aprovada`

- **Local:** Docker Compose (web, worker, beat, db, redis, mailhog para testar emails; S3 local fica pendente — TD-08).
- **Produção:** Easypanel (PRD 9.2) — serviços web/worker/scheduler separados.
- **Staging:** ver Parte 2.

### TD-10 — Segredos — `aprovada`

- Nenhum segredo em repositório (PRD 15.1.12).
- `.env` local ignorado pelo git; `.env.example` com nomes e exemplos documentados.
- Produção/staging: variáveis definidas no Easypanel.
- Credenciais de terceiros cifradas em BD quando multi-tenant (tokens Meta/Evolution — `DATABASE_DESIGN`).

### TD-11 - Google Calendar sem dependências externas - `aprovada`

- Cliente Google Calendar v3 implementado com `urllib` + JSON directo (sem
  `google-api-python-client`), OAuth 2.0 (authorization code + refresh) e free/busy.
- Em testes/desenvolvimento (`GOOGLE_CALENDAR_SIMULATE=True`, por omissão segue
  `AI_PROVIDER_SIMULATE`) eventos e intervalos ocupados vivem nos campos JSON do
  próprio tenant (`simulated_events`, `simulated_busy`): valida-se o contrato
  completo sem credenciais nem rede.
- UmClique é sempre a fonte de verdade: sincronização unidireccional, `eventId`
  estável por marcação (retries não duplicam), associação explícita
  calendário ↔ profissional antes de qualquer escrita.

### TD-12 - Handoff e pausa da IA - `aprovada`

- Quando o agente transfiere para humano, a conversa fica `ai_paused=True` e
  atribuída; o receiver de mensagens inbound não enfileira respostas da IA até
  reautorização explícita (`resume_ai_conversation`), eliminando respostas tardias.

### TD-13 - Omnichat off-canvas com fragmentos HTMX - `aprovada`

- O painel de contexto do Inbox é um off-canvas (400px) com separadores carregados
  sob procura por endpoints de fragmento HTMX; Alpine.js gere abertura contextual,
  preservação de scroll, `Esc`/botão de fecho e armadilha de foco. Sem novas
  dependências de frontend.

### Decisões adiadas (com prazo)

| Decisão | Quando |
|---|---|
| Gateway de pagamento em Angola | Meio da Fase 03 (risco R3) |
| Conta Meta Business + qualificação de número | **Sprint 01 — começar já (risco R1)** |
| Provedor S3 de produção | Sprint 09 |
| Provedor SMTP definitivo | Sprint 02 (antes dos convites) |
| Domínio e certificados | Sprint 16 |

---

## Parte 2 — Definição de ambientes

### Ambientes

| | Development | Staging | Production |
|---|---|---|---|
| **Objectivo** | Programar e testar localmente | Validar antes do deploy; demo a clientes | Clientes reais |
| **Código** | Branch em trabalho | `main` (deploy automático após testes) | Tag `vX.Y.Z` |
| **Base de dados** | PostgreSQL local (Docker) | Base própria, **nunca** partilhada com produção | Base própria |
| **Dados** | Sintéticos/seed de demo | Sintéticos/seed de demo — **nunca dados reais de clientes** | Reais |
| **Email** | Mailhog (intercepta tudo, vê-se no browser) | SMTP de teste (domínio de teste) | SMTP definitivo |
| **Domínio** | `localhost:8000` | `staging.umclique.<tld>` | `app.umclique.<tld>` |
| **Segredos** | `.env` local | Variáveis do Easypanel | Variáveis do Easypanel |
| **Acesso** | Equipa de dev | Equipa + clientes em demonstração | Restrito |
| **Backups** | Não | Não (dados descartáveis) | Diários (PRD 5.5) |
| **Sentry** | Não | Sim | Sim |

**Regras absolutas:**

1. Dados reais de clientes **nunca** em development ou staging (Lei 22/11 — risco R5).
2. Nenhum segredo partilhado entre ambientes (PRD 9.3).
3. Nenhum webhook da Meta aponta para development — webhooks só em produção; testes locais usam simulação/replay de payloads guardados.

### Seleção do ambiente

Um só mecanismo: variável `DJANGO_SETTINGS_MODULE`.

```
config/settings/base.py         # comum a todos
config/settings/development.py  # DEBUG=True, DB local, Mailhog, logs consola
config/settings/staging.py      # DEBUG=False, HTTPS forçado, Sentry activo
config/settings/production.py   # como staging + optimizações, cache agressivo
```

Arranque: `python manage.py runserver` (dev) ou `gunicorn`/`uvicorn` via Docker (staging/prod).

### Variáveis de ambiente (base do `.env.example`)

| Variável | Obrigatória em | Exemplo / nota |
|---|---|---|
| `DJANGO_SETTINGS_MODULE` | todos | `config.settings.development` |
| `DJANGO_SECRET_KEY` | todos | gerado por ambiente, nunca repetido |
| `DJANGO_DEBUG` | dev = `True`, resto `False` | |
| `DJANGO_ALLOWED_HOSTS` | staging, prod | `staging.bomclique.com` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | staging, prod | `https://…` |
| `DATABASE_URL` | todos | `postgresql://user:pass@db:5432/umclique` |
| `REDIS_URL` | todos | `redis://redis:6379/0` |
| `CELERY_BROKER_URL` | todos | igual a REDIS |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_FROM` | staging, prod (dev usa Mailhog) | SMTP trocável (TD-04) |
| `DEFAULT_FROM_EMAIL` | todos | `no-reply@bomclique.com` |
| `META_APP_SECRET` | prod | validação de assinatura webhooks |
| `META_WEBHOOK_VERIFY_TOKEN` | prod | verificação inicial do webhook |
| `META_ACCESS_TOKEN` | prod | token de plataforma (se aplicável) |
| `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OLLAMA_BASE_URL` | opcional | fallback apenas para provider/configuração legada; novos agentes guardam a chave cifrada |
| `AI_HTTP_TIMEOUT` | todos | timeout dos pedidos aos providers (default 30s) |
| `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY` | staging, prod (dev = MinIO) | TD-08 |
| `SENTRY_DSN` | staging, prod | |
| `EVOLUTION_API_URL`, `EVOLUTION_API_KEY` | prod, se usar Evolution | PRD Módulo 04 |

Nomes fixos desde o início — renomear variáveis depois é ruptura em todos os ambientes.

### Serviços locais (Docker Compose — Sprint 01)

| Serviço | Imagem | Porta |
|---|---|---|
| web | python:3.13 + app | 8000 |
| db | postgres:16 + pgvector | 5432 |
| redis | redis:7 | 6379 |
| worker | mesma app, `celery worker` | — |
| beat | mesma app, `celery beat` | — |
| mailhog | mailhog/mailhog | 8025 (UI) |

> S3 local: a definir (TD-08).

---

## Parte 3 — Critérios para aprovar e arrancar o Sprint 01

- [ ] TD-01 a TD-10 aprovadas (ou alteradas).
- [ ] Definição de ambientes aprovada.
- [ ] Conta Meta Business iniciada (risco R1 — independente de código).
- [x] Conta GitHub criada + repositório definido (`github.com/PauloHelder/umclique.ao`).

**Decisões pendentes de ti:** apenas TD-08 (provedor S3 de produção) e as adiadas da tabela acima — nenhuma bloqueia o Sprint 01.

---

**Fim — Technical Decisions v1.0**
