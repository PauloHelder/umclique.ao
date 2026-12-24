# umclique — API Specification

**Versão:** 1.0
**Estado:** Contrato para implementação — alterações exigem nota no `CHANGELOG.md` (regra 15.1.19)
**Relacionado:** `PRD.md` (secção 6.1), `DATABASE_DESIGN.md`

---

## 1. Convenções gerais

### 1.1 Dois tipos de endpoints

| Tipo | Uso | Formato |
|---|---|---|
| **HTMX** | Interfaces internas (Django Templates + HTMX) | HTML parcial, session auth |
| **API** (`/api/v1/`) | Webhooks, integrações, DRF, futuras apps | JSON, token auth |

### 1.2 Autenticação

- **HTMX:** session cookie + CSRF header (`X-CSRFToken`). Redirect para login em 403/anoymous.
- **API:** `Authorization: Token <key>` (DRF Token) ou JWT na fase em que houver app móvel (PRD 17 — não implementar agora).
- **Tenant:** resolvido a partir da membership activa na sessão (HTMX) ou do header `X-Organization-ID` validado contra as memberships do token (API). Nunca confiar no tenant vindo do corpo do request sem validação.

### 1.3 Respostas de erro (API JSON)

```json
{
  "error": {
    "code": "entitlement_exceeded",
    "message": "Limite de contactos do plano atingido.",
    "details": {}
  }
}
```

| HTTP | Código típico |
|---|---|
| 400 | `validation_error` |
| 401 | `not_authenticated` |
| 403 | `permission_denied` · `tenant_mismatch` · `entitlement_exceeded` |
| 404 | `not_found` |
| 409 | `duplicate` · `idempotency_conflict` |
| 429 | `rate_limited` |
| 500 | `internal_error` |

### 1.4 Paginação

`?page=1&page_size=25` (máx. 100) → `{"count": N, "next": "...", "previous": "...", "results": [...]}`.

### 1.5 Idempotência

- Envio de mensagens: header `Idempotency-Key` ou campo `client_message_id` → 409 se repetido com corpo diferente, 200 com o mesmo resultado se idêntico.
- Webhooks (Meta/pagamentos): deduplicação por `provider_event_id` / `provider_payment_id` — processar duplicado = `200` + `process_status=duplicate`.

### 1.6 Rate limiting

- API: 100 req/min por token.
- Webhooks Meta: sem limite aplicado, mas processamento sempre via fila (aceitar em <2s).
- Envio de mensagens: respeitar limites de tier da Meta (PRD 4.3).

---

## 2. Webhooks (entrantes)

### 2.1 Meta WhatsApp — `POST /webhooks/meta/whatsapp/`

**Verificação inicial (GET):**

`GET /webhooks/meta/whatsapp/?hub.mode=subscribe&hub.verify_token=<TOKEN>&hub.challenge=<CHALLENGE>`

→ responder `200` com `hub.challenge` se `verify_token` = variável de ambiente `META_WEBHOOK_VERIFY_TOKEN`. Nunca hardcoded.

**Recebimento (POST):**

1. Validar assinatura `X-Hub-Signature-256` (HMAC-SHA256 com `META_APP_SECRET`). Falha → `401`, registar em `webhook_event.signature_valid=false`.
2. Persistir `webhook_event` com `provider_event_id` único **antes** de processar.
3. Responder `200` imediatamente; encaminhar processamento para fila Celery (`process_webhook_event`).
4. Resolver `tenant_id` via `phone_number_id` → `whatsapp_account`; se impossível → `process_status=skipped` + log warning.

**Eventos processados:**

| Evento | Acção |
|---|---|
| `messages` (inbound) | criar/actualizar conversa + `message` inbound; disparar triggers `message.received` |
| `messages` (outbound status) | actualizar `message.status` (`sent→delivered→read`) |
| `statuses` (`failed`) | marcar `failed` + `error_code`; se canal degradado → `channel.status=degraded` |
| `templates` | actualizar `whatsapp_template.status` |
| `account` | actualizar qualidade/limite; alerta ao tenant |

