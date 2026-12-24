# umclique
## Product Requirements Document (PRD)
### CRM, WhatsApp Automation, Marketing & Customer Experience Platform

**Versão:** 1.0  
**Estado:** Documento de referência para desenvolvimento  
**Mercado inicial:** Angola  
**Modelo de negócio:** SaaS + Agência de serviços digitais  
**Arquitectura:** Django Modular Monolith  
**Frontend:** Django Templates  
**Backend:** Python + Django + Django REST Framework  
**Infraestrutura:** Docker + Easypanel

---

# 1. VISÃO GERAL DO PRODUTO

## 1.1. Descrição

O umclique é uma plataforma SaaS multiempresa concebida para ajudar organizações a gerir o relacionamento com os seus clientes, centralizar o atendimento através do WhatsApp, automatizar processos comerciais, gerir campanhas de marketing e acompanhar indicadores de desempenho.

A plataforma será inicialmente orientada para:

- Clínicas e centros médicos.
- Laboratórios de análises clínicas.
- Clínicas dentárias.
- Escolas e universidades.
- Imobiliárias.
- Seguradoras.
- Instituições financeiras.
- Hotéis.
- Outras organizações que prestam serviços directamente ao público.

O umclique deverá permitir que cada organização tenha o seu próprio ambiente de trabalho, com utilizadores, permissões, contactos, canais de comunicação, processos, automações e relatórios independentes.

## 1.2. Visão

Tornar-se uma plataforma de referência em Angola para gestão inteligente do relacionamento com clientes e transformação digital do atendimento empresarial.

## 1.3. Missão

Simplificar a forma como as organizações comunicam, atendem, acompanham e fidelizam os seus clientes através de tecnologia, automação e inteligência artificial.

## 1.4. Proposta de valor

"Transformamos o atendimento e o relacionamento com clientes em processos organizados, inteligentes e mensuráveis."

## 1.5. Objectivos estratégicos

1. Centralizar os canais de atendimento.
2. Eliminar a perda de contactos e oportunidades comerciais.
3. Melhorar o tempo de resposta.
4. Automatizar processos repetitivos.
5. Melhorar a gestão de clientes e oportunidades.
6. Aumentar a conversão comercial.
7. Permitir decisões baseadas em indicadores.
8. Criar uma plataforma escalável para diferentes segmentos empresariais.
9. Gerar receitas recorrentes através de subscrições SaaS.
10. Permitir a prestação de serviços de marketing digital através da própria plataforma.

---

# 2. MODELO DE NEGÓCIO

O umclique terá dois modelos complementares.

## 2.1. Modelo SaaS

A organização subscreve a plataforma e gere autonomamente as suas operações.

A empresa disponibiliza:

- Acesso à plataforma.
- CRM.
- Atendimento WhatsApp.
- Automações.
- Gestão de utilizadores.
- Relatórios.
- Suporte conforme o plano.
- Actualizações do produto.

## 2.2. Modelo de serviços geridos

A empresa umclique também poderá prestar serviços especializados aos seus clientes:

- Configuração e implementação.
- Gestão de WhatsApp.
- Gestão de CRM.
- Criação de workflows.
- Gestão de redes sociais.
- Gestão de campanhas publicitárias.
- Produção de conteúdos.
- Consultoria de transformação digital.
- Formação dos funcionários.
- Análise de desempenho.

A prestação destes serviços deverá ser gerida através de uma área administrativa própria da empresa operadora.

## 2.3. Fontes de receita

| Fonte | Modelo de cobrança |
|---|---|
| Subscrição SaaS | Mensal ou anual |
| Implementação | Pagamento único |
| Gestão de marketing | Mensalidade |
| Gestão de campanhas | Mensalidade ou projecto |
| Desenvolvimento de integrações | Orçamento específico |
| Consultoria | Por projecto |
| Formação | Por sessão ou programa |

## 2.4. Planos comerciais iniciais

Os planos serão configuráveis pelo administrador da plataforma.

**Starter — 100.000 Kz/mês**
- CRM básico.
- Um canal WhatsApp.
- Caixa de entrada partilhada.
- Respostas automáticas básicas.
- Até 2 utilizadores.
- Relatórios básicos.

**Business — 200.000 Kz/mês**
- Tudo do Starter.
- Até 5 utilizadores.
- Gestão de equipas.
- Automações.
- Gestão de marcações.
- Pipeline comercial.
- Indicadores avançados.

**Enterprise — a partir de 350.000 Kz/mês**
- Funcionalidades do Business.
- Gestão de departamentos.
- Integrações personalizadas.
- IA conversacional.
- Permissões avançadas.
- Relatórios executivos.
- Configurações personalizadas.

Os limites, preços e funcionalidades deverão ser editáveis através do painel administrativo.

Os custos variáveis da Meta, publicidade e serviços externos deverão ser tratados separadamente.

---

# 3. PERFIS DE UTILIZADORES

## 3.1. Superadministrador da plataforma

Representa a empresa proprietária do umclique.

Permissões:

- Administrar todas as organizações.
- Criar, suspender e activar organizações.
- Gerir subscrições.
- Configurar planos.
- Consultar métricas globais.
- Gerir integrações.
- Monitorizar utilização.
- Gerir limites de recursos.
- Consultar logs administrativos.
- Gerir configurações globais.

O acesso administrativo não deverá significar acesso irrestrito aos conteúdos privados dos clientes. A consulta de dados operacionais deverá ser controlada e auditada.

## 3.2. Proprietário da organização

É o responsável pela conta empresarial.

Permissões:

- Gerir os dados da organização.
- Convidar utilizadores.
- Definir permissões.
- Gerir departamentos.
- Configurar canais.
- Consultar relatórios.
- Gerir automações.
- Administrar o CRM.
- Consultar subscrições e facturação.

## 3.3. Administrador da organização

Gere as operações internas da organização.

## 3.4. Supervisor

Acompanha os atendentes, oportunidades, conversas e indicadores da equipa.

## 3.5. Atendente

Responsável pelo atendimento.

Permissões:

- Consultar conversas autorizadas.
- Responder mensagens.
- Criar contactos.
- Actualizar contactos.
- Encaminhar conversas.
- Registar tarefas.
- Consultar o histórico permitido.

## 3.6. Gestor de marketing

Responsável por:

- Campanhas.
- Segmentação.
- Conteúdos.
- Leads.
- Relatórios de marketing.
- Acompanhamento de conversões.

## 3.7. Analista

Consulta indicadores e relatórios, sem necessariamente alterar dados operacionais.

## 3.8. Agente de IA

É um agente lógico da plataforma, não uma conta humana.

Poderá:

- Responder a perguntas frequentes.
- Classificar mensagens.
- Consultar bases de conhecimento autorizadas.
- Encaminhar solicitações.
- Executar acções permitidas.
- Solicitar intervenção humana.

---

# 4. ESTRUTURA FUNCIONAL DO SISTEMA

A plataforma será organizada em módulos de negócio.

## MÓDULO 01 — TENANT MANAGEMENT

Responsável pela gestão multiempresa.

Funcionalidades:

1. Cadastro de organizações.
2. Autocadastro empresarial.
3. Activação de conta.
4. Gestão de dados empresariais.
5. Configuração de segmento de negócio.
6. Gestão de estado da organização.
7. Gestão de limites de utilização.
8. Configuração de identidade da organização.
9. Gestão de subscrição.
10. Suspensão e reactivação.

Dados de uma organização:

- Nome empresarial.
- Nome comercial.
- NIF opcional.
- Email.
- Telefone.
- Endereço.
- País.
- Segmento de negócio.
- Website.
- Logótipo.
- Estado.
- Plano contratado.
- Data de adesão.

Cada organização deverá ter isolamento lógico dos seus dados.

## MÓDULO 02 — AUTHENTICATION & USERS

Responsável pela autenticação e autorização.

Funcionalidades:

- Registo.
- Login.
- Logout.
- Recuperação de senha.
- Verificação de email.
- Convites de utilizadores.
- Gestão de sessões.
- Gestão de perfis.
- Gestão de permissões.
- Gestão de papéis.
- Activação e desactivação de utilizadores.

A relação entre utilizador e organização deverá ser representada por uma entidade Membership.

Um utilizador poderá pertencer a mais de uma organização, caso seja autorizado.

Papéis iniciais:

- Owner.
- Admin.
- Supervisor.
- Agent.
- Marketing Manager.
- Analyst.

As permissões deverão ser configuráveis por organização, respeitando os limites do plano contratado.

A matriz papel × módulo × acção é obrigatória e está definida em `docs/PERMISSIONS_MATRIX.md`. Nenhuma funcionalidade será implementada sem que a sua permissão conste dessa matriz.

## MÓDULO 03 — CRM

É o núcleo comercial da plataforma.

### 3.1. Gestão de contactos

Funcionalidades:

- Criar contacto.
- Editar contacto.
- Consultar contacto.
- Eliminar ou anonimizar conforme política aplicável.
- Importar contactos.
- Exportar contactos.
- Pesquisar contactos.
- Filtrar contactos.
- Segmentar contactos.
- Consultar histórico.

