# umclique — Database Design

**Versão:** 1.0
**Estado:** Fonte de verdade para migrations Django
**Relacionado:** `PRD.md` (secção 10 — inventário de entidades)

---

## 1. Convenções

| Tema | Regra |
|---|---|
| PK | `id` (BigAutoField) em todas as tabelas |
| ID público | `public_id` (UUID v4) em entidades expostas em webhooks/API externa; único |
| Multi-tenancy | Coluna `tenant_id` (FK → `tenant`) obrigatória em **toda** a tabela organizacional; `null` apenas em tabelas globais da plataforma |
| Timestamps | `created_at`, `updated_at` em todas as tabelas (`auto_now_add` / `auto_now`) |
| Apagamento | Sem `DELETE` físico em entidades com histórico; `is_active` (Boolean) ou anonimização conforme política (PRD 11) |
| Estados | `status` (choices Django) — valores em inglês, rótulos PT |
| Moeda | `DecimalField(max_digits=12, decimal_places=2)`; moeda ISO em `currency` (default `AOA`) |
| Telefone | `CharField(20)` normalizado **E.164** (PRD 3.1) |
| Índices | Todo o `tenant_id` tem índice composto com o campo de ordenação/filtro mais usado |
| Valores nulos | Preferir `null=False` + default; `null=True` apenas quando o dado é genuinamente desconhecido |
| FK partilhadas | `on_delete=PROTECT` para entidades de referência; `CASCADE` apenas dentro do mesmo agregado; `SET_NULL` para atribuição de utilizadores |

### 1.1 Estratégia de isolamento (PRD 5.3)

Shared database + shared schema. O isolamento é garantido por **quatro camadas**, não apenas pelos filtros de view:

1. **Managers por defecto** — `TenantManager` filtra por `tenant_id` activo automaticamente.
2. **Middleware de contexto** — define o tenant a partir da sessão/membership; qualquer criação sem tenant falha (`IntegrityError` apanhado e transformado em erro 400/500 auditado).
3. **Serviços** — toda a operação de negócio recebe o tenant como parâmetro explícito; verificação no serviço, não na view.
4. **Tarefas Celery** — cada task recebe `tenant_id` no payload e re-idempotente; `TenantContext` é propagado.

Testes obrigatórios: cada módulo tem teste de acesso cruzado (criar registos no tenant A, tentar ler/escrever no tenant B).

---

## 2. Visão geral do esquema

```
Tenant 1─1 Organization 1─* Membership *─1 User
                    │
                    ├──* Contact ──* Conversation ──* Message
                    │        ├──* Lead ──* Opportunity ──1 PipelineStage
                    │        ├──* Task / Activity
                    │        └──* Appointment ──* AppointmentStatusHistory
                    │
                    ├──* Channel 1─1 WhatsAppAccount ──* WhatsAppTemplate
                    │        └──* WebhookEvent
                    │
                    ├──* Workflow ──* WorkflowTrigger
                    │        ├──* WorkflowNode ──* WorkflowEdge
                    │        └──* WorkflowExecution ──* WorkflowLog
                    │
                    ├──* KnowledgeBase ──* KnowledgeDocument ──* DocumentChunk
                    ├──1 AIEmbeddingConfiguration
                    ├──* AIAgent ──* AIAgentExecution
                    ├──* Campaign ──* CampaignRecipient ──* CampaignEvent
                    ├──* Plan (via Subscription) ──* Invoice ──* Payment
                    ├──* UsageRecord
                    └──* AuditLog / Notification

[Global] Plan, Role do sistema, Permission, AIModelConfiguration legado
[Operadora] ServiceContract, ImplementationProject, SupportTicket, SupportActivity, InternalTask
```

---

## 3. Módulo 01/02 — Core, Tenancy, Auth

### `tenant`

| Campo | Tipo | Notas |
|---|---|---|
| id | BigAutoField | PK |
| public_id | UUID | único |
| name | Char(120) | |
| status | Char(20) | `active`, `suspended`, `pending`, `cancelled` |
| suspended_reason | Text | nullable |
| created_at / updated_at | DateTime | |

### `organization`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK → tenant | **1:1** na v1 (PRD regra 1); desenhado para permitir 1:N no futuro |
| legal_name | Char(150) | |
| trading_name | Char(150) | |
| nif | Char(20) | opcional, único quando presente |
| email | Email | |
| phone | Char(20) | E.164 |
| address | Char(255) | |
| country | Char(2) | ISO 3166, default `AO` |
| segment | Char(30) | `health`, `education`, `real_estate`, `insurance`, `finance`, `hospitality`, `other` |
| website | URL | nullable |
| logo | Image/File | S3 (PRD 9.4) |
| status | Char(20) | `draft`, `active`, `suspended`, `cancelled` |
| onboarded_at | DateTime | nullable |
| created_at / updated_at | | |

Índices: `(status)`, `(segment)`.

### `user`

