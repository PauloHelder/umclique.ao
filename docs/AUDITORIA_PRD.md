# Auditoria de implementação do umclique

24 de Dezembro de 2026 · PRD v1.0, incluindo §15A

**Parecer preliminar para lançamento — a conformidade integral não está demonstrada.** Há implementação nos 13 módulos. O fluxo básico de atendimento está representado em código, mas existem lacunas funcionais e critérios de produção por verificar.

## Âmbito e método

Leitura estática dirigida da árvore de trabalho, incluindo alterações locais e ficheiros novos. Cruzei requisitos com rotas, modelos, serviços, templates e testes. As referências abaixo partem de `backend/`. A presença de código ou de testes indica cobertura de implementação. A aceitação exige ainda as verificações do §13. Ausência de evidência nesta revisão não prova ausência em ambientes externos.

## Divergências por prioridade

1. **Alta · Agenda (06).** Em apps/appointments/services.py:809–834 e 1245–1268, mesmo com WhatsApp e email a devolver falso, reminder_sent_at recebe uma data. A pesquisa seguinte ignora essa marcação. Separar tentativa de envio bem-sucedido e testar falha dupla seguida de recuperação, sem duplicados.
2. **Alta · Atendimento (10 e §14).** apps/analytics/services.py:63–90 conta mensagens de saída por agente e conversas não lidas. O relatório não mede conversas por agente, conversas sem resposta, tempos de primeira resposta e resolução ou distribuição por canal. Aceitação sugerida — três respostas do mesmo agente numa conversa contam como uma conversa. Uma mensagem lida sem resposta continua pendente.
3. **Alta para o Business · CRM (03 e 10).** apps/organizations/permissions.py:56–58 declara permissões de funil. Não encontrei em apps/crm/ os modelos ou fluxos para funis configuráveis, etapas, oportunidades com valor, probabilidade, data prevista e vistas Kanban e tabela. apps/analytics/services.py:93–115 calcula conversão global de leads e marcações. Faltam vendas, origem, conversão por etapa e valor do funil. Testar dois funis com etapas distintas, histórico e totais reconciliados.
4. **Média · Planos (§2.4 e 11).** apps/platform_admin/api.py:112–151 suporta criação e actualização. Em templates/platform_admin/plans.html a única acção é activar/desactivar. Disponibilizar edição de preços, limites e funcionalidades no painel com auditoria. apps/billing/services.py:594–643 centraliza quotas. Identifiquei chamadas para utilizadores, contactos, canais, conversas, automações, agentes e tokens. Não encontrei controlo equivalente de armazenamento nas chamadas pesquisadas.
5. **Risco de desempenho · Inbox (05).** apps/whatsapp/inbox_views.py:30 e templates/inbox/_messages.html:1 usam consultas HTMX a cada 3 segundos. O objectivo p95 inferior a 3 segundos fica com pouca margem para rede e servidor. Medir do evento até à apresentação em carga antes de decidir a alteração.
6. **Risco de entrega · §15A.** Novos ficheiros locais de Google, ferramentas de IA, migrações e testes ainda não estavam versionados no início da auditoria. Validar que a versão a publicar inclui as dependências e instala de raiz.

## Matriz funcional

| Módulo | Evidência encontrada | O que falta demonstrar ou completar |
|---|---|---|
| 01 Organizações | `apps/tenants/models.py`, `organizations` e `platform_admin` em `apps/` cobrem contexto, cadastro e estado | Testar suspensão e isolamento em pedidos, exportações e tarefas assíncronas |
| 02 Acesso | `apps/accounts/views.py` e `apps/organizations/models.py` incluem autenticação, Membership, Role e Permission | Verificar edição de permissões por organização, além da atribuição de papéis |
| 03 CRM | `apps/crm/services.py:349,439,564` inclui anonimização e CSV. Existem contactos, leads e tarefas | Funil e oportunidades. Conferir também a linha temporal completa |
| 04 WhatsApp | `apps/whatsapp/providers/` inclui Meta e Evolution. Há rotas de webhook, templates e custos | Confirmar recepção, entrega, janela de atendimento, custos e repetição segura com fornecedores reais |
| 05 Inbox | `apps/whatsapp/inbox_services.py` e `templates/inbox/` cobrem filas, atribuição, histórico, resposta e contexto por HTMX | Validar respostas rápidas, teclado, telemóvel e latência real |
| 06 Agenda | `apps/appointments/views.py` e `google_sync.py` cobrem gestão, associação de calendários e recuperação de falhas | Corrigir lembretes e testar concorrência e sincronização externa |
| 07 Automações | `apps/automation/models.py`, `engine.py` e `views.py` representam grafos, execução, formulários e reprocessamento | Validar a matriz de eventos, condições e acções e o comportamento da fila sob falha |
| 08 IA | `apps/knowledge/` contém agentes, documentos, ferramentas e fornecedores. Há testes de transferência e isolamento | Medir custos e limites e validar respostas fundamentadas com modelos reais |
| 09 Marketing | `apps/marketing/services.py:426–496` e `views.py` incluem campanhas, consentimento, listas e envio | Conferir aprovação editorial, opt-out efectivo e conversões com dados de entrega |
| 10 Indicadores | `apps/analytics/services.py` inclui quatro relatórios | Completar indicadores comerciais |
| 11 Facturação | `apps/billing/models.py` e `apps/platform_admin/` incluem planos, subscrições, facturas, pagamentos e activação manual | Verificar quotas antes de cada operação e transições aos 3, 7 e 30 dias |
| 12 Notificações | `apps/notifications/services.py` cobre notificações internas. A agenda tem email e WhatsApp | Confirmar entrega dos alertas de tarefas, utilização, conversas, automações e subscrição |
| 13 Serviços geridos | `apps/customer_success/models.py` contém contratos, projectos, suporte, actividades e tarefas internas | Validar checklist, SLA, reuniões, satisfação e separação dos dados operacionais |

## Critérios de aceitação

Os 15 itens do §14 têm correspondência estrutural. Os itens 1–4 dependem do isolamento e autenticação, 5–7 do CRM, 8–11 de canais e atendimento, 12–13 de automações e indicadores, 14 da agenda e 15 de auditoria e segurança. Esta correspondência não certifica o MVP.

O §15A tem testes específicos em `tests/test_sprint_acceptance.py:135–807`. Em `config/settings/testing.py` a IA, as campanhas e o Google são simulados e o Celery executa tarefas no próprio processo. O webhook sintético não comprova entrega real pela Meta. Validar um ciclo completo com contas de teste autorizadas e fila real, incluindo falha externa, repetição do evento, transferência para humano e reserva concorrente.

Antes do lançamento, medir o p95 de páginas e APIs, webhook abaixo de 2 s, actualização da caixa abaixo de 3 s e 95% das tarefas abaixo de 30 s. Verificar monitorização e disponibilidade mensal de 99,5%. Ensaiar restauro dos backups de `scripts/` na raiz e reunir evidências de retenção, privacidade, incidentes e validação jurídica do §11. A revisão não constitui certificação jurídica nem ensaio de carga.

O editor visual, canais futuros, pagamentos V1.1/V2 e aplicação móvel não foram tratados como falhas da V1. A revisão não incluiu inspecção visual no navegador nem acesso a produção.


## Resultado da execução local

Em 24/12/2026, a partir de backend/, a suíte pytest com config.settings.testing terminou com **427 testes aprovados em 972,67 segundos**. As divergências acima foram identificadas por leitura do código. A suíte actual passou sem detectar essas lacunas.