Dados principais:

- Nome.
- Apelido.
- Telefone.
- Email.
- Empresa.
- Origem.
- Categoria.
- Etiquetas.
- Estado.
- Responsável.
- Data de criação.
- Última interacção.

Os campos personalizados deverão ser configuráveis por organização.

O telefone deverá ter normalização internacional, preferencialmente em formato E.164.

### 3.2. Gestão de leads

Funcionalidades:

- Criar lead.
- Associar lead a contacto.
- Registar origem.
- Atribuir responsável.
- Classificar interesse.
- Definir prioridade.
- Actualizar estado.
- Registar interacções.
- Converter lead em cliente.

Estados sugeridos:

- Novo.
- Contactado.
- Qualificado.
- Em negociação.
- Convertido.
- Perdido.

### 3.3. Pipeline comercial

Cada organização poderá configurar os seus próprios funis.

Funcionalidades:

- Criar pipeline.
- Criar etapas.
- Mover oportunidades.
- Definir valor estimado.
- Definir probabilidade.
- Associar responsável.
- Definir data prevista de conversão.
- Consultar histórico de alterações.

A interface deverá suportar visualização Kanban e tabela.

### 3.4. Tarefas e acompanhamento

- Criar tarefas.
- Atribuir responsáveis.
- Definir prazos.
- Associar tarefas a contactos.
- Associar tarefas a oportunidades.
- Receber notificações.
- Consultar tarefas pendentes.
- Consultar tarefas atrasadas.

### 3.5. Histórico de relacionamento

Cada contacto deverá possuir uma linha temporal com:

- Mensagens.
- Chamadas registadas.
- Marcações.
- Tarefas.
- Alterações.
- Campanhas recebidas.
- Notas internas.
- Interacções comerciais.

---

## MÓDULO 04 — WHATSAPP MANAGEMENT

Responsável pela integração com o WhatsApp.

### Provedores suportados

A plataforma deve suportar **múltiplos provedores** através de uma camada única de adaptador (`WhatsAppProvider`):

| Provedor | Modelo | Quando usar |
|---|---|---|
| **Meta WhatsApp Cloud API** | Oficial, hospedado pela Meta | Principal — produção, templates aprovados, conformidade |
| **Evolution API** | Self-hosted (API não-oficial) | Alternativa económica/self-hosted, quando a qualificação Meta demorar ou para números secundários |

**Regras:**

- O inbox, contactos e automações **não podem** depender do provedor — tudo acede a uma interface comum (`send_message`, `receive_webhook`, `sync_status`, `list_templates`).
- Cada canal regista o seu `provider` (`meta_cloud` | `evolution_api`) e credenciais próprias.
- Evolution API não suporta o ciclo de templates da Meta — campanhas com templates oficiais exigem provedor Meta.
- A escolha de provedor é por canal/número, configurável pelo Admin da organização.
- Riscos de conformidade da Evolution API (não-oficial) ficam registados em `docs/RISK_REGISTER.md`.

### Integração principal: Meta WhatsApp Cloud API

### 4.1. Gestão de canais

- Associar conta WhatsApp Business.
- Registar número.
- Associar número à organização.
- Guardar identificadores da Meta.
- Gerir tokens de acesso.
- Consultar estado da ligação.
- Renovar credenciais conforme o processo suportado.
- Desactivar canal.
- Monitorizar erros.

As credenciais deverão ser armazenadas de forma segura.

### 4.2. Webhooks

O sistema deverá receber eventos de:

- Mensagens recebidas.
- Mensagens enviadas.
- Mensagens entregues.
- Mensagens lidas.
- Mensagens falhadas.
- Eventos de estado.
- Eventos de conta relevantes.

Requisitos técnicos:

- Validar a verificação inicial do webhook.
- Validar assinaturas dos eventos.
- Evitar processamento duplicado.
- Registar eventos recebidos.
- Processar eventos assincronamente.
- Registar falhas.
- Permitir reprocessamento seguro.

### 4.3. Envio de mensagens

Tipos suportados conforme as capacidades da Meta:

- Texto.
- Imagem.
- Documento.
- Áudio.
- Vídeo.
- Localização.
- Templates aprovados.
- Mensagens interactivas suportadas.

O sistema deverá respeitar a janela de atendimento, os templates aprovados, as políticas de opt-in e as regras de envio da Meta.

### 4.4. Gestão de templates

- Listar templates.
- Sincronizar templates.
- Consultar estado de aprovação.
- Identificar idioma.
- Gerir variáveis.
- Seleccionar template para envio.

### 4.5. Gestão de custos

Registar:

- Tipo de mensagem.
- Canal.
- Data.
- Organização.
- Informação de tarifação disponibilizada pela Meta.
- Custos atribuídos ao cliente, quando aplicável.

---

## MÓDULO 05 — OMNICHANNEL INBOX

Será uma das interfaces mais utilizadas da plataforma.

O objectivo é centralizar as conversas num único ambiente.

### Funcionalidades

- Caixa de entrada.
- Lista de conversas.
- Pesquisa.
- Filtros.
- Conversas não lidas.
- Conversas atribuídas.
- Conversas não atribuídas.
- Atribuição de atendente.
- Transferência de conversa.
- Etiquetas.
- Notas internas.
- Respostas rápidas.
- Histórico.
- Fecho de conversa.
- Reabertura.
- Indicadores de atendimento.

### Estados das conversas

Estados canónicos (valores em inglês no código, rótulos em português na interface):

| Estado | Significado |
|---|---|
| `open` | Conversa activa, a aguardar resposta do atendente |
| `pending` | A aguardar acção externa (ex.: resposta do cliente, template) |
| `resolved` | Resolvida, pode ser reaberta pelo cliente |
| `closed` | Encerrada definitivamente (apenas por atendente/supervisor) |

A atribuição (`assigned_to`) é um **atributo**, não um estado. Uma conversa pode estar `open` com ou sem atendente atribuído.

Transições permitidas:

- `open` → `pending`, `resolved`, `closed`
- `pending` → `open`, `resolved`, `closed`
- `resolved` → `open` (reabertura), `closed`
- `closed` → `open` (reabertura por supervisor)
- Reabertura pelo cliente: `resolved` → `open`

### Interface

A interface deverá ter três áreas:

1. Lista de conversas.
2. Área central de mensagens.
3. Painel lateral de informações do contacto.

Deverá existir actualização em tempo real, utilizando Django Channels ou outra solução compatível quando necessário.

O atendente deverá conseguir consultar o contacto associado sem abandonar a conversa.

---

## MÓDULO 06 — APPOINTMENTS & SCHEDULING

Responsável pela gestão de marcações e reservas.

Inicialmente especializado para clínicas, mas configurável para outros segmentos.

### Escopo por fase

**Básico (MVP — Fase 01/02 inicial):**

- Cadastro de serviços e profissionais.
- Criação manual de marcação (atendente ou proprietário).
- Consulta de agenda (vista diária/semanal por profissional).
- Confirmar, cancelar e remarcar marcação.
- Estados da marcação.
- Lembretes simples via WhatsApp/email.

**Completo (Sprint 08):**

- Gestão de disponibilidade e horários por profissional.
- Prevenção de conflitos de horário para o mesmo recurso.
- Definição de duração por serviço.
- Histórico de alterações (AppointmentStatusHistory).
- Regras de lembrete configuráveis (janelas, canais).
- Marcação mediante regras autorizadas pelo motor de automação.

### Funcionalidades (conjunto completo)

- Cadastro de serviços.
- Cadastro de profissionais.
- Gestão de disponibilidade.
- Gestão de horários.
- Gestão de duração.
- Criar marcação.
- Confirmar marcação.
- Cancelar marcação.
- Remarcar.
- Consultar agenda.
- Enviar lembretes.
- Associar marcação a contacto.
- Consultar histórico.

Estados:

- Requested.
- Confirmed.
- Rescheduled.
- Cancelled.
- Completed.
- No-show.

### Para clínicas

O sistema deverá permitir:

- Gestão de especialidades.
- Gestão de profissionais.
- Gestão de serviços.
- Gestão de horários.
- Identificação administrativa do paciente.
- Confirmação de consultas.
- Lembretes administrativos.

O MVP não deverá funcionar como sistema de prontuário electrónico nem armazenar diagnósticos, prescrições ou resultados clínicos.

---

## MÓDULO 07 — AUTOMATION ENGINE

Motor próprio de automação, sem dependência do n8n.

Será responsável por executar workflows e regras de negócio.

### 7.1. Componentes

**Triggers:**

- Nova mensagem.
- Novo contacto.
- Novo lead.
- Nova marcação.
- Alteração de estado.
- Conversa sem resposta.
- Tarefa vencida.
- Evento agendado.
- Subscrição alterada.

**Conditions:**