**Reprocessamento:** endpoint `POST /api/v1/internal/webhooks/reprocess/` (superadmin, auditado) re-enfileira eventos `failed`.

### 2.2 Evolution API — `POST /webhooks/evolution/`

- **Adaptador:** mesmo pipeline do Meta (`WhatsAppProvider.process_webhook`), entrando em `webhook_event.provider = 'evolution_api'`.
- **Autenticação:** validar token de webhook definido por canal (header ou query, conforme configuração da instância) — falha → `401` + registo.
- **Deduplicação:** `provider_event_id` = `messageId`/`event.id` da Evolution — mesmo mecanismo de idempotência do Meta.
- **Eventos mapeados para o modelo interno:**

| Evento Evolution | Acção interna |
|---|---|
| `messages.upsert` (inbound) | conversa + `message` inbound; trigger `message.received` |
| `messages.update` (`sent/delivered/read`) | actualizar `message.status` |
| `connection.update` | actualizar `channel.status` (`connected`/`disconnected`) |
| erros de envio | `message.status=failed` + `error_message` |

- Processamento sempre assíncrono (aceitar <2s, reprocessar via fila).
- **Limitação:** sem templates oficiais nem métricas de qualidade Meta — funcionalidades dependentes de templates devolvem erro `provider_unsupported` para canais Evolution (PRD Módulo 04).

### 2.3 Pagamentos — `POST /webhooks/payments/<provider>/`

- Assinatura/secret por provedor (ver `PAYMENTS_AND_BILLING.md`).
- Idempotente por `provider_payment_id`.
- Nunca alterar estado da subscrição com base apenas no corpo — validar montante e factura.

### 2.4 Health — `GET /health/`

`{"status": "ok", "db": "ok", "redis": "ok", "celery": "ok"}` — usado pelo Easypanel (PRD 9.2).

---

## 3. Endpoints HTMX (interface interna)

Convenção: rotas por módulo em `/modulo/…`; devolvem HTML parcial; cabeçalhos `HX-Request: true`.

| Método | Rota | Descrição | Permissão |
|---|---|---|---|
| GET | `/` | Dashboard | `analytics.dashboard` |
| GET/POST | `/auth/login/`, `/auth/logout/`, `/auth/password-reset/` | Auth | pública |
| GET/POST | `/auth/invite/<token>/` | Aceitar convite | pública com token |
| GET/POST | `/settings/organization/` | Dados da organização | `tenant.update` |
| GET | `/settings/members/` · POST `/settings/members/invite/` | Membros | `members.view` / `members.invite` |
| GET | `/contacts/` · GET/POST `/contacts/new/` · GET/POST `/contacts/<id>/edit/` | Contactos | `contacts.*` |
| GET | `/contacts/import/` (CSV) · `/contacts/export/` | Import/export | `contacts.import` / `contacts.export` |
| GET | `/leads/`, `/pipeline/` (Kanban/tabela) | Pipeline | `pipeline.view` |
| POST | `/pipeline/opportunities/<id>/move/` | Mover etapa (HTMX drag) | `opportunities.manage` |
| GET | `/tasks/` | Tarefas (filtros: minhas, atrasadas) | `tasks.view` |
| GET | `/inbox/` · GET `/inbox/<id>/` · POST `/inbox/<id>/send/` | Inbox | `inbox.view` / `inbox.reply` |
| POST | `/inbox/<id>/assign/`, `/transfer/`, `/close/`, `/reopen/` | Estados/atribuição | `inbox.assign` etc. |
| GET/POST | `/appointments/…` | Agenda e marcações | `appointments.*` |
| GET/POST | `/automation/…` | Workflows (form builder) | `automation.manage` |
| GET/POST | `/knowledge/…`, `/ai-agents/…` | KB e agentes | `knowledge.manage`, `ai_agents.manage` |
| GET/POST | `/marketing/campaigns/…`, `/segments/…` | Marketing | `campaigns.manage` |
| GET | `/reports/…` | Dashboards | `analytics.*` |
| GET/POST | `/settings/billing/…` | Subscrição/facturas | `billing.view` |
| GET | `/notifications/` · POST `/notifications/<id>/read/` | Notificações | próprio utilizador |