Utilizador global (pode pertencer a várias organizações — PRD Módulo 02).

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| email | Email | **unique**, login principal |
| password | Char | hash seguro (Django default) |
| full_name | Char(120) | |
| phone | Char(20) | nullable, E.164 |
| is_platform_admin | Bool | superadministrador (PRD 3.1) — default False |
| is_customer_success_staff | Bool | equipa interna de Customer Success; acesso sem membership de tenant |
| is_active | Bool | |
| email_verified_at | DateTime | nullable |
| last_login_at | DateTime | nullable |
| created_at / updated_at | | |

### `membership`

Relação N:N entre `user` e `organization` com papel.

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK → tenant | |
| organization_id | FK → organization | |
| user_id | FK → user | unique together `(organization_id, user_id)` |
| role_id | FK → role | |
| status | Char(20) | `invited`, `active`, `suspended` |
| invited_by_id | FK → user | nullable |
| joined_at | DateTime | nullable |
| created_at / updated_at | | |

Índices: `(tenant_id, organization_id)`, `(user_id)`.

### `invitation`

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | |
| organization_id | FK | |
| email | Email | |
| role_id | FK → role | |
| token | UUID | único, expira em 7 dias |
| status | Char(20) | `pending`, `accepted`, `expired`, `revoked` |
| invited_by_id | FK → user | |
| expires_at | DateTime | |
| created_at | | |

### `role`

Papéis do sistema (seed) + papéis personalizados por organização.

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | **null para papéis do sistema** (globais) |
| organization_id | FK | nullable; preenchido em papéis personalizados |
| key | Char(40) | `owner`, `admin`, `supervisor`, `agent`, `marketing_manager`, `analyst` ou slug personalizado |
| name | Char(60) | |
| is_system | Bool | papéis do sistema não se apagam nem editam permissões base |
| is_active | Bool | |
| created_at / updated_at | | |

unique: `(tenant_id, key)` quando personalizado; `(organization_id, key)`.

### `permission`

**Global** (seed estático, nunca com tenant).

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| key | Char(80) | único, formato `modulo.accao` — ex.: `contacts.create`, `inbox.assign`, `billing.manage` |
| module | Char(40) | módulo PRD (01–13) |
| action | Char(20) | `view`, `create`, `update`, `delete`, `manage`, `export` |
| name | Char(120) | rótulo PT |
| description | Text | |

### `role_permission`

| Campo | Tipo | Notas |
|---|---|---|
| role_id | FK → role | unique together com permission |
| permission_id | FK → permission | |

Seed: papéis do sistema conforme **`PERMISSIONS_MATRIX.md`** (obrigatório sincronizar).

### `plan` (global)

Ver Módulo 11 / secção 8.

### `subscription`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| organization_id | FK | |
| plan_id | FK → plan | |
| status | Char(20) | `trialing`, `active`, `past_due`, `suspended`, `cancelled` |
| activation_mode | Char(20) | `gateway`, `manual` — manual = activação pelo superadmin sem gateway (PAYMENTS §4.6) |
| billing_cycle | Char(10) | `monthly`, `annual` |
| trial_ends_at | DateTime | nullable |
| current_period_start / end | DateTime | |
| cancel_at | DateTime | nullable |
| cancelled_reason | Char(200) | nullable |
| created_at / updated_at | | |

Índice: `(tenant_id, status)`.

---

## 4. Módulo 03 — CRM

### `contact`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| first_name | Char(80) | |
| last_name | Char(80) | opcional |
| phone | Char(20) | E.164; índice parcial por tenant |
| email | Email | nullable |
| company | Char(150) | nullable |
| source | Char(40) | `whatsapp`, `import`, `manual`, `campaign`, `web`, `referral` |
| category | Char(40) | nullable |
| status | Char(20) | `lead`, `customer`, `inactive`, `archived` |
| owner_id | FK → user | nullable, SET_NULL (responsável) |
| custom_fields | JSONB | valores de campos personalizados |
| last_interaction_at | DateTime | nullable |
| is_active | Bool | |
| anonymized_at | DateTime | nullable (PRD 11) |
| created_at / updated_at | | |

Índices: `(tenant_id, status)`, `(tenant_id, owner_id)`, `(tenant_id, last_interaction_at DESC)`, `(tenant_id, phone)`.
Constraints: `unique(tenant_id, phone)` quando phone não nulo (decisão: duplicados bloqueados na v1; importação deduplica por telefone).

### `contact_field` (definição de campo personalizado)

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | |
| key | Char(40) | slug; unique `(tenant_id, key)` |
| label | Char(80) | |
| field_type | Char(20) | `text`, `number`, `date`, `select`, `multiselect`, `boolean`, `url` |
| options | JSONB | para select/multiselect |
| is_required | Bool | default False |
| position | Int | ordem no formulário |
| is_active | Bool | |

Valores ficam em `contact.custom_fields` (JSONB) — evita tabela EAV; validação por `field_type` no serviço de contactos.

### `contact_tag`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| name | Char(40), unique `(tenant_id, name)` |
| color | Char(7) | hex |

### `contact_contacttag` (M2M)

`(contact_id, contacttag_id)` + `tenant_id`.