- Origem do contacto.
- Etiqueta.
- Estado.
- Segmento.
- Horário.
- Tipo de solicitação.
- Campo personalizado.
- Responsável.
- Plano contratado.

**Actions:**

- Enviar mensagem.
- Criar contacto.
- Actualizar contacto.
- Criar tarefa.
- Atribuir atendente.
- Alterar estado.
- Adicionar etiqueta.
- Enviar notificação.
- Criar marcação mediante regras autorizadas.
- Executar acção de IA.
- Encaminhar conversa.

### 7.2. Workflow Builder

O sistema deverá permitir criar automações sem escrever código.

**Modelo de dados (desde a v1):**

O modelo suporta desde o início grafos de execução: `Workflow` → `WorkflowTrigger` + `WorkflowNode` + `WorkflowEdge`. O primeiro editor é baseado em formulários, mas grava já neste modelo. Isto evita uma reescrita do esquema quando o editor visual for introduzido.

**Primeira versão (editor por formulário):**

- Formulários de configuração.
- Selecção de trigger.
- Configuração de condições (sequência linear de nós).
- Selecção de acções.
- Activação e desactivação.
- Histórico de execução.

**Versão posterior (apenas novo editor, sem alteração de esquema):**

- Editor visual.
- Nós e ligações.
- Ramificações condicionais.
- Temporizadores.
- Execução de workflows encadeados.

### 7.3. Execução

Utilizar Celery e Redis.

Cada execução deverá possuir:

- Organização.
- Workflow.
- Evento de origem.
- Estado.
- Data de início.
- Data de conclusão.
- Resultado.
- Tentativas.
- Erros.
- Logs.

Requisitos:

- Idempotência.
- Retry controlado.
- Backoff.
- Limite de execução.
- Prevenção de ciclos infinitos.
- Monitorização.
- Reprocessamento autorizado.

---

## MÓDULO 08 — KNOWLEDGE BASE & AI AGENTS

Responsável pela criação de assistentes inteligentes especializados.

### 8.1. Bases de conhecimento

Cada organização poderá criar várias bases de conhecimento.

Exemplos:

- Informações institucionais.
- Serviços.
- Especialidades.
- Horários.
- Localização.
- Perguntas frequentes.
- Regulamentos.
- Políticas.
- Documentação comercial.

Fontes suportadas:

- Texto.
- PDF.
- DOCX.
- TXT.
- URLs, numa fase posterior.

### 8.2. Processamento

Pipeline:

1. Receber documento.
2. Validar formato.
3. Extrair texto.
4. Limpar conteúdo.
5. Dividir em segmentos.
6. Criar embeddings.
7. Indexar.
8. Associar à organização.
9. Disponibilizar para pesquisa.

Tecnologia futura: PostgreSQL com pgvector.

### 8.3. Agentes de IA

Uma organização poderá criar múltiplos agentes.

Cada agente terá:

- Nome.
- Descrição.
- Personalidade operacional.
- Instruções.
- Modelo.
- Provider de chat configurável por agente (OpenAI, Gemini, Anthropic, OpenRouter ou Ollama/OpenAI-compatible); credenciais cifradas e isoladas por organização.
- Base de conhecimento.
- Canal associado.
- Horário de funcionamento.
- Limites.
- Acções autorizadas.
- Regras de transferência humana.

### 8.4. Funcionalidades

- Responder a perguntas.
- Consultar bases de conhecimento.
- Identificar intenções.
- Classificar mensagens.
- Resumir conversas.
- Encaminhar solicitações.
- Responder automaticamente a mensagens recebidas no canal associado; depois de uma transferência humana, o agente deixa de responder nessa conversa.
- Recomendar acções.
- Transferir para atendentes.

### 8.5. Segurança da IA

- A IA só poderá consultar dados autorizados.
- Não poderá consultar bases de conhecimento de outras organizações.
- Deverá respeitar permissões.
- Não deverá executar acções financeiras ou administrativas sem autorização.
- Deverá permitir intervenção humana.
- Deverá registar execuções relevantes.
- Deverá controlar tokens e custos.

Para o segmento de saúde, a IA ficará limitada ao atendimento administrativo e informativo, sem diagnóstico ou orientação clínica individualizada.

---

## MÓDULO 09 — MARKETING MANAGEMENT

Responsável pela gestão de actividades de marketing digital.

### Funcionalidades

**Gestão de campanhas:**

- Criar campanha.
- Definir objectivo.
- Definir público.
- Seleccionar segmento.
- Seleccionar canal.
- Definir conteúdo.
- Programar envio.
- Acompanhar resultados.

**Gestão de audiências:**

- Criar segmentos.
- Filtrar contactos.
- Criar listas.
- Excluir contactos sem consentimento.
- Identificar clientes inactivos.
- Consultar origem dos contactos.

**Gestão de conteúdos:**

- Calendário editorial.
- Gestão de publicações.
- Biblioteca de conteúdos.
- Aprovação de conteúdos.
- Registo de campanhas.

**Integrações futuras:**

- Meta Marketing API.
- Facebook Pages.
- Instagram Graph API.
- Google Ads.
- Email marketing.

A publicação e a gestão automática de anúncios só serão implementadas quando existirem as permissões e integrações oficiais necessárias.

### Indicadores

- Contactos alcançados.
- Mensagens enviadas.
- Entregas.
- Cliques.
- Leads.
- Conversões.
- Custo por lead.
- ROI, quando os dados de investimento e receita estiverem disponíveis.

As campanhas de WhatsApp deverão respeitar consentimento, opt-out, templates e políticas da plataforma.

---

## MÓDULO 10 — ANALYTICS & REPORTING

Responsável pela análise de desempenho.

### Dashboard geral

Indicadores:

- Contactos totais.
- Novos contactos.
- Leads.
- Oportunidades.
- Conversões.
- Conversas abertas.
- Conversas resolvidas.
- Tempo médio de resposta.
- Marcações.
- Campanhas activas.
- Tarefas pendentes.

### Dashboard de atendimento

- Conversas por atendente.
- Tempo de primeira resposta.
- Tempo de resolução.
- Conversas sem resposta.
- Volume de mensagens.
- Distribuição por canal.

### Dashboard comercial

- Leads por origem.
- Conversão por etapa.
- Oportunidades abertas.
- Valor estimado do pipeline.
- Vendas registadas.
- Taxa de conversão.

### Dashboard de marketing

- Desempenho de campanhas.
- Contactos adquiridos.
- Conversões.
- Custo por aquisição, quando disponível.

Todos os relatórios deverão respeitar o tenant e as permissões do utilizador.

---

## MÓDULO 11 — SUBSCRIPTIONS & BILLING

Responsável pela gestão comercial da plataforma SaaS.

Funcionalidades:

- Cadastro de planos.
- Preços.
- Ciclos de cobrança.
- Definição de período de assinatura (início e fim).
- Activação manual de subscrição pelo superadministrador (sem depender de gateway de pagamento configurado).
- Limites de utilização.
- Subscrições.
- Períodos de teste.
- Renovação.
- Cancelamento.
- Histórico de pagamentos.
- Facturas.
- Estado de pagamento.
- Gestão de inadimplência.
- Alertas de renovação.

### Limites configuráveis

- Número de utilizadores.
- Número de canais.
- Número de contactos.
- Número de conversas.
- Número de automações.
- Número de agentes IA.
- Consumo de IA.
- Armazenamento.
- Funcionalidades disponíveis.

Os limites deverão ser aplicados por uma camada central de entitlement/usage, não espalhados por condições isoladas em cada módulo.

### Pagamentos

A arquitectura deverá permitir integração com provedores de pagamento disponíveis em Angola e, futuramente, internacionais.

Não assumir que um único meio de pagamento será suficiente.

**Provedores por fase (detalhe em `docs/PAYMENTS_AND_BILLING.md`):**

- **V1:** confirmação manual de pagamento (transferência bancária/depósito) com registo auditado pelo superadministrador + facturação automática no sistema.
- **V1.1:** Multicaixa Express (via parceiro/gateway em Angola) com webhook de confirmação.
- **V2:** meios internacionais (ex.: Stripe) para clientes fora de Angola.

**Requisitos da camada de pagamentos:**

- Interface `PaymentProvider` comum para todos os provedores (adaptadores, conforme secção 6.4).
- Webhooks de pagamento idempotentes (regra global 11).
- Estado da subscrição nunca depende apenas de confirmação do cliente — requer validação do provedor ou do superadministrador.
- Grace period e dunning definidos: 3 dias de tolerância, suspensão aos 7 dias, cancelamento aos 30 dias.

---

## MÓDULO 12 — NOTIFICATIONS

Responsável pelas notificações internas e externas.

Canais:

- Notificações dentro da aplicação.
- Email.
- WhatsApp, quando permitido.
- Notificações de tarefas.
- Alertas de conversas.
- Alertas de subscrição.
- Alertas de automações.
- Alertas de utilização.

---

## MÓDULO 13 — CUSTOMER SUCCESS & SERVICE MANAGEMENT

Este módulo é especialmente importante para o modelo híbrido.