**Actualização da Inbox:** no MVP actual a interface usa polling HTMX a cada 3 segundos,
com filtro de tenant e permissões no servidor. Os endpoints WebSocket descritos em versões
anteriores ainda não estão activos; não configurar clientes para `wss://...` até existir
uma implementação e testes de Channels.

---

### 3.x Endpoints do Sprint (WhatsApp/IA/Agenda/Google/Omnichat)

HTMX internos (sessão + permissão; ver `PERMISSIONS_MATRIX.md`):

| Método | Caminho | Descrição |
|---|---|---|
| GET | `/whatsapp/channels/<uuid>/` | Detalhe do canal (credenciais mascaradas, webhook, erros, agente) |
| POST | `/whatsapp/channels/<uuid>/agent/` | Associa/remove agente e alterna auto-atendimento |
| GET | `/knowledge/agents/<uuid>/` | Detalhe do agente (identidade, ferramentas, limites, execuções, pré-visualização) |
| GET | `/inbox/<uuid>/context/?tab=contacto\|historico\|marcacoes\|agente` | Fragmento lazy do painel de contexto Omnichat |
| POST | `/inbox/<uuid>/ai/resume/` | Reautoriza a IA após handoff (remove pausa e atribuição) |
| GET | `/appointments/google/` | Definições Google Calendar (ligação, calendários, associações) |
| GET | `/appointments/google/connect/` | Inicia OAuth 2.0 (redirect com `state` anti-CSRF) |
| GET | `/appointments/google/callback/` | Callback OAuth; guarda tokens cifrados no tenant |
| POST | `/appointments/google/disconnect/` | Desliga, revoga e remove credenciais |
| POST | `/appointments/google/test/` | Testa a ligação (actualiza último sucesso/erro) |
| POST | `/appointments/google/calendars/associate/` | Associa calendário (só `owner`/`writer`) a profissional |
| POST | `/appointments/google/calendars/<id>/remove/` | Remove associação explícita |
| POST | `/appointments/<uuid>/sync/retry/` | Retry único autorizado da sincronização falhada |

Contratos: credenciais Google nunca devolvidas em HTML; erros apresentados são
seguros (sem tokens); o fragmento de contexto só devolve dados do tenant activo.

## 4. API REST (`/api/v1/`)

### 4.1 Auth & organizações

| Método | Rota | Descrição |
|---|---|---|
| POST | `/auth/token/` | Obter token (email/password) |
| POST | `/auth/token/refresh/` | Refresh (quando JWT) |
| GET | `/me/` | Utilizador + memberships |
| GET/POST | `/organizations/` | Listar/criar (autocadastro — Módulo 01) |
| GET/PATCH | `/organizations/current/` | Dados da organização activa |

### 4.2 CRM

| Método | Rota |
|---|---|
| GET/POST | `/contacts/` (`q`, `status`, `tag`; POST aceita campos de contacto, `tags`, `custom_fields`) |
| GET/PATCH/DELETE | `/contacts/{public_id}/` |
| POST | `/contacts/{public_id}/tags/` (`{"tags":[1,2]}`) |
| GET | `/contacts/{public_id}/timeline/` |
| GET/POST | `/leads/` |
| GET/PATCH | `/leads/{public_id}/` |
| GET/POST | `/tasks/` (`?status=&mine=true`) |
| GET/PATCH | `/tasks/{public_id}/` |

