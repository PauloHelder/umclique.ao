# Guia de teste da API umclique

Este guia usa a API REST implementada em `/api/v1/`. Para a especificação de payloads e
permissões, consultar também [`API_SPECIFICATION.md`](API_SPECIFICATION.md) e
[`PERMISSIONS_MATRIX.md`](PERMISSIONS_MATRIX.md).

## 1. Preparar o ambiente

Na raiz do repositório, iniciar PostgreSQL e Redis:

```powershell
docker compose up -d db redis
```

Na pasta `backend`:

```powershell
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py seed_roles
.\.venv\Scripts\python.exe manage.py seed_plans
.\.venv\Scripts\python.exe manage.py runserver
```

O endereço local é `http://127.0.0.1:8000`. A API requer autenticação Token, excepto
`GET /api/v1/billing/plans/` e os webhooks. Os endpoints de organização também exigem
`X-Organization-ID`, excepto os endpoints `/platform/...` reservados a superadmins.

## 2. Autenticar e seleccionar a organização (PowerShell)

Criar uma organização pela interface em `/organizations/new/` (ou usar uma organização
existente). O endpoint `/api/v1/me/` devolve os `public_id` das organizações acessíveis.

```powershell
$base = "http://127.0.0.1:8000"
$login = Invoke-RestMethod -Method Post `
  -Uri "$base/api/v1/auth/token/" `
  -ContentType "application/json" `
  -Body (@{ email = "owner@example.com"; password = "Senha-forte-123" } | ConvertTo-Json)

$token = $login.token
$auth = @{ Authorization = "Token $token" }
$me = Invoke-RestMethod -Uri "$base/api/v1/me/" -Headers $auth
$orgId = $me.memberships[0].organization.public_id
$headers = @{
  Authorization = "Token $token"
  "X-Organization-ID" = $orgId
}
```

Se o utilizador tiver várias organizações, escolhe a correcta através do `public_id`
pretendido. Não enviar `tenant_id` no corpo do pedido.

## 3. Exemplos de pedidos

### Contactos, leads e tarefas

```powershell
$contact = Invoke-RestMethod -Method Post -Uri "$base/api/v1/contacts/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ first_name = "Aida"; phone = "+244900000001"; email = "aida@example.com" } | ConvertTo-Json)

Invoke-RestMethod -Uri "$base/api/v1/contacts/?q=Aida" -Headers $headers

Invoke-RestMethod -Method Patch -Uri "$base/api/v1/contacts/$($contact.public_id)/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ company = "Empresa de Teste" } | ConvertTo-Json)

$lead = Invoke-RestMethod -Method Post -Uri "$base/api/v1/leads/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ title = "Pedido de proposta"; contact = $contact.public_id; status = "new" } | ConvertTo-Json)

$task = Invoke-RestMethod -Method Post -Uri "$base/api/v1/tasks/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ title = "Ligar ao contacto"; contact = $contact.public_id; priority = "high" } | ConvertTo-Json)
```

### Marcações

As entidades ligadas (`contact`, `professional`, `service`) têm de pertencer à organização
activa. Criar primeiro serviço, profissional e disponibilidade; depois criar a marcação.

```powershell
$service = Invoke-RestMethod -Method Post -Uri "$base/api/v1/services/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ name = "Consulta"; duration_minutes = 30 } | ConvertTo-Json)

$professional = Invoke-RestMethod -Method Post -Uri "$base/api/v1/professionals/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ full_name = "Profissional de Teste" } | ConvertTo-Json)

$availability = Invoke-RestMethod -Method Post -Uri "$base/api/v1/availabilities/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{
    professional = $professional.id
    weekday = (Get-Date).DayOfWeek.value__
    start_time = "08:00"
    end_time = "18:00"
  } | ConvertTo-Json)

$appointment = Invoke-RestMethod -Method Post -Uri "$base/api/v1/appointments/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{
    contact = $contact.public_id
    professional = $professional.id
    service = $service.id
    start_at = (Get-Date).AddDays(2).ToString("yyyy-MM-ddTHH:00:00K")
  } | ConvertTo-Json)
```

`GET /api/v1/appointments/?from=2026-12-01&to=2026-12-31` filtra o período.
`PATCH /api/v1/appointments/{public_id}/` actualiza estado ou remarca; conflitos devolvem
HTTP 409.

### Conhecimento e IA

Criar uma base e carregar um TXT via `curl.exe` (multipart):

```powershell
$kb = Invoke-RestMethod -Method Post -Uri "$base/api/v1/knowledge-bases/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ name = "FAQ de Teste" } | ConvertTo-Json)