Será utilizado pela empresa proprietária do umclique para gerir os serviços prestados às organizações.

Funcionalidades:

- Cadastro de clientes de serviços.
- Gestão de contratos.
- Gestão de projectos de implementação.
- Onboarding.
- Checklist de implementação.
- Registo de reuniões.
- Tarefas da equipa interna.
- Gestão de pedidos de suporte.
- SLA.
- Registo de intervenções.
- Gestão de serviços contratados.
- Acompanhamento de satisfação.

Este módulo deverá ser separado logicamente dos dados operacionais das organizações clientes.

---

# 5. REQUISITOS NÃO FUNCIONAIS

## 5.1. Performance

### Metas mensuráveis (produção, percentil 95)

| Indicador | Meta |
|---|---|
| Carregamento de páginas (TTFB) | < 500 ms |
| Tempo total de carga de páginas comuns | < 2 s |
| Endpoints de API/HTMX | < 500 ms |
| Actualização do inbox via Channels | < 3 s após evento recebido |
| Webhook da Meta aceite (HTTP 200) | < 2 s (encaminhar para fila) |
| Processamento assíncrono (fila) | 95% das tarefas < 30 s |
| Disponibilidade | ≥ 99,5% mensal |

### Volumes de referência para dimensionamento (12 meses)

- Até 500 organizações activas.
- Até 5.000 utilizadores simultâneos em pico.
- Até 200.000 mensagens/dia processadas.
- Até 5 milhões de contactos no total.

### Regras

- Listagens deverão utilizar paginação (máx. 100 registos por página).
- Pesquisas deverão utilizar índices adequados.
- Processos demorados deverão ser assíncronos (Celery).
- Operações externas (Meta, LLM, pagamentos) não deverão bloquear requisições web.
- Dashboard deverá utilizar consultas optimizadas e cache selectivo.
- Nenhuma consulta N+1 aceitável em listagens principais.

## 5.2. Segurança

- HTTPS obrigatório em produção.
- Hash seguro de passwords.
- Protecção CSRF.
- Protecção XSS.
- Validação de entradas.
- Gestão segura de sessões.
- Rate limiting.
- Gestão de segredos através de variáveis protegidas.
- Auditoria de acções críticas.
- Backups.
- Controlo de acesso por função e organização.

## 5.3. Multi-tenancy

Modelo inicial: shared database e shared schema.

Todas as entidades pertencentes a organizações deverão possuir referência obrigatória ao tenant.

Requisitos:

- Tenant obrigatório.
- Isolamento por queryset.
- Isolamento nas operações de criação e actualização.
- Verificação de tenant nos serviços.
- Verificação nas tarefas Celery.
- Testes de acesso cruzado.
- Auditoria administrativa.

O isolamento não deverá depender exclusivamente de filtros aplicados nas views.

## 5.4. Escalabilidade

- Monólito modular.
- Processamento assíncrono.
- Redis.
- Celery.
- Paginação.
- Cache selectivo.
- Optimização de consultas.
- Armazenamento externo de ficheiros.
- Possibilidade futura de separar serviços.

## 5.5. Disponibilidade

- Health checks.
- Monitorização.
- Logging estruturado.
- Backup automático.
- Recuperação de falhas.
- Monitorização das filas.
- Monitorização dos Webhooks.

---

# 6. ARQUITECTURA TÉCNICA

## 6.1. Stack tecnológica

| Componente | Tecnologia |
|---|---|
| Linguagem | Python |
| Framework | Django |
| API | Django REST Framework |
| Templates | Django Templates |
| Interactividade | HTMX + Alpine.js |
| CSS | Tailwind CSS |
| Componentes | Design System próprio |
| Base de dados | PostgreSQL |
| Cache | Redis |
| Background jobs | Celery |
| Real-time | Django Channels |
| IA | LLM API — adaptador `LLMProvider` com três provedores: `openai` (**activo por defeito**), `openai_compatible`, `ollama` (ver `TECH_DECISIONS.md` TD-05) |
| Embeddings | pgvector |
| WhatsApp | Meta WhatsApp Cloud API + Evolution API (via adaptador `WhatsAppProvider`) |
| Web server | Gunicorn |
| ASGI | Uvicorn ou Daphne |
| Proxy | Gerido pelo Easypanel |
| Containers | Docker |
| Deploy | Easypanel |
| Monitorização | Sentry + logs |

### Justificação

Django Templates será responsável pela renderização das páginas.

HTMX será utilizado para interacções dinâmicas sem recarregar páginas completas.

Alpine.js será utilizado para estados locais de interface, como menus, modais, dropdowns e pequenos controlos.

Tailwind CSS será utilizado para construir um design system consistente.

Django REST Framework continuará disponível para integrações, APIs externas, webhooks e futuras aplicações móveis.

Não teremos uma aplicação Next.js nesta primeira versão.

## 6.2. Arquitectura lógica

Camadas:

1. Presentation Layer.
2. Application Layer.
3. Domain Layer.
4. Infrastructure Layer.
5. Integration Layer.

**Presentation Layer**
- Django Templates.
- HTMX.
- Alpine.js.
- Tailwind CSS.

**Application Layer**
- Views.
- Forms.
- Serializers.
- Application services.
- Permissions.

**Domain Layer**
- Modelos.
- Regras de negócio.
- Serviços de domínio.
- Entidades.
- Estados.

**Infrastructure Layer**
- PostgreSQL.
- Redis.
- Celery.
- File storage.
- Logging.

**Integration Layer**
- WhatsApp.
- IA.
- Email.
- Pagamentos.
- Marketing APIs.

## 6.3. Estrutura de pastas proposta

umclique/

    backend/
        config/
            settings/
                base.py
                development.py
                production.py

            urls.py
            asgi.py
            wsgi.py
            celery.py

        apps/
            core/
            tenants/
            accounts/
            organizations/
            contacts/
            crm/
            inbox/
            conversations/
            whatsapp/
            appointments/
            automation/
            knowledge_base/
            ai_agents/
            marketing/
            campaigns/
            analytics/
            subscriptions/
            billing/
            notifications/
            customer_success/
            audit/

        templates/
            base/
            components/
            layouts/
            dashboard/
            authentication/

        static/
            css/
            js/
            images/

        integrations/
            meta/
            ai/
            payments/
            email/

        requirements/
            base.txt
            development.txt
            production.txt

        manage.py

        tests/
            test_health.py
            test_tasks.py
            test_settings.py

    frontend-assets/
        src/
            css/
            js/
        package.json

    infrastructure/
        docker/
        easypanel/

    docs/
        DATABASE_DESIGN.md
        API_SPECIFICATION.md
        PERMISSIONS_MATRIX.md
        PAYMENTS_AND_BILLING.md
        RISK_REGISTER.md
        SECURITY.md
        UI_ARCHITECTURE.md
        UI_COMPONENTS.md
        CHANGELOG.md

    PRD.md
    DESIGN_SYSTEM.md
    README.md
    docker-compose.yml
    .env.example
    .gitignore
    README.md

Os assets de frontend são compilados e servidos como ficheiros estáticos pelo Django ou por um serviço de estáticos. Não existe necessidade de executar um servidor Next.js.

## 6.4. Padrões de desenvolvimento

- Fat models deverão ser evitados.
- Regras complexas deverão ficar em serviços de domínio ou aplicação.
- Views deverão ser pequenas.
- Forms deverão tratar validações de interface.
- Serializers deverão tratar contratos da API.
- Permissões deverão ser explícitas.
- Consultas deverão ser optimizadas.
- Integrações externas deverão ter adaptadores próprios.
- Tarefas assíncronas deverão ser idempotentes.
- Testes deverão acompanhar cada módulo.

Não criar uma camada de serviços artificial para operações CRUD simples. A arquitectura deverá ser organizada sem excesso de abstrações.

---

# 7. DESIGN SYSTEM E EXPERIÊNCIA DO UTILIZADOR

## 7.1. Objectivo visual

O umclique deverá ter aparência de um produto SaaS empresarial desenvolvido por uma equipa profissional de produto e design.

Não deverá parecer:

- Um template administrativo genérico.
- Um painel Bootstrap sem personalização.
- Uma interface gerada automaticamente por IA.
- Um conjunto de cards repetitivos.
- Um dashboard cheio de gráficos sem utilidade.

O design deverá transmitir:

- Confiança.
- Organização.
- Clareza.
- Modernidade.
- Eficiência.
- Profissionalismo.

## 7.2. Direcção visual

Proposta inicial:

- Interface clara como tema principal.
- Sidebar discreta.
- Cabeçalho compacto.
- Tipografia moderna.
- Cores neutras.
- Uma cor de destaque da marca.
- Ícones consistentes.
- Bordas subtis.
- Sombras moderadas.
- Espaçamento consistente.
- Densidade adequada a aplicações empresariais.

A paleta definitiva será definida depois de aprovarmos a identidade visual.

## 7.3. Tipografia

Sugestões:

- Inter.
- Geist.
- Manrope.

Escolher apenas uma família principal e, se necessário, uma secundária.

## 7.4. Componentes reutilizáveis

Criar componentes próprios:

- Button.
- IconButton.
- Input.
- Select.
- Textarea.
- Checkbox.
- Radio.
- Switch.
- Badge.
- Avatar.
- Dropdown.
- Modal.
- Drawer.
- Tooltip.
- Tabs.
- DataTable.
- Pagination.
- SearchInput.
- FilterBar.
- DatePicker.
- EmptyState.
- LoadingState.
- ErrorState.
- Toast.
- ConfirmationDialog.
- StatCard.
- ChartCard.
- Breadcrumb.
- PageHeader.
- Sidebar.
- Topbar.

Cada componente deverá ter estados definidos:

- Default.
- Hover.
- Focus.
- Active.
- Disabled.
- Loading.
- Error.

## 7.5. Layout principal

A aplicação deverá ter:

**Sidebar**
- Dashboard.
- Inbox.
- CRM.
- Contactos.
- Leads.
- Pipeline.
- Marcações.
- Automações.
- IA e conhecimento.
- Marketing.
- Campanhas.
- Relatórios.
- Definições.

**Topbar**
- Pesquisa global.
- Notificações.
- Ajuda.
- Perfil do utilizador.
- Selector de organização, quando aplicável.

**Main Content**
- Breadcrumb.
- Título da página.
- Descrição curta.
- Acções principais.
- Conteúdo.

A navegação deverá adaptar-se ao papel do utilizador e ao plano da organização.

## 7.6. Princípios contra aparência genérica de IA

1. Não utilizar emojis como substitutos de ícones profissionais.
2. Não colocar gradientes em todos os elementos.
3. Evitar excesso de cards.
4. Evitar títulos e textos genéricos.
5. Não apresentar números fictícios no dashboard.
6. Utilizar dados e estados reais.
7. Manter alinhamento e espaçamento consistentes.
8. Utilizar hierarquia tipográfica.
9. Usar gráficos apenas quando acrescentarem informação.
10. Priorizar tabelas e ferramentas funcionais nos módulos de gestão.
11. Criar estados vazios com instruções úteis.
12. Garantir que os componentes seguem uma linguagem visual comum.

## 7.7. Responsividade

- Desktop: experiência principal.
- Tablet: navegação adaptada.
- Mobile: navegação compacta.
- Inbox: interface optimizada para ecrãs pequenos.

---

# 8. ROADMAP E SPRINTS

O desenvolvimento será dividido em quatro fases e 16 sprints.

Cada sprint deverá produzir um incremento funcional, testado e documentado.

A duração estimada é de 1 a 2 semanas por sprint, dependendo da complexidade e do apoio da IA.

## FASE 01 — FOUNDATION & MVP

Objectivo: construir uma base SaaS funcional e o primeiro produto comercializável.

### SPRINT 01 — Project Foundation

- Criar repositório.
- Configurar Django.
- Configurar ambientes.
- Configurar PostgreSQL.
- Configurar Redis.
- Configurar Docker Compose.
- Configurar Celery.
- Configurar variáveis de ambiente.
- Configurar logging.
- Criar documentação inicial.
- Configurar testes.

**Critérios de aceitação:**

- Projecto executável.
- Base de dados funcional.
- Redis funcional.
- Worker Celery funcional.
- Testes iniciais executáveis.
- Configuração de desenvolvimento separada da produção.

- [x] Sprint concluída

### SPRINT 02 — Authentication & Multi-tenancy

- Criar utilizador personalizado.
- Criar Tenant.
- Criar Organization.
- Criar Membership.
- Implementar login.
- Implementar logout.
- Implementar recuperação de senha.
- Criar roles e permissions.
- Implementar isolamento de dados.
- Criar middleware ou contexto de organização.

**Critérios de aceitação:**

- Utilizador consegue autenticar-se.
- Organização consegue ser criada.
- Utilizador consegue pertencer a uma organização.
- Os dados de diferentes organizações não podem ser acedidos entre si.
- Testes automatizados validam o isolamento.

- [x] Sprint concluída

### SPRINT 03 — Core Dashboard & Design System

- Criar layout principal.
- Criar sidebar.
- Criar topbar.
- Criar dashboard inicial.
- Criar componentes reutilizáveis.
- Implementar design tokens.
- Implementar notificações.
- Implementar navegação por permissões.
- Implementar responsividade.

**Critérios de aceitação:**

- Interface consistente.
- Componentes reutilizáveis.
- Navegação funcional.
- Dashboard sem dados fictícios.
- Layout responsivo.

- [x] Sprint concluída

### SPRINT 04 — CRM Core

- Cadastro de contactos.
- Edição.
- Pesquisa.
- Filtros.
- Etiquetas.
- Campos personalizados.
- Importação CSV.
- Exportação autorizada.
- Histórico.
- Leads.
- Tarefas.

**Critérios de aceitação:**

- CRUD completo.
- Pesquisa funcional.
- Contactos isolados por tenant.
- Importação validada.
- Histórico de operações.

- [x] Sprint concluída

### SPRINT 05 — WhatsApp Integration

- Implementar camada de adaptador de provedor (`WhatsAppProvider`).
- Criar integração Meta.
- Criar integração Evolution API (adaptador — opcional nesta sprint, obrigatória antes do lançamento se usada).
- Configurar credenciais.
- Associar canais.
- Implementar Webhooks.
- Validar assinaturas.
- Receber mensagens.
- Enviar mensagens.
- Processar estados.
- Criar logs.
- Criar tratamento de erros.

**Critérios de aceitação:**

- Mensagens recebidas são registadas.
- Mensagens enviadas são identificadas.
- Eventos duplicados não criam duplicações.
- Tokens são protegidos.
- Erros podem ser monitorizados.

- [x] Sprint concluída

### SPRINT 06 — Unified Inbox

- Lista de conversas.
- Interface de chat.
- Histórico.
- Envio de mensagens.
- Atribuição.
- Transferência.
- Notas internas.
- Etiquetas.
- Estados.
- Actualizações em tempo real.

**Critérios de aceitação:**

- Atendente consegue responder.
- Supervisor consegue distribuir conversas.
- Conversas estão associadas a contactos.
- Histórico preservado.
- Permissões aplicadas.

- [x] Sprint concluída

**Resultado da Fase 01:** MVP de CRM e atendimento WhatsApp funcional.

---

## FASE 02 — OPERAÇÃO E AUTOMAÇÃO

Objectivo: tornar a plataforma capaz de gerir operações empresariais sem depender de ferramentas externas de automação.

- [ ] Sprint concluída

### SPRINT 07 — Automation Engine

- Criar modelo Workflow.
- Criar Trigger.
- Criar Condition.
- Criar Action.
- Criar WorkflowExecution.
- Integrar Celery.
- Criar retries.
- Criar logs.
- Criar interface de configuração.

**Critérios de aceitação:**

- Criar automação.
- Activar e desactivar.
- Executar workflows.
- Consultar histórico.
- Recuperar de falhas controladas.

- [x] Sprint concluída

### SPRINT 08 — Appointments & Scheduling

- Serviços.
- Profissionais.
- Disponibilidade.
- Agenda.
- Marcações.
- Confirmações.
- Cancelamentos.
- Remarcações.
- Lembretes.
- Integração com WhatsApp.

**Critérios de aceitação:**

- Não permitir conflitos de horários para o mesmo recurso.
- Registar alterações.
- Enviar notificações de acordo com as regras.
- Permitir consulta de agenda.

- [x] Sprint concluída

### SPRINT 09 — Knowledge Base & AI Agents

- Gestão de documentos.
- Extracção de texto.
- Segmentação.
- Embeddings.
- Indexação.
- Agentes.
- Configuração de instruções.
- Integração LLM.
- RAG.
- Transferência humana.
- Gestão de custos.

**Critérios de aceitação:**

- Agente responde com base em conteúdo autorizado.
- Não consulta dados de outro tenant.
- Regista execuções.
- Encaminha casos não resolvidos.
- Permite desactivar IA.

- [x] Sprint concluída

### SPRINT 09A — Aditamento: WhatsApp Inteligente, Google Calendar e Omnichat (PRD 15A)

Incremento transversal (Módulos 04, 05, 06, 08 e 09) construído sobre o monolito
Django existente, sem reescrita e sem novas dependências de frontend. Conclui também
as lacunas do Módulo 13 apontadas na auditoria (`docs/AUDITORIA_PRD.md`).

**Atendimento inteligente WhatsApp (Módulos 04/09):**

- [x] Ferramentas reais do agente: `consultar_disponibilidade`, `criar_marcacao`,
  `remarcar_marcacao`, `cancelar_marcacao`, `consultar_marcacao` (autorizadas por agente).
- [x] Execuções classificadas (`conversational` / `rag` / `tool` / `handoff`) com
  fontes, chamadas de ferramenta e latência no histórico do agente.