O âmbito dos agentes é filtrado no servidor para contactos, leads e tarefas autorizados.
Os endpoints de pipelines/oportunidades permanecem apenas na interface web; não há rotas
REST para esses recursos nesta versão.

### 4.3 WhatsApp & inbox

| Método | Rota | Notas |
|---|---|---|
| GET/POST | `/channels/` · `/channels/{id}/` | canais (`provider`: `meta_cloud` \| `evolution_api`) |
| POST | `/channels/{id}/sync-templates/` | sincroniza templates com Meta |
| POST | `/conversations/{id}/messages/` | envio — requer `Idempotency-Key` |
| POST | `/conversations/{id}/assign/` · `/transfer/` · `/close/` | |
| GET | `/conversations/?status=open&assigned_to=me` | filtros |

### 4.4 Marcações, automações, IA, marketing

| Método | Rota |
|---|---|
| GET/POST | `/appointments/?from=&to=&professional=` |
| GET/PATCH | `/appointments/{public_id}/` (estado/remarcação) |
| POST | `/appointments/{public_id}/remind/` |
| GET/POST/PATCH/DELETE | `/services/`, `/professionals/`, `/availabilities/` e respectivos `/{id}/` |
| GET/POST | `/workflows/` · PATCH `/workflows/{id}/` · POST `/workflows/{id}/toggle/` |
| GET | `/workflows/{id}/executions/` · `/executions/{id}/logs/` |
| GET/POST | `/knowledge-bases/` · GET/PATCH/DELETE `/knowledge-bases/{id}/` |
| GET/POST | `/knowledge-bases/{id}/documents/` (JSON ou multipart com `file`) |
| DELETE/POST | `/knowledge-documents/{id}/` · `/knowledge-documents/{id}/process/` |
| GET/POST | `/ai-agents/` · PATCH/DELETE `/ai-agents/{public_id}/` · POST `/ai-agents/{public_id}/run/` |
| GET | `/ai-executions/` |
| GET/POST | `/marketing/lists/` · POST `/marketing/lists/{id}/members/` |
| GET/POST | `/segments/` · GET `/segments/{id}/contacts/` |
| GET/POST | `/campaigns/` · POST `/campaigns/{public_id}/send/`, `/schedule/`, `/cancel/` |
| GET | `/campaigns/{public_id}/metrics/` · `/campaigns/{public_id}/report/` |
| GET/POST | `/marketing/consents/` · GET `/marketing/templates/` |
| GET/POST | `/marketing/content/` · PATCH `/marketing/content/{id}/` |
| GET | `/analytics/overview/`, `/analytics/attendance/`, `/analytics/commercial/`, `/analytics/marketing/` (`from`, `to`) |
| GET | `/analytics/export/?report=overview|attendance|commercial|marketing&from=&to=` (CSV) |

Agentes aceitam `chat_provider` (`openai`, `gemini`, `anthropic`, `openrouter`,
`openai_compatible`, `ollama`), `chat_model`, `chat_base_url`, `chat_api_key` e
`channel_id`. A chave é cifrada por agente/organização e nunca devolvida nas respostas.
Um agente activo associado a um canal responde a mensagens inbound por Celery; não responde
se a conversa estiver atribuída a uma pessoa. É permitido um agente activo por canal.
Para consultar documentos, cada organização configura embeddings em
`/knowledge/embeddings/` (OpenAI, Gemini, OpenAI-compatible ou Ollama); Anthropic não tem
embeddings nativos. Após mudar o modelo de embeddings, reindexar os documentos.

Ficheiros de conhecimento aceites: PDF, DOCX e TXT, até `KNOWLEDGE_MAX_UPLOAD_BYTES`
(10 MiB por omissão). A leitura de URL externa é deliberadamente desactivada para evitar
SSRF; para `source_type=url`, fornecer `source_url` e texto extraído. Em testes, o LLM é
simulado; em produção são usados os providers configurados no agente e na organização.
Campanhas exigem consentimento explícito por canal. Sem provider/canal configurado, o envio
falha; o sucesso simulado está activo apenas nas settings de teste.

