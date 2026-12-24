# Guia passo a passo para testar a aplicação

Este procedimento cobre a aplicação web, tarefas assíncronas, API, isolamento, billing e
Customer Success. Os providers externos continuam a exigir credenciais próprias; nenhum
passo abaixo afirma validação Meta em produção.

## 1. Requisitos e configuração local

Requisitos: Git, Docker Desktop/Compose e Python 3.13+ (o ambiente virtual já incluído no
workspace também pode ser usado).

Na raiz do repositório:

```powershell
Copy-Item .env.example .env
docker compose up -d db redis
```

Na pasta `backend`:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements\development.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_roles
.\.venv\Scripts\python.exe manage.py seed_plans
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

`seed_plans` cria Starter, Business e Enterprise sem substituir alterações existentes.
Organizações novas passam a iniciar um trial Starter se esse plano estiver criado. Instalações
antigas sem subscrição continuam acessíveis até serem associadas a um plano.

## 2. Iniciar web, worker e scheduler

Abrir três terminais, todos na pasta `backend`:

```powershell
# Terminal 1 — interface e API
.\.venv\Scripts\python.exe manage.py runserver
```

```powershell
# Terminal 2 — envios, processamento de documentos e automações
.\.venv\Scripts\python.exe -m celery -A config worker -l info
```

```powershell
# Terminal 3 — lembretes, campanhas agendadas e ciclo de subscrições
.\.venv\Scripts\python.exe -m celery -A config beat -l info
```

Validar no browser:

- `http://127.0.0.1:8000/health/` — estado da base de dados, Redis e worker.
- `http://127.0.0.1:8000/auth/login/` — login.
- `http://127.0.0.1:8000/auth/signup/` — registo público de conta.
- `http://127.0.0.1:8000/organizations/team/` — equipa e convites.
- `http://127.0.0.1:8000/appointments/`
- `http://127.0.0.1:8000/knowledge/`
- `http://127.0.0.1:8000/marketing/`
- `http://127.0.0.1:8000/analytics/`
- `http://127.0.0.1:8000/billing/`

Os itens de Plataforma e Customer Success só aparecem/abrem para superadmins:
`/platform/` e `/platform/cs/`.

## 3. Criar utilizadores

A aplicação tem três formas de criar utilizadores (PRD Módulo 02):

**a) Registo público (conta nova sem organização)**

1. Abrir `http://127.0.0.1:8000/auth/signup/` (ligação "Cria uma" na página de login).
2. Preencher nome, email e palavra-passe (mínimo 10 caracteres) e submeter.
3. A conta é criada, a sessão inicia e a aplicação encaminha para `/organizations/new/`
   (criar a organização). Um email de confirmação é enviado para o endereço indicado —
   em desenvolvimento o backend de email é SMTP local (Mailhog, porta 1025); sem Mailhog,
   definir `EMAIL_BACKEND=django.core.mail.backends.console.EmailBackend` no `.env` para
   ver o link no terminal. Abrir o link confirma o email (`/auth/verify-email/...`).
4. Repetir o registo com o mesmo email → erro "Já existe uma conta com este email."
   (o registo tem limite por IP: `SIGNUP_THROTTLE_ATTEMPTS`, omissão 10/hora).

**b) Convite pela página da Equipa (fluxo normal de uma organização)**

1. Autenticar como Owner/Admin e abrir **Equipa** no menu (`/organizations/team/`).
2. Preencher email, nome (só se o email ainda não tiver conta), escolher papel e
   **Enviar convite**. O utilizador novo é criado sem palavra-passe e fica com a
   membership **pendente** ("Convite pendente" na tabela); o email de convite traz o
   link para definir a palavra-passe (contas novas) ou para entrar (contas existentes).
3. Quem entra com uma sessão pendente tem o convite aceite automaticamente — confirmar
   que o estado muda para "Activo" e que o utilizador passa a ver a organização.
4. Botões disponíveis: **Reenviar convite** (membros pendentes), alterar **Papel**
   (não no próprio utilizador; o último Owner não pode ser rebaixado) e **Remover**
   (não a si próprio; o último Owner não pode ser removido). Um Agent não abre a página
   (403) e um Supervisor vê mas não convida (403).
5. O limite de utilizadores do plano é aplicado no convite (billing `users`).

**c) Superadmin em `/platform/users/`**

1. Autenticar como superadmin e abrir **Plataforma → Utilizadores**.
2. Clicar em **Novo utilizador**, preencher email, nome, palavra-passe e (opcional)
   organização + papel — com organização, o utilizador recebe membership activa de imediato.
3. Confirmar o utilizador na listagem (com pesquisa por email) e o evento
   `user.created` em **Plataforma → Auditoria**. Activar/Desactivar e acesso CS
   continuam disponíveis na mesma linha. Não-superadmins recebem 403.
4. O mesmo fluxo existe na API: `POST /api/v1/platform/users/` (ver
   [`API_TESTING.md`](API_TESTING.md)).

Para promover um utilizador existente a superadmin num ambiente **local de teste**:

```powershell
.\.venv\Scripts\python.exe manage.py shell -c "from apps.accounts.models import User; u=User.objects.get(email='owner@example.com'); u.is_platform_admin=True; u.save(update_fields=['is_platform_admin'])"
```

Não executar a promoção acima em produção sem autorização. Criar um utilizador separado e
proteger as credenciais.

## 4. Percurso manual recomendado

1. **Organização e permissões:** autenticar o Owner, confirmar o nome da organização e
   navegar como Owner. Abrir **Equipa** (`/organizations/team/`), convidar um membro
   Agent pelo email, definir a password pelo link recebido, entrar como Agent e confirmar
   que só vê os registos atribuídos/autorizados (e que não abre a Equipa — 403).