- [x] Handoff humano com pausa da IA (`ai_paused`) — sem respostas tardias — e
  reautorização pelo botão "Reautorizar IA" no inbox.
- [x] Interruptor de auto-atendimento por canal (`auto_attendance`) sem afectar o
  atendimento humano; pré-visualização isolada com dados fictícios.
- [x] Ecraã de canais: lista (nome, número, estado, último evento, agente) e detalhe
  com credenciais mascaradas, configuração de webhook, teste de ligação, histórico de
  erros e associação do agente.

**Google Calendar (Módulo 08):**

- [x] Cliente OAuth 2.0 sem dependências externas (`urllib`), tokens cifrados por
  organização, nunca expostos a HTML/logs/agentes.
- [x] Associação explícita calendário ↔ profissional; escrita apenas em calendários
  autorizados; free/busy a bloquear disponibilidade (eventos externos nunca viram marcações).
- [x] Sincronização unidireccional idempotente (`eventId` estável), enfileiramento
  transacional, retry único autorizado sem duplicar eventos.
- [x] Confirmação ao cliente apenas após resultado consistente; Google indisponível →
  pendente/falha + handoff, sem confirmação falsa; erros seguros visíveis.
- [x] Remarcar/cancelar actualizam o evento, o histórico e invalidam lembretes.
- [x] Ecraã Google Calendar: ligação (ligar/reautorizar/desligar/testar), calendários
  elegíveis, associações explícitas e regras de sincronização.

**Agenda e Omnichat (Módulos 05/06/08):**

- [x] Agenda com filtros de serviço, estado e origem; indicadores e detalhe de
  sincronização por marcação com retry único.
- [x] Omnichat com painel de contexto off-canvas (400px) e separadores
  Contacto / Histórico / Marcações / Agente, fragmentos HTMX lazy, fecho por
  `Esc`/botão com foco e scroll preservados, e reautorização da IA.
- [x] Inbox com visual tipo WhatsApp: avatares com iniciais, lista de conversas com
  hora/última mensagem/contador, cabeçalho "online", bolhas com hora e ticks de
  entrega (✓/✓✓/✗), fundo de conversa e barra de resposta integrada.
- [x] Layout: formulários em off-canvas (painel deslizante com as mesmas views/URLs)
  e menu Organização/Equipa movido para o menu superior.