### `lead`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| contact_id | FK → contact | nullable (lead pode não ter contacto convertido) |
| title | Char(120) | |
| origin | Char(40) | |
| interest_level | Char(20) | `low`, `medium`, `high` |
| priority | Char(20) | `low`, `medium`, `high`, `urgent` |
| status | Char(20) | `new`, `contacted`, `qualified`, `negotiating`, `converted`, `lost` |
| owner_id | FK → user | SET_NULL |
| estimated_value | Decimal | nullable |
| converted_at | DateTime | nullable |
| lost_reason | Char(200) | nullable |
| created_at / updated_at | | |

Índices: `(tenant_id, status)`, `(tenant_id, owner_id)`.

### `pipeline`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| name | Char(80) |
| description | Char(255) |
| is_default | Bool |
| position | Int |
| is_active | Bool |

unique `(tenant_id, name)`.

### `pipeline_stage`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| pipeline_id | FK → pipeline, CASCADE |
| name | Char(80) |
| position | Int |
| probability | Int (0–100) |
| is_won / is_lost | Bool | marcação de terminal |
| color | Char(7) |

### `opportunity`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| pipeline_id | FK | |
| stage_id | FK → pipeline_stage | |
| contact_id | FK → contact | SET_NULL |
| lead_id | FK → lead | nullable, SET_NULL |
| title | Char(120) | |
| value | Decimal | valor estimado |
| probability | Int | default da etapa |
| expected_close_date | Date | nullable |
| owner_id | FK → user | SET_NULL |
| status | Char(20) | `open`, `won`, `lost` |
| won_at / lost_at | DateTime | nullable |
| lost_reason | Char(200) | |
| created_at / updated_at | | |

Índices: `(tenant_id, status)`, `(tenant_id, stage_id, position)`, `(tenant_id, owner_id)`.

### `opportunity_stage_history`

Histórico de movimentação (PRD 3.3).

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| opportunity_id | FK, CASCADE |
| from_stage_id / to_stage_id | FK → pipeline_stage |
| moved_by_id | FK → user |
| moved_at | DateTime |

### `task`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| title | Char(120) | |
| description | Text | |
| status | Char(20) | `pending`, `in_progress`, `done`, `cancelled` |
| priority | Char(20) | |
| assignee_id | FK → user | SET_NULL |
| created_by_id | FK → user | |
| contact_id / opportunity_id / appointment_id | FK | nullable, SET_NULL |
| due_at | DateTime | nullable |
| completed_at | DateTime | nullable |
| created_at / updated_at | | |

Índices: `(tenant_id, assignee_id, status)`, `(tenant_id, due_at)` — suporta "tarefas atrasadas".

### `activity` (linha temporal — PRD 3.5)

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | |
| contact_id | FK | CASCADE |
| type | Char(30) | `message`, `call`, `appointment`, `task`, `note`, `campaign`, `stage_change`, `edit` |
| description | Text | |
| actor_id | FK → user | nullable (null = sistema/automação) |
| workflow_execution_id | FK | nullable |
| metadata | JSONB | |
| occurred_at | DateTime | |

Índices: `(tenant_id, contact_id, occurred_at DESC)`.

---

## 5. Módulo 04/05 — WhatsApp & Inbox

### `channel`

Canal genérico (hoje WhatsApp; futuro email/Instagram — PRD 17).

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| type | Char(20) | `whatsapp`, `email`, `instagram`, `messenger` |
| name | Char(80) | nome interno do canal |
| status | Char(20) | `connected`, `degraded`, `disconnected`, `pending` |
| is_active | Bool | |
| created_at / updated_at | | |

unique `(tenant_id, type, name)`.

### `whatsapp_account`

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | |
| channel_id | FK → channel | 1:1, unique |
| provider | Char(20) | `meta_cloud`, `evolution_api` (PRD Módulo 04 — adaptador `WhatsAppProvider`) |
| base_url | URL | Evolution API only — URL da instância self-hosted |
| instance_name | Char(60) | Evolution API only — nome da instância |
| phone_number_id | Char(40) | ID Meta (`meta_cloud` apenas) |
| display_phone | Char(20) | E.164 |
| waba_id | Char(40) | WhatsApp Business Account ID (`meta_cloud` apenas) |
| business_name | Char(150) | |
| quality_rating | Char(20) | nullable |
| messaging_limit_tier | Int | nullable |
| token_encrypted | Text | **cifrado** (fernet/kms), nunca em claro — API key da Evolution ou token Meta |
| webhook_secret_encrypted | Text | Evolution API webhook token / Meta app secret, cifrado |
| token_expires_at | DateTime | nullable (null na Evolution — não expira) |
| token_source | Char(20) | `permanent`, `system_user`, `evolution_api` |
| provider_config | JSONB | config específica do provedor (ex.: Evolution: `reject_call`, `always_online`; Meta: `phone_number_id`, `messaging_limit_tier`) |
| last_sync_at | DateTime | |
| created_at / updated_at | | |

unique `(tenant_id, phone_number_id)` quando `provider=meta_cloud`.
unique `(tenant_id, instance_name)` quando `provider=evolution_api`.

