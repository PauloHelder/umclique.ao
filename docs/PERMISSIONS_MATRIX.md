# umclique — Permissions Matrix

**Versão:** 1.0
**Estado:** Obrigatório — nenhuma funcionalidade é implementada sem permissão definida aqui (PRD Módulo 02)
**Relacionado:** `PRD.md` (secções 3 e 4), `DATABASE_DESIGN.md` (tabelas `permission`, `role`, `role_permission`)

---

## 1. Modelo

- `Permission` é **global** (seed estático), com `key` formato `modulo.accao`.
- `Role` é do sistema (seed) ou personalizado por organização.
- `RolePermission` liga papéis a permissões; herdados por `Membership.role_id`.
- Superadministrador da plataforma (`user.is_platform_admin`) tem acesso próprio, **auditado**, e **não** passa pelas permissões de organização (PRD 3.1).
- Permissões verificadas **no servidor** (regra global 15).
- Acções sem permissão explícita são **negadas por defeito** (deny by default).

### Accões

| Accão | Significado |
|---|---|
| `view` | Consultar/listar |
| `create` | Criar |
| `update` | Editar |
| `delete` | Eliminar (ou anonimizar, quando aplicável) |
| `manage` | Administração do módulo (configurações, estados, execuções) |
| `export` | Exportar dados para fora da plataforma |

---

## 2. Matriz papel × permissão

Papéis: **OW** Owner · **AD** Admin · **SU** Supervisor · **AG** Agent · **MM** Marketing Manager · **AN** Analyst

✅ = concedido · — = negado

### Módulo 01 — Tenant Management (apenas plataforma + owner)

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `tenant.view` | ✅ | ✅ | — | — | — | — |
| `tenant.update` | ✅ | ✅ | — | — | — | — |
| `tenant.subscription.view` | ✅ | ✅ | — | — | — | — |

> Suspender/activar organizações e gestão de planos é **exclusivo do superadministrador** (PRD 3.1).

### Módulo 02 — Auth & Users

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `members.view` | ✅ | ✅ | ✅ | — | — | — |
| `members.invite` | ✅ | ✅ | — | — | — | — |
| `members.update` | ✅ | ✅ | — | — | — | — |
| `members.remove` | ✅ | ✅ | — | — | — | — |
| `roles.view` | ✅ | ✅ | — | — | — | — |
| `roles.manage` | ✅ | ✅ | — | — | — | — |
| `profile.update` (próprio) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

### Módulo 03 — CRM

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `contacts.view` | ✅ | ✅ | ✅ | ✅* | ✅ | ✅ |
| `contacts.create` | ✅ | ✅ | ✅ | ✅ | ✅ | — |
| `contacts.update` | ✅ | ✅ | ✅ | ✅* | ✅ | — |
| `contacts.delete` | ✅ | ✅ | — | — | — | — |
| `contacts.import` | ✅ | ✅ | ✅ | — | ✅ | — |
| `contacts.export` | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `leads.view` | ✅ | ✅ | ✅ | ✅* | ✅ | ✅ |
| `leads.manage` | ✅ | ✅ | ✅ | ✅* | ✅ | — |
| `pipeline.view` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `pipeline.manage` | ✅ | ✅ | ✅ | — | — | — |
| `opportunities.manage` | ✅ | ✅ | ✅ | ✅* | ✅ | — |
| `tasks.view` | ✅ | ✅ | ✅ | ✅ (próprias) | ✅ | ✅ |
| `tasks.manage` | ✅ | ✅ | ✅ | ✅ (próprias) | ✅ | — |
| `custom_fields.manage` | ✅ | ✅ | — | — | — | — |

\* **Âmbito:** o atendente (`AG`) vê apenas contactos/conversas/opportunities que lhe estão atribuídos ou da sua equipa (PRD 3.5 — "conversas autorizadas"). O servidor aplica o escopo; não é filtro de UI.

### Módulo 04 — WhatsApp Management

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `channels.view` | ✅ | ✅ | ✅ | — | — | ✅ |
| `channels.manage` | ✅ | ✅ | — | — | — | — |
| `templates.view` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `templates.manage` | ✅ | ✅ | — | — | ✅ | — |
| `whatsapp.costs.view` | ✅ | ✅ | ✅ | — | ✅ | ✅ |

### Módulo 05 — Omnichannel Inbox

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `inbox.view` | ✅ | ✅ | ✅ (todas) | ✅ (atribuídas/abertas) | ✅ (leitura) | ✅ (leitura) |
| `inbox.reply` | ✅ | ✅ | ✅ | ✅ | — | — |
| `inbox.assign` | ✅ | ✅ | ✅ | — | — | — |
| `inbox.transfer` | ✅ | ✅ | ✅ | ✅ (próprias) | — | — |
| `inbox.notes` | ✅ | ✅ | ✅ | ✅ | — | — |
| `inbox.close` | ✅ | ✅ | ✅ | ✅ (próprias) | — | — |
| `inbox.reopen` | ✅ | ✅ | ✅ | — | — | — |

