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
- `http://127.0.0.1:8000/appointments/`
- `http://127.0.0.1:8000/knowledge/`
- `http://127.0.0.1:8000/marketing/`
- `http://127.0.0.1:8000/analytics/`
- `http://127.0.0.1:8000/billing/`

Os itens de Plataforma e Customer Success só aparecem/abrem para superadmins:
`/platform/` e `/platform/cs/`.

## 3. Criar utilizadores de teste

Criar um utilizador Owner de teste através do fluxo de organização (`/organizations/new/`)
ou por shell:

```powershell
.\.venv\Scripts\python.exe manage.py shell -c "from apps.accounts.models import User; User.objects.create_user(email='owner@example.com', password='Senha-forte-123', full_name='Owner Teste')"
```

Depois de autenticar, criar a organização em `/organizations/new/`. Com os planos seedados,
essa organização recebe trial Starter.

Para testar a área de plataforma num ambiente **local de teste**, criar/promover um utilizador:

```powershell
.\.venv\Scripts\python.exe manage.py shell -c "from apps.accounts.models import User; u=User.objects.get(email='owner@example.com'); u.is_platform_admin=True; u.save(update_fields=['is_platform_admin'])"
```

Não executar a promoção acima em produção sem autorização. Criar um utilizador separado e
proteger as credenciais.

## 4. Percurso manual recomendado

1. **Organização e permissões:** autenticar o Owner, confirmar o nome da organização e
   navegar como Owner. Adicionar um membro Agent e confirmar que o Agent só vê os registos
   atribuídos/autorizados.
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
6. **Conhecimento/IA:** criar base, carregar TXT/DOCX/PDF pesquisável, aguardar Celery,
   confirmar estado `ready`, criar agente com essa base, testar resposta e handoff. Desactivar
   o agente e confirmar que não executa.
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