**Adaptador `WhatsAppProvider`:** interface comum `send_message`, `process_webhook`, `sync_status`, `list_templates` — o inbox e as automações nunca acedem directamente a um SDK específico. Webhooks: Meta em `/webhooks/meta/whatsapp/`, Evolution em `/webhooks/evolution/` (ver `API_SPECIFICATION.md`).

### `whatsapp_template`

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | |
| whatsapp_account_id | FK | |
| meta_template_id | Char(60) | |
| name | Char(100) | |
| language | Char(10) | ex.: `pt`, `pt_BR` |
| category | Char(20) | `UTILITY`, `MARKETING`, `AUTHENTICATION` |
| status | Char(20) | `PENDING`, `APPROVED`, `REJECTED`, `PAUSED`, `DEPRECATED` |
| body / header / footer | Text | |
| variables | JSONB | `[{"index":1,"name":"nome"}]` |
| rejected_reason | Char(255) | |
| synced_at | DateTime | |
| created_at / updated_at | | |

unique `(tenant_id, whatsapp_account_id, meta_template_id)`.

> **Nota:** templates são exclusivos do provedor `meta_cloud`. A Evolution API não expõe o ciclo de templates da Meta — campanhas e mensagens com template oficial exigem canal Meta (PRD Módulo 04).

### `webhook_event`

Registo bruto de eventos Meta (PRD 4.2) — para reprocessamento e auditoria.

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | nullable no recebimento (resolução posterior por phone_number_id) |
| channel_id | FK | nullable |
| provider | Char(20) | `meta_whatsapp` |
| provider_event_id | Char(80) | **idempotência** — unique quando não nulo |
| event_type | Char(40) | `messages`, `statuses`, `account`, `template` |
| payload | JSONB | bruto |
| signature_valid | Bool | |
| process_status | Char(20) | `received`, `processed`, `duplicate`, `failed`, `skipped` |
| error_message | Text | |
| received_at | DateTime | |
| processed_at | DateTime | nullable |

Índices: `(provider, provider_event_id)`, `(process_status, received_at)`, `(tenant_id, received_at)`.

### `conversation`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| channel_id | FK | |
| contact_id | FK → contact | |
| status | Char(20) | `open`, `pending`, `resolved`, `closed` (PRD 5.3 corrigido) |
| assigned_to_id | FK → user | SET_NULL — **atributo, não estado** |
| team_id | FK | nullable (futuro) |
| is_unread | Bool | |
| last_message_at | DateTime | |
| last_message_preview | Char(255) | |
| first_response_at | DateTime | nullable — métrica de SLA |
| resolved_at / closed_at | DateTime | nullable |
| opened_at | DateTime | |
| created_at / updated_at | | |

Índices: `(tenant_id, status, last_message_at DESC)`, `(tenant_id, assigned_to_id, status)`, `(tenant_id, contact_id)`.

**Regra:** uma conversa activa por `(tenant_id, channel_id, contact_id)` — unique parcial `(tenant_id, channel_id, contact_id, status)` com `status IN ('open','pending')` (via constraint ou trigger Django no serviço).

### `message`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| conversation_id | FK | CASCADE |
| contact_id | FK | |
| direction | Char(10) | `inbound`, `outbound` |
| sender_type | Char(20) | `contact`, `agent`, `ai`, `system`, `automation` |
| sender_id | FK → user | nullable |
| provider_message_id | Char(80) | unique quando não nulo — idempotência |
| client_message_id | Char(80) | idempotência de envio |
| message_type | Char(20) | `text`, `image`, `document`, `audio`, `video`, `location`, `template`, `interactive`, `system` |
| body | Text | |
| media_url | URL | S3 |
| media_meta | JSONB | mime, size, caption |
| template_id | FK → whatsapp_template | nullable |
| template_variables | JSONB | |
| status | Char(20) | `queued`, `sent`, `delivered`, `read`, `failed` |
| error_code / error_message | | |
| sent_at / delivered_at / read_at | DateTime | nullable |
| webhook_event_id | FK | nullable |
| created_at | | (sem updated_at — mensagens são imutáveis) |

Índices: `(tenant_id, conversation_id, created_at)`, `(provider_message_id)` unique parcial.
**Regra:** mensagens nunca são actualizadas em `body`; estado de entrega actualiza apenas campos de status.

### `conversation_assignment` (histórico)

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| conversation_id | FK |
| from_user_id / to_user_id | FK → user, nullable |
| action | Char(20) | `assigned`, `transferred`, `unassigned` |
| actor_id | FK → user |
| created_at | DateTime |

### `internal_note`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| conversation_id | FK, CASCADE |
| author_id | FK → user |
| body | Text |
| created_at / updated_at | |

---

## 6. Módulo 06 — Appointments

### `service`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| name | Char(120) |
| description | Text |
| duration_minutes | Int |
| price | Decimal, nullable |
| is_active | Bool |
| position | Int |

### `professional`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| user_id | FK → user | nullable (profissional pode não ser utilizador) |
| full_name | Char(120) |
| specialty | Char(120) | nullable |
| email / phone | nullable |
| is_active | Bool |