### Módulo 06 — Appointments

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `appointments.view` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `appointments.manage` | ✅ | ✅ | ✅ | ✅ | — | — |
| `services.manage` | ✅ | ✅ | — | — | — | — |
| `professionals.manage` | ✅ | ✅ | — | — | — | — |
| `availability.manage` | ✅ | ✅ | ✅ (da sua equipa) | — | — | — |

### Módulo 07 — Automation Engine

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `automation.view` | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `automation.manage` | ✅ | ✅ | — | — | ✅ | — |
| `automation.executions.view` | ✅ | ✅ | ✅ | — | ✅ | ✅ |

### Módulo 08 — Knowledge Base & AI

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `knowledge.view` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `knowledge.manage` | ✅ | ✅ | — | — | ✅ | — |
| `ai_agents.view` | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `ai_agents.manage` | ✅ | ✅ | — | — | — | — |
| `ai_costs.view` | ✅ | ✅ | — | — | — | ✅ |

### Módulo 09 — Marketing

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `marketing.view` | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `campaigns.manage` | ✅ | ✅ | — | — | ✅ | — |
| `segments.manage` | ✅ | ✅ | — | — | ✅ | — |
| `content.manage` | ✅ | ✅ | — | — | ✅ | — |
| `consent.manage` | ✅ | ✅ | ✅ | ✅ (registo de opt-out) | ✅ | — |

### Módulo 10 — Analytics & Reporting

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `analytics.dashboard` | ✅ | ✅ | ✅ | ✅ (resumo) | ✅ | ✅ |
| `analytics.support` | ✅ | ✅ | ✅ | — | — | ✅ |
| `analytics.sales` | ✅ | ✅ | ✅ | — | — | ✅ |
| `analytics.marketing` | ✅ | ✅ | ✅ | — | ✅ | ✅ |
| `reports.export` | ✅ | ✅ | ✅ | — | ✅ | ✅ |

### Módulo 11 — Subscriptions & Billing (organização)

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `billing.view` | ✅ | ✅ | — | — | — | — |
| `billing.manage` | ✅ | — | — | — | — | — |

> Alteração de plano e cancelamento: apenas **Owner** + superadministrador (auditoria obrigatória).

### Módulo 12 — Notifications

| Permissão | OW | AD | SU | AG | MM | AN |
|---|---|---|---|---|---|---|
| `notifications.preferences` (próprias) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| `notifications.broadcast` | ✅ | ✅ | — | — | — | — |

### Módulo 13 — Customer Success (exclusivo operadora)

Sem papéis de organização — controlado por `user.is_platform_admin` + equipa interna, com `audit_log` obrigatório em todas as acções.

| Permissão | Superadmin | Equipa CS |
|---|---|---|
| `cs.contracts.manage` | ✅ | ✅ |
| `cs.projects.manage` | ✅ | ✅ |
| `cs.tickets.manage` | ✅ | ✅ |
| `cs.tickets.view` | ✅ | ✅ |
| `platform.organizations.manage` | ✅ | — |
| `platform.plans.manage` | ✅ | — |
| `platform.audit.view` | ✅ | — |
| `platform.data.view` (dados de clientes) | ✅, **auditado** | — |

---

## 3. Regras de configuração por organização

1. Papéis do sistema têm permissões base conforme a matriz acima — não editáveis.
2. O Owner/Admin pode criar papéis **personalizados** partindo de um papel-base e alterar permissões dentro do conjunto de permissões das quais o criador é detentor (não pode conceder o que não tem).
3. A matriz é o **máximo concedível**; um papel personalizado nunca ultrapassa as linhas da tabela.
4. O plano contratado pode remover permissões (ex.: `analytics.marketing` só a partir do Business) — ver `PAYMENTS_AND_BILLING.md`, secção de features por plano.
5. Negadas por defeito: qualquer permissão não listada.
6. **Escopo adicional:** permissões `AG` com `*` são limitadas no servidor a registos atribuídos ao utilizador — verificação feita no serviço, com teste de acesso cruzado obrigatório.

---

## 4. Verificação na aplicação

- Views Django: `PermissionRequiredMixin` com `permission_key` explícito.
- DRF: permissão custom `HasPermissionKey`.
- Templates: `{{ perms_key|has:"contacts.create" }}` apenas para esconder botões — **nunca** como única defesa.
- Testes: cada permissão tem teste de allow e deny por papel (matriz → testes parametrizados).
- Auditoria: acções `delete`, `export`, `manage` de módulos 01/11/13 geram sempre `audit_log`.

---

**Fim — Permissions Matrix v1.0**