2. **CRM:** criar contacto, editar, pesquisar, adicionar etiqueta, importar/exportar CSV,
   criar lead, converter lead e criar/concluir tarefa.
3. **Inbox/WhatsApp:** criar um canal de teste/provider disponível, validar estados do canal,
   receber uma mensagem de webhook simulada, abrir a conversa, atribuir, responder, adicionar
   nota interna e fechar/reabrir. Inbox actualiza por polling HTMX (3 s).
4. **Automações:** criar workflow, configurar gatilho/acção, activar, provocar o evento e
   consultar execução/logs; testar desactivação e reprocessamento de falha.
5. **Marcações:** criar serviço, profissional e horário; criar uma marcação dentro do horário,
   confirmar, remarcar, cancelar e consultar histórico. Tentar duplicar o horário e confirmar
   conflito HTTP 409.
6. **Conhecimento/IA:** configurar embeddings para a organização (OpenAI, Gemini ou Ollama),
   criar base, carregar TXT/DOCX/PDF pesquisável, aguardar Celery e confirmar estado `ready`.
   Criar agente com provider/modelo/chave e associar a base. Para teste WhatsApp, associar um
   canal de teste, activar o agente e enviar uma mensagem inbound controlada: verificar a
   execução IA e a resposta. Conversas atribuídas a humanos não recebem resposta automática;
   sem contexto relevante, o agente faz handoff. Reindexar documentos após mudar embeddings.
   Desactivar o agente e confirmar que não executa. Não testar providers reais em produção
   com dados de clientes; usar settings simuladas ou um canal de sandbox/teste.
7. **Marketing:** criar lista/segmento, atribuir consentimento `opted_in`, criar campanha,
   agendar/cancelar, enviar e consultar métricas. Repetir com contacto sem consentimento e
   confirmar que é ignorado. Testar `STOP`/`PARAR` ou link de cancelamento.
8. **Analytics:** filtrar por datas, consultar relatórios permitidos pelo papel e exportar CSV.
   Tentar datas inválidas e confirmar HTTP 400.
9. **Billing:** iniciar trial, criar factura, registar pagamento pendente como Owner; como
   superadmin confirmar em `/platform/payments/` e validar que a factura/subscrição mudam.
   Testar expiração, suspensão e cancelamento com os testes automatizados (não alterar datas
   reais da base de dados).
10. **Customer Success:** como superadmin, criar serviço, contrato, projecto, ticket, intervenção
    interna e tarefa; mudar estados e confirmar que o Owner da organização cliente não acede
    à área interna.
11. **Isolamento:** repetir consultas usando o token/`X-Organization-ID` de outra organização;
    os recursos privados devem devolver 404 ou não aparecer.

## 5. Testes automatizados e lint

Na pasta `backend`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe manage.py check --settings=config.settings.testing
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run --settings=config.settings.testing
```

Os testes usam PostgreSQL de teste e mocks/simuladores locais; não enviam campanhas reais nem
validam a conta Meta em produção.

## 6. Testar a API

Usar o guia prático [`API_TESTING.md`](API_TESTING.md), que inclui autenticação Token,
`X-Organization-ID`, exemplos PowerShell, upload multipart, paginação, campanhas, billing e
endpoints de superadmin.

## 7. Integrações e verificações fora do ambiente local

- **WhatsApp Meta:** falta configurar credenciais aprovadas, URL pública HTTPS, webhook e
  template aprovado e executar teste real. Até lá, manter provider/testes simulados e não
  declarar validação Meta em produção.
- **LLM:** a chamada real só ocorre com provider e credenciais/base URL configurados; os testes
  usam provider simulado ou mock HTTP.
- **Produção:** deploy Easypanel, domínio/SSL, backups agendados, restore em base isolada,
  Sentry e monitorização precisam de execução no ambiente alvo. Ver
  [`DEPLOYMENT.md`](DEPLOYMENT.md) e [`OPERATIONS.md`](OPERATIONS.md).

## 8. Testes do Sprint (aceitação) e métricas de validação

Os cenários de aceitação do addendum do PRD estão em
`backend/tests/test_sprint_acceptance.py` (correr com os comandos da secção 5):

- webhook sintético → uma conversa, uma resposta da IA e replay idempotente;
- handoff sem resposta tardia + reautorização humana;
- resposta só com fontes da KB do próprio tenant, sem preço inventado;
- reserva com opções reais e evento Google apenas após resultado consistente;
- Google indisponível → pendente/sem confirmação falsa;
- conflito no mesmo recurso (uma reserva vence, a outra vê alternativas) e evento
  externo a bloquear horários;
- retry único sem duplicar eventos; remarcar/cancelar actualizam evento, histórico
  e invalidam lembretes;
- isolamento multi-tenant e credenciais Google cifradas sem exposição em HTML;
- Omnichat: off-canvas 400px, separadores, fragmentos HTMX, fecho por `Esc`/botão,
  contexto preservado e vista mobile.

**Métricas de validação em staging (separadas das métricas de negócio):** o addendum
do PRD (secção 15A) define as métricas por categoria — ACK do webhook, execução da
fila, latência do modelo (`AIAgentExecution.latency_ms`), consulta de disponibilidade,
sincronização externa (`sync_*`) e entrega de mensagens. O ambiente de validação é
**simulado** (`GOOGLE_CALENDAR_SIMULATE=True`, `AI_PROVIDER_SIMULATE=True`), sem
clientes reais: latências/custos reais do Google e dos LLMs só podem ser reportados
depois de ambiente real configurado.