### `availability` (regras de horário)

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| professional_id | FK, CASCADE | |
| weekday | Int | 0=Segunda … 6=Domingo |
| start_time / end_time | Time | |
| valid_from / valid_to | Date | nullable (excepções de férias) |
| is_active | Bool | |

Índice `(tenant_id, professional_id, weekday)`.

### `appointment`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| contact_id | FK → contact | |
| professional_id | FK | |
| service_id | FK | |
| start_at | DateTime | |
| end_at | DateTime | calculado = start + duration |
| status | Char(20) | `requested`, `confirmed`, `rescheduled`, `cancelled`, `completed`, `no_show` |
| notes | Text | administrativas — **nunca dados clínicos** (PRD 6) |
| cancelled_reason | Char(255) | |
| reminder_sent_at | DateTime | nullable |
| created_by_id | FK → user | nullable (0 = cliente via WhatsApp/automação) |
| created_at / updated_at | | |

Índices: `(tenant_id, start_at)`, `(tenant_id, professional_id, start_at)`, `(tenant_id, status)`.

**Anti-conflito:** constraint de exclusão Postgres `EXCLUDE USING gist (professional_id WITH =, tstzrange(start_at, end_at) WITH &&)` WHERE `status IN ('requested','confirmed','rescheduled')` — garante no banco, não só na aplicação (critério Sprint 08).

### `appointment_status_history`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| appointment_id | FK, CASCADE |
| from_status / to_status | Char(20) |
| actor_id | FK → user | nullable (null = sistema) |
| reason | Char(255) |
| created_at | DateTime |

---

## 7. Módulo 07 — Automation Engine

### `workflow`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| name | Char(120) | |
| description | Text | |
| status | Char(20) | `draft`, `active`, `paused` |
| version | Int | bump em cada publicação |
| max_executions_per_day | Int | default por plano |
| created_by_id | FK → user | |
| activated_at | DateTime | nullable |
| created_at / updated_at | | |

### `workflow_trigger`

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| workflow_id | FK, CASCADE | |
| event_type | Char(40) | ver lista de triggers PRD 7.1 (`message.received`, `contact.created`, `lead.created`, `appointment.created`, `entity.status_changed`, `conversation.no_response`, `task.overdue`, `schedule.event`, `subscription.changed`) |
| config | JSONB | filtros do trigger (ex.: canal, etiqueta) |
| is_active | Bool | |

Índice: `(event_type, is_active)` — roteamento rápido do evento → workflows.

### `workflow_node`

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| workflow_id | FK, CASCADE | |
| node_type | Char(20) | `trigger`, `condition`, `action`, `delay`, `end` |
| name | Char(80) | |
| position | JSONB | `{x, y}` para futuro editor visual |
| config | JSONB | definição do nó: acção, parâmetros, condições |

Índice `(tenant_id, workflow_id)`.

### `workflow_edge`

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| workflow_id | FK, CASCADE | |
| source_node_id | FK → workflow_node, CASCADE | |
| target_node_id | FK → workflow_node, CASCADE | |
| branch_key | Char(40) | `true`, `false`, `match:<valor>` (ramificações) |
| position | Int | ordem das ramificações |

### `workflow_execution`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| workflow_id | FK | |
| trigger_event_type | Char(40) | |
| source_entity_type / source_entity_id | Char(30) / BigInt | contacto, conversa, tarefa… |
| status | Char(20) | `pending`, `running`, `success`, `failed`, `cancelled`, `skipped` |
| started_at / finished_at | DateTime | nullable |
| attempt | Int | default 1 |
| idempotency_key | Char(120) | **unique `(tenant_id, idempotency_key)`** |
| error_message | Text | |
| token_usage | Int | consumo LLM, se aplicável |
| created_at | | |

Índices: `(tenant_id, status, started_at)`, `(tenant_id, workflow_id, started_at)`.

### `workflow_log`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| execution_id | FK, CASCADE |
| node_id | FK → workflow_node, nullable |
| level | Char(10) | `info`, `warning`, `error` |
| message | Text |
| data | JSONB |
| created_at | DateTime |

---

## 8. Módulo 08 — Knowledge Base & AI

### `knowledge_base`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| name | Char(120) |
| description | Text |
| is_active | Bool |
| created_at / updated_at | |

### `knowledge_document`

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| knowledge_base_id | FK, CASCADE | |
| source_type | Char(20) | `text`, `pdf`, `docx`, `txt`, `url` |
| title | Char(200) | |
| file_url | URL | S3 |
| size_bytes | BigInt | |
| processing_status | Char(20) | `uploaded`, `extracting`, `chunking`, `embedding`, `ready`, `failed` |
| error_message | Text | |
| chunk_count | Int | |
| processed_at | DateTime | nullable |
| created_by_id | FK → user | |
| created_at / updated_at | | |

### `document_chunk`

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| knowledge_document_id | FK, CASCADE | |
| chunk_index | Int | |
| content | Text | |
| token_count | Int | |
| embedding | Vector(1536) | **pgvector**; índice HNSW `(tenant_id, embedding vector_cosine_ops)` |