curl.exe -X POST "$base/api/v1/knowledge-bases/$($kb.id)/documents/" `
  -H "Authorization: Token $token" `
  -H "X-Organization-ID: $orgId" `
  -F "title=FAQ" -F "source_type=txt" -F "file=@.\faq.txt"
```

Também são aceites `pdf` e `docx`; PDFs digitalizados sem texto pesquisável necessitam
OCR externo, que não está incluído. Para URLs, enviar `source_type=url`, `source_url` e
`content_text` já extraído; o servidor não descarrega URLs.

Criar agente:

```powershell
$agent = Invoke-RestMethod -Method Post -Uri "$base/api/v1/ai-agents/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{
    name = "Assistente";
    knowledge_base_ids = @($kb.id);
    instructions = "Responde apenas com a FAQ.";
    chat_provider = "openai";
    chat_model = "gpt-4o-mini";
    chat_api_key = "<chave de teste da organização>";
    channel_id = "<id do canal WhatsApp>";
  } | ConvertTo-Json)
```

Executar: `POST /api/v1/ai-agents/{public_id}/run/` com `{"query":"..."}`.
No formulário, configura também `chat_provider`, modelo, chave e canal. Para respostas com
base documental, configura embeddings em `/knowledge/embeddings/`, carrega documentos e
espera que fiquem `ready`. Um agente activo associado ao canal responde a mensagens inbound;
conversas atribuídas a uma pessoa são excluídas. O `worker` Celery tem de estar activo.

Providers de chat: OpenAI, Gemini, Anthropic, OpenRouter, OpenAI-compatible e Ollama.
Embeddings são independentes: OpenAI, Gemini, OpenAI-compatible ou Ollama. Em
`config.settings.testing`, os providers externos são simulados. Usar um canal/teste controlado
antes de produção; a integração Meta WhatsApp **não foi validada em produção**.

### Marketing e consentimento

O contacto tem de ter consentimento explícito `opted_in` para o canal antes de receber uma
campanha. Sem registo de opt-in, o destinatário é ignorado. O cancelamento pode ser testado
por `POST /marketing/unsubscribe/{token}/` (token assinado) ou pelas palavras `STOP`,
`PARAR`, `CANCELAR`/`SAIR` recebidas no WhatsApp.

```powershell
Invoke-RestMethod -Method Post -Uri "$base/api/v1/marketing/consents/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ contact = $contact.public_id; channel = "email"; status = "opted_in" } | ConvertTo-Json)

$list = Invoke-RestMethod -Method Post -Uri "$base/api/v1/marketing/lists/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ name = "Clientes autorizados" } | ConvertTo-Json)

Invoke-RestMethod -Method Post -Uri "$base/api/v1/marketing/lists/$($list.id)/members/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ contact = $contact.public_id } | ConvertTo-Json)

$campaign = Invoke-RestMethod -Method Post -Uri "$base/api/v1/campaigns/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ name = "Aviso de teste"; channel = "email"; marketing_list = $list.id; subject = "Teste"; content = "Mensagem de teste" } | ConvertTo-Json)

Invoke-RestMethod -Method Post -Uri "$base/api/v1/campaigns/$($campaign.public_id)/send/" `
  -Headers $headers -ContentType "application/json" -Body "{}"
```

Para email, configurar SMTP/Mailhog e `PUBLIC_BASE_URL`. Para WhatsApp, associar um canal
activo e template oficial aprovado quando aplicável. O provider simulado está activo apenas
nos testes automatizados.

### Analytics e exportação

```powershell
Invoke-RestMethod -Uri "$base/api/v1/analytics/overview/?from=2026-12-01&to=2026-12-31" -Headers $headers
Invoke-RestMethod -Uri "$base/api/v1/analytics/commercial/?from=2026-12-01&to=2026-12-31" -Headers $headers
Invoke-WebRequest -Uri "$base/api/v1/analytics/export/?report=overview&from=2026-12-01&to=2026-12-31" -Headers $headers -OutFile ".\overview.csv"
```

Tipos de exportação: `overview`, `attendance`, `commercial`, `marketing`. A resposta é CSV;
cada tipo exige também a permissão de consulta do relatório correspondente.

### Billing e confirmação manual

O Owner pode consultar planos, iniciar trial, criar factura e registar pagamento pendente.
Só superadmin confirma o pagamento:

```powershell
$plans = Invoke-RestMethod -Uri "$base/api/v1/billing/plans/" -Headers $auth
Invoke-RestMethod -Uri "$base/api/v1/billing/subscription/" -Headers $headers
Invoke-RestMethod -Method Post -Uri "$base/api/v1/billing/subscription/trial/" `
  -Headers $headers -ContentType "application/json" `
  -Body (@{ plan = $plans.results[0].public_id } | ConvertTo-Json)