### 4.5 Billing & plataforma

| Método | Rota | Permissão |
|---|---|---|
| GET | `/billing/plans/` | pública (planos activos e públicos) |
| POST | `/billing/plans/` | superadmin |
| GET | `/billing/subscription/` | `billing.view` |
| POST | `/billing/subscription/trial/` | Owner (`billing.manage`) |
| POST | `/billing/subscription/activate-manual/` | superadmin |
| POST | `/billing/subscriptions/{public_id}/cancel/` | Owner; cancelamento efectivo no fim do período |
| GET/POST | `/billing/invoices/` | `billing.view` / `billing.manage` |
| GET/POST | `/billing/payments/` | `billing.view` / registo pendente por `billing.manage` |
| POST | `/platform/billing/payments/{public_id}/confirm/` | superadmin; valida factura/montante e audita |
| GET | `/platform/metrics/`, `/platform/organizations/`, `/platform/users/`, `/platform/plans/`, `/platform/channels/`, `/platform/usage/`, `/platform/audit-logs/` | superadmin |
| POST | `/platform/users/` | superadmin; cria utilizador (`email`, `full_name`, `password`, opcional `organization` + `role`) com auditoria `user.created` |
| POST | `/platform/plans/` · PATCH `/platform/plans/{public_id}/` | superadmin |
| PATCH | `/platform/organizations/{public_id}/status/`, `/platform/users/{public_id}/status/`, `/platform/channels/{public_id}/status/` | superadmin |
| PATCH | `/platform/users/{public_id}/status/` with `is_customer_success_staff` | superadmin; grants/revokes internal CS access |

Os endpoints de plataforma usam `is_platform_admin` e não precisam de `X-Organization-ID`.
O Owner pode registar comprovativo como pagamento pendente, mas não pode confirmar o próprio
pagamento. A confirmação manual é feita pelo superadmin.

### 4.6 Customer Success interno

Rotas exclusivas de superadmin ou membros da equipa interna marcados com
`user.is_customer_success_staff=true` em `/platform/cs/`:

| Método | Rota |
|---|---|
| GET/POST | `/platform/cs/services/`, `/contracts/`, `/projects/`, `/tickets/`, `/tasks/` |
| PATCH | `/platform/cs/projects/{public_id}/status/`, `/tickets/{public_id}/status/` |
| GET/POST | `/platform/cs/tickets/{public_id}/activities/` |

### 4.7 Integrações externas (futuras, API pública)

Prefixo `/api/v1/partner/`, token dedicado por parceiro, escopo mínimo, documentado em `API_SPECIFICATION.md` fase 2 — **não implementar no MVP**.

---

## 5. Contratos de eventos internos (Celery)

Task names estáveis (payloads com `tenant_id` obrigatório):

| Task | Payload mínimo |
|---|---|
| `webhooks.process_meta_event` | `webhook_event_id`, `tenant_id?` |
| `conversations.send_message` | `conversation_id`, `message_id`, `tenant_id` |
| `automation.run_workflow` | `workflow_id`, `execution_id`, `tenant_id`, `idempotency_key` |
| `appointments.send_reminder` | `appointment_id`, `tenant_id` |
| `campaigns.dispatch_campaign` | `campaign_id`, `tenant_id` |
| `knowledge.process_document` | `document_id`, `tenant_id` |
| `billing.renew_subscriptions` | (beat, global; percorre tenants activos) |
| `notifications.dispatch` | `notification_id`, `tenant_id` |

Requisitos: idempotentes (regra global 11), retries com backoff, `tenant_id` sempre no payload (regra global 14), logs em `workflow_log`/`audit_log` conforme aplicável.

---

**Fim — API Specification v1.0**