Índice: `(tenant_id, knowledge_document_id, chunk_index)`.

**Consulta RAG:** filtro obrigatório `tenant_id` + `knowledge_base_id` antes de similaridade — nunca busca global.

### `ai_model_configuration` (global/legado)

| Campo | Tipo |
|---|---|
| id | |
| provider | Char(40) | Configuração legada/global para compatibilidade e fallback de embeddings |
| model | Char(80) | |
| base_url | URL | nullable — para `openai_compatible` (OpenRouter, DeepSeek, LM Studio…) e `ollama` (ex.: `http://ollama:11434`) |
| api_key_encrypted | Text | nullable — não exigida em `ollama` |
| is_active | Bool | fallback global para instalações/agents legados |
| input_cost_per_1k / output_cost_per_1k | Decimal | para custeio |
| max_context_tokens | Int | |

### `ai_embedding_configuration` (por tenant)

| Campo | Tipo | Notas |
|---|---|---|
| id / tenant_id | FK | uma configuração por organização |
| provider | Char(40) | `openai`, `gemini`, `openai_compatible`, `ollama` |
| model | Char(100) | modelo de embeddings |
| base_url | URL | obrigatório para Ollama/OpenAI-compatible |
| api_key_encrypted | Text | chave da própria organização, cifrada |
| created_at / updated_at | | |

### `ai_agent`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| name | Char(80) | |
| description | Text | |
| personality | Text | |
| instructions | Text | system prompt |
| model_configuration_id | FK → ai_model_configuration, nullable | fallback legado; os novos agentes usam provider/chat_key próprios |
| chat_provider | Char(30) | `openai`, `gemini`, `anthropic`, `openrouter`, `openai_compatible`, `ollama` |
| chat_model | Char(120) | modelo usado para conversa |
| chat_api_key_encrypted | Text | chave da organização, cifrada |
| chat_base_url | URL | para gateways compatíveis e Ollama |
| input_cost_per_1k / output_cost_per_1k | Decimal | estimativa por agente |
| max_context_tokens | Int | limite de contexto do agente |
| knowledge_base_ids | M2M | bases autorizadas |
| channel_id | FK → channel | nullable — canal onde actua; no máximo um agente activo por canal |
| schedule | JSONB | horário `{weekday, start, end}` |
| max_tokens_per_day | Int | limite (PRD 8.5) |
| temperature | Numeric(3,2) | default 0.3 |
| allowed_actions | JSONB | whitelist de acções (PRD 8.5) |
| handoff_rules | JSONB | regras de transferência humana |
| is_active | Bool | |
| created_at / updated_at | | |

### `ai_agent_execution`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| ai_agent_id | FK | |
| conversation_id / message_id | FK | nullable |
| trigger | Char(20) | `inbound_message`, `manual`, `automation` |
| status | Char(20) | `running`, `success`, `failed`, `handoff` |
| prompt_tokens / completion_tokens | Int | |
| cost | Decimal(10,6) | |
| latency_ms | Int | |
| result_summary | Text | |
| handoff_to_id | FK → user | nullable |
| created_at | | |

Índices: `(tenant_id, ai_agent_id, created_at)`, `(tenant_id, created_at)` — suporta alertas de custo.

---

## 9. Módulo 09 — Marketing

### `segment`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| name | Char(120) |
| definition | JSONB | regras: `[{"field":"tag","op":"in","value":[...]}]` |
| last_computed_at | DateTime |
| estimated_size | Int |
| created_at / updated_at | |

### `audience`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| name | Char(120) |
| segment_id | FK → segment, nullable |
| include_all | Bool |

### `campaign`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| name | Char(120) | |
| objective | Char(40) | `awareness`, `lead_gen`, `conversion`, `retention` |
| channel_id | FK → channel | |
| audience_id | FK | |
| content_id | FK → content | nullable |
| template_id | FK → whatsapp_template | nullable |
| status | Char(20) | `draft`, `scheduled`, `running`, `paused`, `finished`, `failed` |
| scheduled_at / started_at / finished_at | DateTime | |
| created_by_id | FK → user | |
| created_at / updated_at | | |

### `campaign_recipient`

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| campaign_id | FK, CASCADE | |
| contact_id | FK | |
| status | Char(20) | `pending`, `sent`, `delivered`, `failed`, `opted_out`, `suppressed` |
| message_id | FK → message | nullable |
| error_message | Char(255) | |
| sent_at | DateTime | nullable |

unique `(tenant_id, campaign_id, contact_id)` — **nunca enviar duas vezes**.

**Supressão obrigatória:** antes de enfileirar, verificar `ConsentRecord.opt_out` e consentimento (PRD 9).

### `campaign_event`

| Campo | Tipo |
|---|---|
| id, tenant_id | |
| campaign_recipient_id | FK, CASCADE |
| event_type | Char(30) | `sent`, `delivered`, `read`, `clicked`, `replied`, `converted`, `bounced` |
| occurred_at | DateTime |
| metadata | JSONB |

### `content` + `editorial_calendar`

