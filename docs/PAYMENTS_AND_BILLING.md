# umclique — Payments & Billing

**Versão:** 1.0
**Estado:** Guia de implementação do Módulo 11 (Sprint 12)
**Relacionado:** `PRD.md` (secções 2.4 e Módulo 11), `DATABASE_DESIGN.md` (secções `plan`, `subscription`, `invoice`, `payment`, `entitlement`)

---

## 1. Objectivo

Cobrar subscrições SaaS em Angola com múltiplos meios de pagamento, sem depender de um único provedor (PRD Módulo 11), e aplicar limites de plano através de uma **camada central de entitlement**.

---

## 2. Planos (seed inicial)

| Plano | Preço mensal | Ciclo anual | Trial | Limites (defaults) |
|---|---|---|---|---|
| **Starter** | 100.000 Kz | 1.000.000 Kz (2 meses grátis) | 14 dias | users=2, channels=1, contacts=5.000, conversations=1.000/mês, automations=3, ai_agents=0, ai_tokens=0 |
| **Business** | 200.000 Kz | 2.000.000 Kz | 14 dias | users=5, channels=2, contacts=25.000, conversations=5.000/mês, automations=20, ai_agents=2, ai_tokens=200k/mês |
| **Enterprise** | 350.000 Kz+ | sob consulta | sob consulta | users=20, channels=5, contacts=100.000, automations=100, ai_agents=10, ai_tokens=1M/mês + features avançadas |

- Todos os valores editáveis pelo superadmin (PRD 2.4).
- `Plan.limits` e `Plan.features` em JSONB — **nunca** hardcodar limites no código.
- Custos variáveis da Meta/publicidade **não** entram no preço do plano (PRD 2.4) — cobrados à parte via `UsageRecord` ou contrato do Módulo 13.

### Features por plano (exemplos de gating)

| Feature | Starter | Business | Enterprise |
|---|---|---|---|
| Kanban pipeline | — | ✅ | ✅ |
| Automações | básicas | ✅ | ✅ |
| Marcações | ✅ | ✅ | ✅ |
| Gestão de equipas | — | ✅ | ✅ |
| IA conversacional | — | ✅ (addons) | ✅ |
| Relatórios avançados | — | ✅ | ✅ |
| Permissões personalizadas | — | — | ✅ |
| Integrações personalizadas | — | — | ✅ |

---

## 3. Arquitectura da camada de pagamentos

```
Billing UI / Checkout
        │
        ▼
SubscriptionService ──► PaymentProvider (interface)
                            ├── ManualProvider        (v1)
                            ├── MulticaixaProvider    (v1.1)
                            └── StripeProvider        (v2)
        │
        ▼
InvoiceService → invoice → payment → EntitlementService → entitlement
```

**Interface `PaymentProvider`** (adaptadores — PRD 6.4):

```python
class PaymentProvider(Protocol):
    key: str  # "manual" | "multicaixa_express" | "stripe"
    def create_charge(self, invoice) -> ChargeRef      # inicia cobrança
    def verify_webhook(self, headers, body) -> bool    # assinatura
    def parse_webhook(self, body) -> PaymentEvent      # idempotente por provider_payment_id
    def refund(self, payment, amount) -> None
```

Regras:

- Webhooks idempotentes: duplicado → `200` sem efeito (regra global 11).
- O estado da subscrição só muda via `SubscriptionService.apply_payment_event()` — único ponto de transição, com auditoria.
- **Nunca** confiar em redirecionamento do cliente como prova de pagamento.

---

## 4. Fluxos

### 4.1 Autocadastro + trial

1. Organização criada → `subscription.status = trialing`, `trial_ends_at = now + trial_days`.
2. `entitlement` materializado com limites do plano escolhido.
3. Aviso aos dias 3, 1 e 0 do fim do trial (notificação + email).
4. Ao fim: `status = past_due` → janela de pagamento de 7 dias → `suspended` → aos 30 dias `cancelled` (dados retidos conforme política de retenção; exportação disponível).

### 4.2 V1 — Confirmação manual (transferência/depósito)

1. Owner abre **Factura** → estado `issued` com referência de pagamento (NIF, montante, número da factura).
2. Cliente transfere/ deposita e envia comprovativo (WhatsApp/email ou upload).
3. Superadministrador valida comprovativo → confirma pagamento (`payment.status=confirmed`, `confirmed_by_id` preenchido) → `invoice=paid` → `subscription=active` / `renewed`.
4. Toda a confirmação gera `audit_log` (acção `billing.payment.confirm`).
5. **Limite:** v1 aceita prova manual apenas — é um risco operacional assumido e registado (R3).

### 4.3 V1.1 — Multicaixa Express (gateway)

- Selecionar gateway em Angola que exponha Multicaixa Express (critérios: API REST, webhooks assinados, conciliação, suporte a AO A).
- Checkout: cliente recebe referência/notificação no telemóvel → confirma com PIN → gateway envia webhook → `PaymentProvider.parse_webhook` → `payment.confirmed`.
- Fallback sempre disponível: se o gateway falhar, voltar ao fluxo manual (4.2).
- Decisão do gateway: até meio da Fase 03 (risco R3) — registar escolha em `CHANGELOG.md`.

### 4.4 V2 — Internacional