**Plataforma (Módulo 13 — auditoria #4):**

- [x] Gestão de planos no painel: preços, dias de teste, funcionalidades (inclui `ai`)
  e limites (inclui `ai_agents`/`ai_tokens`), tudo auditado (`plan.updated`).
- [x] Atribuição manual de planos às organizações com estado actual do plano visível.

**Critérios de aceitação:**

- Webhook sintético → uma conversa, uma resposta da IA e replay idempotente.
- Resposta da KB com fontes do próprio tenant, sem dados inventados.
- Reserva com opções reais e evento Google apenas após resultado consistente.
- Conflito no mesmo recurso → uma reserva vence, a outra recebe alternativas.
- Retry sem duplicar eventos; remarcar/cancelar actualizam evento e histórico.
- Credenciais Google cifradas e isoladas por tenant; Omnichat abre/fecha por teclado
  e botão preservando o contexto.

- [x] Sprint concluída (24/12/2026) — 430 testes automatizados

### SPRINT 10 — Marketing & Campaigns

- Segmentação.
- Listas.
- Campanhas.
- Templates.
- Agendamento.
- Gestão de consentimento.
- Histórico.
- Métricas.
- Gestão de conteúdos.
- Calendário editorial.

**Critérios de aceitação:**

- Campanhas respeitam consentimentos.
- Contactos podem cancelar comunicações.
- Campanhas são registadas.
- Resultados disponíveis para análise.

- [x] Sprint concluída

### SPRINT 11 — Analytics & Reporting

- Dashboard de atendimento.
- Dashboard comercial.
- Dashboard de marketing.
- Relatórios por período.
- Indicadores por atendente.
- Exportação.
- Filtros.
- Gráficos.
- Métricas de conversão.

**Critérios de aceitação:**

- Dados reais.
- Cálculos validados.
- Filtros funcionais.
- Isolamento por organização.

**Resultado da Fase 02:** plataforma operacional com automações, IA, marcações e marketing.

---

## FASE 03 — COMERCIALIZAÇÃO E ESCALA

Objectivo: transformar o umclique num SaaS comercialmente gerível.

- [x] Sprint concluída

### SPRINT 12 — Subscriptions & Billing

- Planos.
- Preços.
- Limites.
- Subscrições.
- Período de assinatura (início/fim).
- Activação manual sem gateway.
- Testes gratuitos.
- Pagamentos.
- Facturação.
- Renovação.
- Cancelamento.
- Inadimplência.
- Controlo de funcionalidades.

**Critérios de aceitação:**

- Criar planos.
- Associar plano a organização.
- Aplicar limites.
- Registar pagamentos.
- Controlar estado da subscrição.
- Activar subscrição manualmente com período definido (sem gateway).

- [x] Sprint concluída

### SPRINT 13 — Superadmin & Platform Management

- Gestão de organizações.
- Gestão de utilizadores.
- Gestão de planos.
- Métricas globais.
- Gestão de canais.
- Gestão de integrações.
- Gestão de utilização.
- Logs.
- Auditoria.

**Critérios de aceitação:**

- Administrador controla a plataforma.
- Acções administrativas auditadas.
- Limites e estados actualizáveis.

- [x] Sprint concluída

### SPRINT 14 — Customer Success & Service Management

- Cadastro de clientes de serviços.
- Contratos.
- Onboarding.
- Projectos.
- Tarefas internas.
- Suporte.
- SLA.
- Registo de intervenções.
- Gestão de serviços.

**Critérios de aceitação:**

- Equipa consegue gerir clientes.
- Serviços são associados a contratos.
- Pedidos de suporte são acompanhados.
- Informação interna permanece protegida.

**Resultado da Fase 03:** produto SaaS comercializável e gestão interna da empresa.

---

## FASE 04 — ESTABILIZAÇÃO E CRESCIMENTO

- [x] Sprint concluída

### SPRINT 15 — Security, Performance & Quality

- Auditoria de permissões.
- Testes multi-tenant.
- Testes de carga.
- Optimização de consultas.
- Segurança dos Webhooks.
- Segurança dos uploads.
- Testes de recuperação.
- Backup.
- Monitorização.
- Optimização de tarefas.

**Critérios de aceitação:**

- Testes críticos aprovados.
- Sem vulnerabilidades críticas conhecidas.
- Backups testados.
- Logs disponíveis.
- Monitorização activa.

- [x] Sprint concluída

### SPRINT 16 — Production Deployment & Launch

- Configurar produção.
- Configurar Easypanel.
- Configurar domínio.
- Configurar SSL.
- Configurar PostgreSQL.
- Configurar Redis.
- Configurar Web e Worker.
- Configurar tarefas agendadas.
- Configurar backups.
- Configurar monitorização.
- Configurar ambiente de demonstração.
- Publicar documentação.

**Critérios de aceitação:**

- Plataforma disponível publicamente.
- HTTPS activo.
- Webhooks acessíveis.
- Processos assíncronos funcionais.
- Backups activos.
- Procedimento de recuperação documentado.

- [x] Sprint concluída

## RISCOS E DEPENDÊNCIAS DO ROADMAP

| # | Risco | Impacto | Prob. | Mitigação |
|---|---|---|---|---|
| R1 | Aprovação/qualificação da conta Meta WhatsApp demorar ou ser recusada | Alto — bloqueia Sprints 05-06 | Média | Iniciar verificação de conta e qualificação de número no Sprint 01; desenvolver inbox com adaptador de canal simulado e identificado como tal (regra 15.1.18); usar Evolution API como canal alternativo durante a espera da qualificação Meta; nunca declarar integração Meta concluída sem teste real |
| R2 | Templates de mensagem recusados pela Meta | Médio — atrasa campanhas | Alta | Começar por templates transaccionais simples; prever estado `REJECTED` e ciclo de revisão no Módulo 04.4 |
| R3 | Provedor de pagamento em Angola não disponível a tempo (Sprint 12) | Alto — bloqueia receita | Média | V1 com confirmação manual + interface `PaymentProvider` + activação manual de subscrição com período definido (secção Módulo 11); decidir gateway até meio da Fase 03 |
| R4 | Custos de LLM não controlados | Médio — margem | Média | Limite de tokens por organização (Módulo 11), registo de consumo (`UsageRecord`), orçamento global e alertas |
| R5 | Requisitos da Lei 22/11 / Agência de Protecção de Dados mais exigentes que o previsto | Alto — legal | Baixa | Rever `SECURITY.md` antes do lançamento comercial; âmbito do MVP limitado a dados administrativos |
| R6 | Escruma do MVP (13 itens) subestimar esforço | Médio — prazo | Alta | Critérios de aceitação por sprint; cortar funcionalidades do backlog antes de reduzir qualidade (secção 13) |
| R7 | Isolamento multi-tenant com fugas de dados | Crítico — segurança | Baixa | Testes de acesso cruzado obrigatórios em cada sprint (secção 5.3); Sprint 15 dedicado a auditoria |

**Regra de gestão de riscos:** qualquer risco que se torne bloqueante é registado em `docs/RISK_REGISTER.md` com dono, data e plano de acção.

---

# 9. ARQUITECTURA DE INFRAESTRUTURA

## 9.1. Ambiente local

Docker Compose deverá disponibilizar:

- Django Web.
- PostgreSQL.
- Redis.
- Celery Worker.
- Celery Beat.
- Serviços de apoio.

## 9.2. Produção com Easypanel

Serviços separados:

1. umclique Web.
2. umclique Worker.
3. umclique Scheduler.
4. PostgreSQL.
5. Redis.

O frontend será servido pelo próprio Django.

Os serviços deverão partilhar configurações e variáveis de ambiente de forma segura.

## 9.3. Ambientes

- Development.
- Staging.
- Production.

Não deverão partilhar credenciais ou bases de dados.

## 9.4. Armazenamento

Os ficheiros enviados pelos clientes deverão utilizar armazenamento persistente compatível com S3, ou serviço equivalente.

Não depender do sistema de ficheiros efémero do container.

---

# 10. MODELO DE DADOS — ENTIDADES PRINCIPAIS

A arquitectura deverá considerar, pelo menos, as seguintes entidades.

> O esquema detalhado — campos, tipos, relações, índices e constraints — está definido em `docs/DATABASE_DESIGN.md`. Este documento é a fonte de verdade para migrations; esta secção é apenas o inventário de alto nível.

**Core**
- Tenant.
- Organization.
- User.
- Membership.
- Role.
- Permission.
- Subscription.
- Plan.

**CRM**
- Contact.
- ContactField.
- ContactTag.
- Lead.
- Pipeline.
- PipelineStage.
- Opportunity.
- Task.
- Activity.

**WhatsApp e Inbox**
- Channel.
- WhatsAppAccount.
- WhatsAppTemplate.
- WebhookEvent.
- Conversation.
- Message.
- ConversationAssignment.
- InternalNote.

**Agendamentos**
- Service.
- Professional.
- Availability.
- Appointment.
- AppointmentStatusHistory.

**Automação**
- Workflow.
- WorkflowTrigger.
- WorkflowNode.
- WorkflowExecution.
- WorkflowLog.

**IA**
- KnowledgeBase.
- KnowledgeDocument.
- DocumentChunk.
- AIModelConfiguration.
- AIAgent.
- AIAgentExecution.

**Marketing**
- Campaign.
- Audience.
- Segment.
- CampaignRecipient.
- CampaignEvent.
- Content.
- EditorialCalendar.

**Financeiro e plataforma**
- Invoice.
- Payment.
- UsageRecord.
- AuditLog.
- Notification.

**Serviços internos**
- ServiceContract.
- ImplementationProject.
- SupportTicket.
- SupportActivity.
- InternalTask.

Todas as entidades organizacionais deverão ter tenant obrigatório, salvo entidades globais que pertençam à própria plataforma.

---

# 11. REQUISITOS LEGAIS E PROTECÇÃO DE DADOS

O sistema deverá considerar a legislação angolana de protecção de dados pessoais, incluindo a Lei n.º 22/11.

Requisitos:

- Política de privacidade.
- Registo de consentimento quando aplicável.
- Gestão de preferências de comunicação.
- Registo de opt-out.
- Controlo de acesso.
- Registo de auditoria.
- Retenção de dados.
- Eliminação ou anonimização.
- Protecção de documentos.
- Gestão de incidentes.
- Contratos de tratamento de dados.

Para clínicas, os dados de saúde são especialmente sensíveis.

A primeira versão deverá privilegiar dados administrativos e de relacionamento, evitando transformar o umclique num sistema de gestão clínica.

A conformidade jurídica e os requisitos aplicáveis perante a Agência de Protecção de Dados deverão ser validados antes da operação comercial com dados pessoais.

---

# 12. REGRAS DE NEGÓCIO GLOBAIS

1. Toda organização deverá possuir um tenant.
2. Todo utilizador deverá possuir Membership para aceder ao ambiente organizacional.
3. Toda operação deverá respeitar o tenant activo.
4. Nenhum utilizador poderá aceder aos dados de outra organização sem autorização explícita.
5. O superadministrador deverá ter permissões próprias e auditadas.
6. Cada organização poderá configurar os seus canais.
7. Cada organização poderá configurar os seus workflows.
8. Cada organização poderá ter múltiplos agentes de IA.
9. Cada organização terá limites definidos pelo plano.
10. A aplicação deverá verificar os limites antes de executar funcionalidades sujeitas a quotas.
11. Eventos externos deverão ser processados de forma idempotente.
12. Falhas de integrações deverão ser registadas.
13. O envio de mensagens deverá respeitar as políticas do canal.
14. As tarefas assíncronas deverão preservar o contexto do tenant.
15. As permissões deverão ser verificadas no servidor.
16. As operações críticas deverão gerar auditoria.
17. Os dados de cada organização deverão possuir políticas de retenção adequadas.
18. As acções de IA deverão respeitar permissões e limites.

---

# 13. CRITÉRIOS GERAIS DE QUALIDADE

Uma funcionalidade só será considerada concluída quando:

- O requisito funcional estiver implementado.
- A interface estiver integrada no design system.
- As permissões estiverem implementadas.
- O isolamento multi-tenant estiver validado.
- Os testes estiverem escritos.
- Os erros estiverem tratados.
- Os logs necessários estiverem disponíveis.
- A documentação estiver actualizada.
- A funcionalidade estiver integrada com os módulos relacionados.

Não considerar um módulo concluído apenas porque a página ou o CRUD está a funcionar.

---

# 14. DEFINIÇÃO DE MVP

O MVP comercial deverá conter obrigatoriamente:

1. Autenticação.
2. Gestão de organizações.
3. Multi-tenancy.
4. Gestão de utilizadores.
5. CRM.
6. Gestão de contactos.
7. Gestão de leads.
8. Integração WhatsApp.
9. Caixa de entrada.
10. Atribuição de atendentes.
11. Respostas e histórico.
12. Automações básicas.
13. Dashboard de atendimento.
14. Gestão básica de marcações.
15. Auditoria e segurança.

A IA avançada, o marketing multicanal, o editor visual de workflows e as integrações financeiras avançadas poderão ser introduzidos depois de validado o MVP.

---

# 15. ESTRATÉGIA DE DESENVOLVIMENTO COM IA ASSISTIDA

O desenvolvimento será realizado com ferramentas de IA integradas no ambiente de programação.

A IA deverá trabalhar com este PRD, com a documentação técnica e com os requisitos de cada sprint.

## 15.1. Regras obrigatórias para a IA

1. Ler o PRD antes de implementar funcionalidades.
2. Respeitar a arquitectura Django.
3. Não introduzir Next.js.
4. Utilizar Django Templates como frontend principal.
5. Utilizar DRF para APIs e integrações.
6. Não introduzir n8n.
7. Utilizar Celery para tarefas assíncronas.
8. Utilizar PostgreSQL.
9. Respeitar a arquitectura multi-tenant.
10. Não criar funcionalidades fora do escopo sem documentar a alteração.
11. Não duplicar lógica de negócio.
12. Não colocar segredos no código.
13. Criar testes para funcionalidades críticas.
14. Documentar alterações arquitecturais.
15. Manter consistência visual.
16. Não substituir componentes existentes sem necessidade.
17. Não utilizar dados fictícios como se fossem reais.
18. Não declarar uma integração concluída sem teste real ou simulação devidamente identificada.
19. Não alterar contratos de API sem documentar a mudança.
20. Implementar funcionalidades em incrementos pequenos e verificáveis.

## 15.2. Fluxo de trabalho recomendado

Para cada sprint:

1. Ler o requisito.
2. Analisar a estrutura existente.
3. Identificar dependências.
4. Propor plano técnico.
5. Implementar.
6. Criar migrations.
7. Criar testes.
8. Executar testes.
9. Corrigir erros.
10. Actualizar documentação.
11. Rever segurança.
12. Fazer commit.

## 15.3. Documentos complementares

Além deste PRD, manter (em `docs/`):

- `DATABASE_DESIGN.md` — esquema completo: entidades, campos, tipos, relações, índices.
- `TECH_DECISIONS.md` — decisões técnicas (versões, testes, CI, LLM) e definição concreta de ambientes.
- `API_SPECIFICATION.md` — endpoints DRF, contratos de webhooks (Meta/pagamentos), convenções HTMX.
- `PERMISSIONS_MATRIX.md` — matriz papel × módulo × acção e regras de configuração por organização.
- `PAYMENTS_AND_BILLING.md` — fluxos de cobrança, provedores por fase, dunning.
- `RISK_REGISTER.md` — riscos activos com dono e plano de acção.
- `SECURITY.md` — controles, segredos, auditoria, resposta a incidentes.
- `DESIGN_SYSTEM.md` — tokens e direcção visual.
- `UI_ARCHITECTURE.md` / `UI_COMPONENTS.md` — estrutura e componentes de interface.
- `CHANGELOG.md` — alterações relevantes por sprint.

O PRD define o que construir. A arquitectura define como construir. O design system define como apresentar. Os documentos de sprint definem o que implementar em cada incremento.

---

# 15A. ADDENDUM DE SPRINT — ATENDIMENTO INTELIGENTE WHATSAPP, GOOGLE CALENDAR E OMNICHAT

Incremento funcional validado no monolito Django existente (sem Next.js, sem reescrita),
reutilizando os adaptadores Meta/Evolution e a cifra Fernet de credenciais existentes.

## Escopo entregue

### 1. WhatsApp inteligente (agente com ferramentas de negócio)

- Agente IA por canal com `auto_attendance` (interruptor de auto-atendimento que não
  afecta o atendimento humano) e execuções classificadas como `conversational`,
  `rag` ou `tool`.
- Ferramentas reais autorizadas por agente: `consultar_disponibilidade`,
  `criar_marcacao`, `remarcar_marcacao`, `cancelar_marcacao`, `consultar_marcacao`.
- Respostas restrictas à base de conhecimento do próprio tenant, com fontes
  (`sources`) registadas em cada execução; nenhum preço/dado inventado.
- Transferência humana (handoff): a conversa fica `ai_paused=True` e atribuída a um
  humano; nenhuma resposta tardia da IA é enfileirada até reautorização
  (`POST /inbox/<id>/ai/resume/`).
- Pré-visualização isolada do agente com dados fictícios (nada é criado, alterado
  ou enviado).

### 2. Agenda + Google Calendar (UmClique como fonte de verdade)

- Cliente Google Calendar sem dependências externas (`urllib`), OAuth 2.0
  (ligar/reautorizar/desligar/testar) e armazenamento de tokens cifrados por
  organização (`GoogleCalendarConnection`), nunca expostos ao agente, ao HTML ou aos logs.
- Associação explícita calendário ↔ profissional (`ProfessionalCalendar`); sem
  associação não há escrita no Google (nunca escrever em calendário pessoal sem
  autorização explícita).
- Disponibilidade cruzada: disponibilidade local + marcações activas + free/busy dos
  calendários associados; eventos externos bloqueiam horários mas nunca são importados
  como marcações (sincronização unidireccional).
- Escrita idempotente com `eventId` estável (`umclique<uuid>`), enfileiramento
  transacional (`transaction.on_commit`) e retry único autorizado sem duplicar eventos.
- Confirmação ao cliente apenas depois de resultado consistente: se a escrita
  obrigatória falhar, a marcação fica `pending`/`failed` (sem confirmação falsa) e a
  conversa é encaminhada para humano; o erro visível é seguro (sem tokens).
- Remarcar/cancelar actualizam o evento Google, o histórico de estados e invalidam
  lembretes anteriores; edições e cancelamentos são feitos sempre no UmClique.

### 3. Ecraãs

- Canais: lista por organização (nome, número, estado, último evento, agente) e
  detalhe com credenciais mascaradas, configuração de webhook, teste de ligação,
  histórico de erros e associação do agente/toggle de auto-atendimento.
- Agente: identidade, instruções, modelo/provider, indexação da KB, ferramentas,
  limites, regras de handoff, pré-visualização isolada e histórico de execuções.
- Agenda: vista dia/semana por profissional/recurso com filtros de serviço, estado e
  origem; indicadores de sincronização Google por marcação; detalhe com origem,
  estado do sync, último erro/último sucesso e retry único autorizado.
- Google Calendar: estado da ligação, calendários disponíveis (só escrita é elegível),
  associações explícitas e regras de sincronização.

### 4. Omnichat modernizado (Inbox)

- Desktop com 3 painéis (sidebar + lista de conversas + conversa) e painel de
  contexto em off-canvas à direita com 400px (360–440px), separadores
  **Contacto / Histórico / Marcações / Agente**.
- Abertura contextual preservando o scroll (conversa e página), fecho por botão ou
  tecla `Esc`, foco guardado/devolvido e armadilha de foco no diálogo (`role="dialog"`,
  `aria-modal`).
- Fragmentos HTMX carregados sob procura por separador (`/inbox/<id>/context/?tab=…`),
  polling de mensagens/lista preservado e tipografia compacta; responsive mobile
  (lista escondida, navegação de regresso, off-canvas ≤92vw).

## Critérios de aceitação (testados)

- Webhook sintético válido → uma única conversa, uma resposta da IA e replay
  idempotente (`duplicate`, sem duplicar conversas/mensagens).
- Handoff sem resposta tardia da IA; reautorização humana volta a enfileirar.
- Resposta da KB com fontes do próprio tenant, sem preço inventado, isolamento
  multi-tenant.
- Reserva com opções reais; evento Google criado apenas após resultado consistente;
  Google indisponível → pendente/sem confirmação falsa.
- Conflito no mesmo recurso: uma reserva vence e a outra recebe alternativas;
  evento externo bloqueia o horário.
- Retry único autorizado sem duplicar eventos; remarcar/cancelar actualizam evento,
  histórico e invalidam lembretes.
- Credenciais Google cifradas e isoladas por tenant, nunca expostas em HTML.
- Omnichat: off-canvas, separadores, fragmentos HTMX, fecho por teclado/botão,
  contexto preservado e vista mobile.

## Validação em staging (honestidade de métricas)

Ambiente de validação **simulado** (`GOOGLE_CALENDAR_SIMULATE=True`,
`AI_PROVIDER_SIMULATE=True`), sem clientes reais e sem chamadas ao Google/Meta
reais. Métricas registadas à parte (com separação clara das métricas de negócio):

- Webhook: ACK HTTP 200 e `process_status` do evento;
- Fila: execução Celery (eager) das tasks de webhook/IA/sync;
- Latência do modelo: `AIAgentExecution.latency_ms`;
- Consulta de disponibilidade: tempo de `list_available_slots` (local + free/busy);
- Sincronização externa: `sync_attempts`, `sync_last_success_at`, `sync_last_error`;
- Entrega de mensagem: estado da `Message` (queued/sent/failed).

As métricas reais de produção (latência Google/Meta, custos de LLM) só poderão ser
reportadas depois de ambiente real configurado — nunca simuladas como reais.

---

# 16. INDICADORES DE SUCESSO DO PRODUTO

## Indicadores operacionais

- Tempo médio de primeira resposta.
- Número de conversas atendidas.
- Taxa de resolução.
- Conversas não respondidas.
- Número de tarefas pendentes.
- Número de marcações.

## Indicadores comerciais

- Leads gerados.
- Leads convertidos.
- Oportunidades abertas.
- Taxa de conversão.
- Clientes adquiridos.
- Receita recorrente mensal.

## Indicadores SaaS

- Organizações activas.
- Utilizadores activos.
- Receita recorrente mensal (MRR).
- Taxa de cancelamento (churn).
- Custo de infraestrutura por organização.
- Custo de IA por organização.
- Utilização por plano.

## Metas iniciais de negócio

- Primeiro piloto funcional.
- 3 a 5 clientes pagantes no lançamento inicial.
- 10 organizações activas na primeira fase comercial.
- Crescimento progressivo da receita recorrente.
- Validação do produto nos segmentos de saúde e serviços.

---

# 17. VISÃO DE EVOLUÇÃO

Após a conclusão das 16 sprints, o umclique poderá evoluir para:

- Aplicação móvel Flutter.
- Integração com Instagram.
- Integração com Facebook Messenger.
- Integração com email.
- Integração com sistemas ERP.
- Integração com sistemas de facturação.
- Portal do cliente.
- API pública para parceiros.
- Marketplace de integrações.
- Workflows visuais avançados.
- Agentes de IA especializados por departamento.
- Inteligência de negócio avançada.

A evolução deverá ser baseada em utilização real e necessidades dos clientes, não apenas na quantidade de funcionalidades.

---

# 18. DECISÃO FINAL DE PRODUTO

O umclique será desenvolvido como uma plataforma SaaS multiempresa, utilizando Django como tecnologia central.

A arquitectura deverá privilegiar:

- Simplicidade operacional.
- Segurança.
- Modularidade.
- Manutenibilidade.
- Experiência de utilização.
- Escalabilidade.
- Propriedade tecnológica.

A primeira prioridade será construir uma base sólida de autenticação, multi-tenancy, CRM e WhatsApp.

A segunda prioridade será automatizar operações.

A terceira prioridade será acrescentar IA, marketing e inteligência de negócio.

A quarta prioridade será comercializar, optimizar e escalar.

**Princípio orientador:**

"Construir uma plataforma empresarial que resolva problemas reais de atendimento e relacionamento com clientes, com tecnologia própria e uma experiência de utilização profissional."

**Fim do PRD — umclique v1.0**