| `content` | |
|---|---|
| id, tenant_id, title, body, content_type (`post`, `message`, `article`), status (`draft`, `review`, `approved`, `published`), media_url, approved_by_id, approved_at, created_at, updated_at | |

| `editorial_calendar_entry` | |
|---|---|
| id, tenant_id, content_id FK, publish_at DateTime, channel_id FK nullable, status (`planned`, `published`, `cancelled`), created_by_id, created_at, updated_at | |

### `consent_record`

Base legal (PRD 11 — Lei 22/11).

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| contact_id | FK | |
| channel_type | Char(20) | `whatsapp`, `email`, `sms` |
| purpose | Char(30) | `service`, `marketing` |
| granted | Bool | |
| source | Char(40) | `form`, `whatsapp_opt_in`, `import`, `manual` |
| recorded_at | DateTime | |
| ip_address / user_agent | | nullable |

unique `(tenant_id, contact_id, channel_type, purpose, recorded_at)` — histórico imutável; o estado actual é o registo mais recente.

---

## 10. Módulo 10/11/12 — Analytics, Billing, Notifications

### `plan` (global)

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| key | Char(40) | `starter`, `business`, `enterprise` — único |
| name | Char(60) | |
| description | Text | |
| price_monthly / price_annual | Decimal | AOA |
| currency | Char(3) | default `AOA` |
| trial_days | Int | default 14 |
| limits | JSONB | `{"users":2,"channels":1,"contacts":5000,...}` — PRD Módulo 11 |
| features | JSONB | whitelist de funcionalidades |
| is_active | Bool | |
| position | Int | |
| created_at / updated_at | | |

Os limites são lidos **apenas** pela camada central de entitlement (ver `entitlement` abaixo), nunca por condições dispersas (PRD Módulo 11).

### `entitlement` (cache materializado por organização)

| Campo | Tipo | Notas |
|---|---|---|
| id, tenant_id | | |
| organization_id | FK | unique |
| plan_id | FK | |
| limits_snapshot | JSONB | cópia do plano + overrides |
| overrides | JSONB | ajustes manuais pelo superadmin |
| updated_at | DateTime | |

Função de serviço: `entitlement.check(tenant, resource) -> bool` — única porta de verificação de quotas.

### `invoice`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| organization_id | FK | |
| subscription_id | FK | |
| number | Char(20) | sequencial por organização, unique |
| status | Char(20) | `draft`, `issued`, `paid`, `void`, `overdue` |
| amount / currency | Decimal / Char(3) | |
| period_start / period_end | Date | |
| due_date | Date | |
| issued_at / paid_at | DateTime | nullable |
| pdf_url | URL | |
| notes | Text | |
| created_at / updated_at | | |

unique `(tenant_id, number)`.

### `payment`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | |
| invoice_id | FK | |
| provider | Char(30) | `manual`, `multicaixa_express`, `bank_transfer`, `stripe` |
| provider_payment_id | Char(120) | **unique** — idempotência de webhook |
| amount / currency | | |
| status | Char(20) | `pending`, `confirmed`, `failed`, `refunded` |
| method | Char(30) | `express`, `transfer`, `deposit`, `card` |
| confirmed_by_id | FK → user | nullable (confirmação manual v1) |
| raw_webhook | JSONB | |
| paid_at / created_at / updated_at | | |

### `usage_record`

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | |
| organization_id | FK | |
| resource | Char(40) | `ai_tokens`, `messages_out`, `storage_bytes`, `contact_created` |
| quantity | BigInt | |
| unit_cost | Decimal(10,6) | nullable |
| cost | Decimal(12,6) | |
| occurred_at | DateTime | |
| metadata | JSONB | |

Índices: `(tenant_id, resource, occurred_at)` — alimenta dashboards de custo e alertas (risco R4).

### `notification`

| Campo | Tipo | Notas |
|---|---|---|
| id / public_id | | |
| tenant_id | FK | nullable (notificações de plataforma) |
| user_id | FK | |
| channel | Char(20) | `inapp`, `email`, `whatsapp` |
| type | Char(40) | `conversation.assigned`, `task.due`, `subscription.renewing`, `automation.failed`, `usage.limit`… |
| title / body | Char/Text | |
| link | Char(255) | rota interna |
| read_at | DateTime | nullable |
| sent_at | DateTime | |
| created_at | | |

Índices: `(tenant_id, user_id, read_at)`, `(user_id, created_at DESC)`.

### `audit_log`

| Campo | Tipo | Notas |
|---|---|---|
| id | | |
| tenant_id | FK | nullable para acções de plataforma |
| actor_id | FK → user | nullable (sistema) |
| actor_type | Char(20) | `user`, `system`, `ai`, `superadmin` |
| action | Char(60) | `contact.delete`, `member.suspend`, `plan.change`, `export.download`… |
| entity_type / entity_id | Char(40) / BigInt | |
| before / after | JSONB | snapshot redactado |
| ip_address / user_agent | | |
| created_at | DateTime | |