Stripe (ou equivalente) para clientes fora de Angola; mesmo `PaymentProvider`, moeda `USD`/`EUR` em `invoice.currency`.

### 4.5 Renovação (Celery beat — `billing.renew_subscriptions`)

| Quando | Acção |
|---|---|
| D-7 | Alerta de renovação ao Owner |
| D-1 | Último alerta |
| D0 | Gerar `invoice` do próximo período → cobrar via provider |
| D+3 | `past_due` + email de falha |
| D+7 | `suspended` — funcionalidades bloqueadas para novas operações, dados preservados |
| D+30 | `cancelled` + notificação de exportação de dados |

Renovação anual: mesmo fluxo com `billing_cycle=annual`.

### 4.6 Activação manual de subscrição com período definido (sem gateway)

Cenário: ainda não existe gateway de pagamento configurado (ou a organização fechou acordo offline). O superadmin activa a subscrição manualmente, com período definido — a plataforma funciona em regime total sem dependência de integração de pagamentos.

**Fluxo:**

1. Superadmin abre `/platform/organizations/<org>/subscription/` → **Activar manualmente**.
2. Escolhe: plano, **data de início**, **data de fim** e ciclo (mensal/anual).
3. `subscription.status = active`, `activation_mode = manual`, `current_period_start/end` = período escolhido.
4. `entitlement` materializado imediatamente — plataforma desbloqueada.
5. Tudo auditado (`audit_log`, acção `billing.subscription.manual_activate`).

**Regras:**

| Regra | Valor |
|---|---|
| Período obrigatório | Sim — sem `current_period_end` não há activação manual |
| Pagamento associado | Opcional — pode registar depois via fluxo 4.2 (`payment` com `provider=manual`) |
| Alertas de fim de período | D-7, D-3, D-1 (mesma lógica da renovação) |
| Ao fim do período | `past_due` → janela de 7 dias → `suspended` (mesmo fluxo 4.5) |
| Renovação | Manual (novo período) ou migração para gateway quando disponível |
| Migrar para gateway | Permitido a qualquer momento: `activation_mode` passa a `gateway`, histórico preservado |
| Limite | Apenas superadmin; nunca o Owner (PRD Módulo 11 — billing da plataforma é da operadora) |

**Âmbito:** esta via cobre a fase pré-gateway (risco R3) e acordos empresariais fora do self-service. Não substitui o fluxo 4.2 para clientes que já têm factura emitida.

### 4.7 Upgrade/downgrade

- **Upgrade:** imediato, prorata (cobrar diferença do período actual), `entitlement` actualizado na hora.
- **Downgrade:** efectivo no fim do período actual; `entitlement` mantém valores até `current_period_end`.
- Alterações de plano do Owner ficam em `audit_log`.

### 4.8 Cancelamento

- Pelo Owner em `/settings/billing/` → `cancel_at = current_period_end`; acesso até lá; depois segue D+30 acima.
- Reativação antes do fim: limpar `cancel_at`.

---

## 5. Entitlement / usage (camada central — PRD Módulo 11)

```python
def check(tenant, resource, quantity=1) -> None  # lança EntitlementExceeded se exceder
```

- Chamado **antes** de criar utilizador, canal, contacto, automação, agente IA, mensagem etc.
- `entitlement.limits_snapshot` (do plano) + `overrides` (superadmin) → valor efectivo.
- Consumo registado em `UsageRecord` (recursos contáveis: `ai_tokens`, `messages_out`, `storage_bytes`).
- **Nenhuma condição de quota avulsa em views** — apenas esta camada (PRD Módulo 11).
- Alertas de utilização a 80% e 100% do limite (`notifications.type=usage.limit`).

---

## 6. Facturas

- Numeração sequencial por organização: `INV-<org>-000123`, única.
- PDF gerado async (Celery), guardado em S3, `pdf_url` preenchido.
- Campos legais: número, data, dados da organização (nome, NIF se existir), período, moeda, montante, IVA quando aplicável — **validar regra de IVA com contabilidade antes do lançamento**.
- Exportação de histórico para o superadmin.

---

## 7. Segurança e auditoria

- Webhooks de pagamento: verificação de assinatura obrigatória; corpo bruto guardado em `payment.raw_webhook`.
- Confirmação manual: sempre `confirmed_by_id` + `audit_log`.
- Nenhum dado de cartão/credencial guardado na plataforma (o gateway é o titular).
- Reembolsos: apenas superadmin, com motivo, `payment.status=refunded`, auditado.
- Conciliação mensal: relatório `invoice` vs `payment` vs `subscription` — tarefa agendada, divergências geram alerta.

---

## 8. Critérios de aceitação (Sprint 12)

- [ ] Planos criados/editáveis pelo superadmin.
- [ ] Trial automático com expiração e suspensão.
- [ ] Activação manual com período definido funciona sem gateway (teste: activar, expirar, suspender).
- [ ] Factura gerada e paga (fluxo manual) renova subscrição.
- [ ] Falha de pagamento percorre past_due → suspended → cancelled.
- [ ] Entitlement bloqueia recurso acima do limite com erro `entitlement_exceeded` (teste por recurso).
- [ ] Upgrade aplica prorata; downgrade espera fim de período.
- [ ] Webhook de pagamento idempotente (teste de duplicado).
- [ ] Todas as transições de estado auditadas.

---

**Fim — Payments & Billing v1.0**
