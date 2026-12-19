# umclique — Risk Register

**Versão:** 1.0
**Revisão:** ao início de cada sprint e sempre que um risco mudar de estado
**Relacionado:** `PRD.md` (secção "Riscos e dependências do roadmap")

---

## Como usar

- **Dono:** obrigatório — sem dono, o risco não está gerido.
- **Estado:** `aberto` → `mitigado` → `fechado` | `realizado` (o risco ocorreu).
- Qualquer risco que se torne bloqueante é levado à revisão da sprint com plano de acção.
- Prazos em relação ao início do desenvolvimento (S1 = primeira sprint).

---

## Riscos activos

### R1 — Qualificação da conta Meta WhatsApp

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Alto — bloqueia Sprints 05-06 (Inbox depende do canal) |
| **Probabilidade** | Média |
| **Dono** | Tech Lead |
| **Prazo** | Iniciar no S1; conclusão até S4 |

**Descrição:** a verificação de conta Meta Business, qualificação de número e aprovação de número têm prazos externos imprevisíveis e podem falhar por documentos/conta.

**Mitigação:**
1. Criar conta Meta Business e submeter verificação no **Sprint 01** (não no 05).
2. Desenvolver todos os módulos de inbox contra um **adaptador de canal simulado**, claramente identificado como simulação (regra 15.1.18 — nunca declarar integração real sem teste real).
3. **Plano B activo:** implementar o adaptador Evolution API (PRD Módulo 04) — permite operar canais reais enquanto a qualificação Meta está pendente.
4. Critério de aceitação do Sprint 05 só fecha com teste real de envio/recebimento num número de produção (Meta ou Evolution, identificando qual).

**Gatilho de escalação:** sem qualificação de número até S4 → rever roadmap com o cliente/patrocinador.

---

### R2 — Recusa de templates pela Meta

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Médio — atrasa campanhas e lembretes |
| **Probabilidade** | Alta |
| **Dono** | Tech Lead |
| **Prazo** | Contínuo desde S5 |

**Mitigação:** começar por templates `UTILITY` simples (confirmação, lembrete); tratar estado `REJECTED` como fluxo normal com `rejected_reason` visível e ciclo de revisão no UI (Módulo 04.4); nunca enviar mensagens de marketing fora da janela/sem opt-in.

---

### R3 — Indisponibilidade de gateway de pagamento em Angola

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Alto — Sprint 12 depende de decisão |
| **Probabilidade** | Média |
| **Dono** | Fundador / Superadmin |
| **Prazo** | Decisão até meio da Fase 03 |

**Mitigação:** v1 com confirmação manual + interface `PaymentProvider` (ver `PAYMENTS_AND_BILLING.md` §4.2) + **activação manual de subscrição com período definido** (§4.6) — a plataforma opera sem gateway desde o dia 1; avaliar gateways com critérios definidos; fallback manual mantido sempre.

---

### R4 — Custos de LLM sem controlo

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Médio — afecta margem |
| **Probabilidade** | Média |
| **Dono** | Tech Lead |

**Mitigação:** `max_tokens_por_dia` por agente, `UsageRecord` com custo por execução, alertas a 80% do orçamento, dashboard de custo por organização (Módulo 10), corte automático ao limite.

---

### R5 — Conformidade com a Lei 22/11 / Agência de Protecção de Dados

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Alto — legal, pode bloquear operação comercial |
| **Probabilidade** | Baixa |
| **Dono** | Fundador |
| **Prazo** | Antes do primeiro cliente pagante |

**Mitigação:** âmbito do MVP restrito a dados administrativos (PRD 11); `consent_record` e audit logs desde cedo; **revisão jurídica externa obrigatória** antes do lançamento comercial; `SECURITY.md` com política de retenção e incidentes.

---

### R6 — Subestimação do esforço do MVP

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Médio — prazo |
| **Probabilidade** | Alta |
| **Dono** | Tech Lead |

**Mitigação:** critérios de aceitação por sprint; cortar funcionalidades do backlog antes de reduzir qualidade (PRD secção 13); medir velocidade real nas primeiras 3 sprints e repriorizar.

---

### R7 — Fuga de dados entre tenants

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Crítico — segurança e confiança |
| **Probabilidade** | Baixa (com testes) |
| **Dono** | Tech Lead |

**Mitigação:** 4 camadas de isolamento (manager, middleware, serviço, Celery — `DATABASE_DESIGN.md` §1.1); teste de acesso cruzado obrigatório por módulo; auditoria dedicada no Sprint 15; code review com checklist de tenant.

---

### R8 — Perda de tokens/permanência WhatsApp (revogação Meta)

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Alto — canal de clientes cai |
| **Probabilidade** | Baixa |
| **Dono** | Tech Lead |

**Mitigação:** tokens cifrados, monitorização de `token_expires_at`, renovação automática via system user, alerta ao tenant quando `channel.status=degraded`, procedimento de recuperação documentado.

---

### R9 — Infraestrutura single-server (Easypanel) em pico

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Médio — performance |
| **Probabilidade** | Média |
| **Dono** | Tech Lead |
| **Prazo** | Rever após 10 organizações activas |

**Mitigação:** metas de performance da PRD 5.1 como critério; Celery separado do web; cache Redis; alertas de fila > 1 min; plano de escala vertical documentado antes de atingir 500 tenants.

---

### R10 — Uso da Evolution API (API não-oficial)

| | |
|---|---|
| **Estado** | aberto |
| **Impacto** | Médio/Alto — bloqueio ou ban do número pela Meta |
| **Probabilidade** | Média |
| **Dono** | Tech Lead |
| **Prazo** | Rever antes de activar canais Evolution em produção |

**Descrição:** a Evolution API não é uma integração oficial da Meta. Números canais Evolution podem ser sinalizados/bloqueados, e não há suporte oficial nem SLA.

**Mitigação:**
1. Arquitectura com adaptador (`WhatsAppProvider`) — migrar canal Evolution para Meta sem perder conversas (dados já no modelo interno).
2. Restringir Evolution a canais secundários/arranque, nunca a canais críticos de clientes Enterprise.
3. Comunicar a limitação ao cliente antes da activação (transparência).
4. Preferir sempre Meta Cloud API em produção quando a qualificação estiver concluída.

---

## Riscos fechados

*(registo histórico — data, resolução)*

| ID | Risco | Estado | Data | Resolução |
|---|---|---|---|---|
| — | — | — | — | — |

---

**Fim — Risk Register v1.0**