Índices: `(tenant_id, created_at DESC)`, `(tenant_id, actor_id)`, `(entity_type, entity_id)`.
**Imutável:** sem update/delete; política de retenção definida em `SECURITY.md`.

---

## 11. Módulo 13 — Customer Success (operadora)

Estas tabelas são **globais da plataforma** (tenant da própria empresa umclique), separadas logicamente dos dados operacionais (PRD Módulo 13).

### `service_contract`

| Campo | Tipo |
|---|---|
| id, public_id | |
| client_organization_id | FK → organization | |
| contract_number | Char(30) único |
| service_type | Char(40) | `implementation`, `managed_whatsapp`, `marketing`, `consulting`, `training` |
| status | Char(20) | `proposal`, `active`, `suspended`, `expired`, `terminated` |
| start_date / end_date | Date |
| value_monthly / value_once | Decimal |
| sla_json | JSONB | tempos de resposta acordados |
| created_at / updated_at | |

### `implementation_project`

| Campo | Tipo |
|---|---|
| id, public_id, contract_id FK, name, status (`planning`,`onboarding`,`active`,`done`,`cancelled`), checklist JSONB, owner_id FK → user, start_date, due_date, completed_at, created_at, updated_at | |

### `support_ticket`

| Campo | Tipo |
|---|---|
| id, public_id | |
| tenant_id | FK | da organização cliente (para contexto) |
| contract_id / client_organization_id | FK |
| requester_id | FK → user | |
| subject / description | |
| priority | Char(20) | `low`,`medium`,`high`,`critical` |
| status | Char(20) | `open`,`in_progress`,`waiting_client`,`resolved`,`closed` |
| sla_due_at | DateTime | calculado pela prioridade + sla_json |
| assigned_to_id | FK → user | da equipa operadora |
| created_at / updated_at | |

### `support_activity`

| Campo | Tipo |
|---|---|
| id, ticket_id FK CASCADE, actor_id FK, body Text, is_internal Bool (oculto ao cliente), created_at | |

### `internal_task`

| Campo | Tipo |
|---|---|
| id, public_id, tenant_id nullable, project_id / contract_id FK, title, description, assignee_id FK → user, due_at, status, priority, created_by_id, created_at, updated_at | |

---

## 12. Migrations e governança

- Migrations por módulo, revisadas como código (sem `--fake` em produção).
- `makemigrations` em CI deve devolver vazio — migrations geradas são commitadas.
- Seeds obrigatórios: `Permission` (matriz `PERMISSIONS_MATRIX.md`), `Role` do sistema, `Plan` inicial, `AIModelConfiguration` default.
- Mudanças de esquema que afetem API externa exigem nota no `CHANGELOG.md` (regra 15.1.19).
- Backups: `pg_dump` diário + WAL archiving (PRD 5.5); restore testado no Sprint 15.

---

## 13. Sprint addendum — Google Calendar, IA com ferramentas e Omnichat

Campos e tabelas novos (migrations `appointments/0002`, `whatsapp/0003`,
`knowledge/0007`/`0008`):

### `appointment` (campos novos)

| Campo | Tipo | Notas |
|---|---|---|
| origin | Char(20) | `agenda`, `whatsapp_ai`, `whatsapp_human`, `automation`, `api` |
| google_event_id | Char(200) | `eventId` estável `umclique<uuid>` (idempotente em retries) |
| google_synced_calendar_ids | JSON list | calendários onde o evento existe |
| sync_status | Char(20) | `not_required`, `pending`, `synced`, `failed` |
| sync_pending_confirmation | Bool | confirmação ao cliente só após sync OK |
| sync_token / sync_attempts | Char(64) / Int | rastreio de tentativas |
| sync_last_attempt_at / sync_last_success_at | DateTime null | |
| sync_last_error | Text | erro seguro (nunca tokens) |

### `google_connection` (novo)

Uma ligação OAuth por organização: `google_account_email`, tokens cifrados
(`access_token_encrypted`, `refresh_token_encrypted`), `token_expires_at`, `scopes`,
`status` (`connected|expired|error|disconnected`), `last_success_at`, `last_error`,
`connected_by_id` e `simulated_events` (JSON, só adaptador simulado).
Unique por `tenant`.

### `professional_calendar` (novo)

Associação explícita calendário ↔ profissional/recurso: `connection_id`,
`professional_id`, `google_calendar_id`, `summary`, `timezone`, `access_role`
(só `owner`/`writer` são elegíveis a escrita), `is_active`, `simulated_busy` (JSON).
Unique `(tenant, professional, google_calendar_id)`.

### `conversation` (campos novos)

- `ai_paused` (bool): handoff activo; a IA não responde até reautorização.

### `ai_agent` (campos novos)

- `auto_attendance` (bool): interruptor de auto-atendimento por canal (não afecta
  atendimento humano); unique parcial por canal activo.

### `ai_agent_execution` (campos novos)

- `execution_type` (`conversational|rag|tool|handoff`), `tool_calls` (JSON list),
  `sources` (JSON list com `document_id`, `knowledge_base_id`, `title`, `score`,
  `chunk_id`).

---

**Fim — Database Design v1.0**