```

Cria a factura por `POST /api/v1/billing/invoices/` com `subscription` (public UUID);
regista um pagamento pendente por `POST /api/v1/billing/payments/` com `subscription`,
`invoice`, `amount`, `currency` e `reference`. Depois de autenticar um superadmin, confirma
com:

```powershell
Invoke-RestMethod -Method Post -Uri "$base/api/v1/platform/billing/payments/{payment_public_id}/confirm/" `
  -Headers $platformAuth -ContentType "application/json" -Body "{}"
```

### Plataforma e Customer Success

Autentica um utilizador com `is_platform_admin=true` para a plataforma. Os endpoints de
Customer Success também aceitam um utilizador interno com
`is_customer_success_staff=true`; nenhum destes endpoints usa `X-Organization-ID`.
Um superadmin pode conceder acesso interno a um utilizador com
`PATCH /api/v1/platform/users/{public_id}/status/` e corpo
`{"is_customer_success_staff":true}`. O mesmo endpoint aceita `is_active`.

Criar um utilizador (o registo público de contas é web, em `/auth/signup/`; os convites
de membros são web, em `/organizations/team/`):

```powershell
$novo = Invoke-RestMethod -Method Post -Uri "$base/api/v1/platform/users/" `
  -Headers $platformAuth -ContentType "application/json" `
  -Body (@{ email = "novo@empresa.ao"; full_name = "Novo Utilizador"; password = "Senha-forte-123"; organization = "<organization_public_id>"; role = "agent" } | ConvertTo-Json)
```

`organization` e `role` (`owner|admin|supervisor|agent|marketing_manager|analyst`) são
opcionais — sem organização só é criada a conta. Email duplicado devolve 400; sem
superadmin devolve 403; com organização é criada a membership activa e o evento
`user.created` aparece em `/api/v1/platform/audit-logs/`.

- `GET /api/v1/platform/metrics/`
- `GET/PATCH /api/v1/platform/organizations/` e `/organizations/{public_id}/status/`
- `GET/POST /api/v1/platform/plans/`, `PATCH /api/v1/platform/plans/{public_id}/`
- `GET/POST /api/v1/platform/users/`, `GET /channels/`, `/usage/`, `/audit-logs/`
- `/api/v1/platform/cs/services/`, `/contracts/`, `/projects/`, `/tickets/`, `/tasks/`

Toda resposta paginada usa `count`, `next`, `previous`, `results`. Erros usam o envelope
`{"error":{"code":"...","message":"...","details":{}}}`. HTTP 403 indica permissão em falta;
HTTP 404 em recursos tenant-scoped também protege contra enumeração entre organizações.

### Google Calendar, Omnichat e agenda (Sprint)

Com a sessão web autenticada (cookies + CSRF), usar `Invoke-WebRequest`/`Invoke-RestMethod`
com `-WebSession`:

```powershell
# Definições Google (nunca devolve tokens; só estado, erros seguros e calendários)
$google = Invoke-WebRequest -Uri "$base/appointments/google/" -WebSession $web -Headers $headers
($google.Content -match 'sim-access-token')  # tem de ser False

# Iniciar OAuth (redirect para o Google; em simulado o callback devolve tokens fictícios)
Invoke-WebRequest -Uri "$base/appointments/google/connect/" -WebSession $web -Headers $headers

# Testar ligação / desligar
Invoke-WebRequest -Method Post -Uri "$base/appointments/google/test/" -WebSession $web -Headers $headers
Invoke-WebRequest -Method Post -Uri "$base/appointments/google/disconnect/" -WebSession $web -Headers $headers

# Fragmento lazy do Omnichat (off-canvas)
$ctx = Invoke-WebRequest -Uri "$base/inbox/<conversation_public_id>/context/?tab=agente" -WebSession $web -Headers $headers
$ctx.Content   # inclui estado do agente, execuções e botão "Reautorizar IA"

# Reautorizar IA após handoff
Invoke-WebRequest -Method Post -Uri "$base/inbox/<conversation_public_id>/ai/resume/" -WebSession $web -Headers $headers

# Retry único de sincronização falhada (mostra último erro seguro na detalhe da marcação)
Invoke-WebRequest -Method Post -Uri "$base/appointments/<appointment_public_id>/sync/retry/" -WebSession $web -Headers $headers
```

Notas: o OAuth usa `state` anti-CSRF guardado na sessão; as credenciais ficam cifradas
por organização e qualquer erro apresentado é seguro (sem tokens). O retry de sync só
é aceite para marcações com `sync_status=failed` e nunca duplica o evento Google.
