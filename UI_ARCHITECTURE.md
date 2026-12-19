# CustomerHub — UI Architecture

**Versão:** 1.0  
**Arquitectura:** Django Templates + HTMX + Alpine.js + Tailwind CSS  
**Objectivo:** Definir a organização técnica da interface e os padrões de comunicação entre frontend e backend.

## 1. Arquitectura geral

O CustomerHub utilizará uma arquitectura server-rendered.

O Django será responsável por:
- Autenticação.
- Autorização.
- Renderização inicial.
- Processamento de formulários.
- Validação.
- Acesso aos serviços.
- Respostas HTML.
- Endpoints de API e integrações.

O HTMX será responsável por:
- Actualizações parciais.
- Submissão assíncrona de formulários.
- Pesquisa dinâmica.
- Paginação.
- Filtros.
- Actualização de componentes.

O Alpine.js será responsável por:
- Interacções locais.
- Dropdowns.
- Modais.
- Tabs.
- Menus.
- Estados temporários da interface.

O Tailwind CSS será responsável pela apresentação visual.

## 2. Fluxo de comunicação

```text
Browser
   |
   v
Django Templates
   |
   +---- HTMX Requests
   |          |
   |          v
   |      Django Views
   |          |
   |          v
   |      Services
   |          |
   |          v
   |      Database
   |
   +---- Alpine.js
   |          |
   |          v
   |     Local UI State
   |
   +---- Tailwind CSS
              |
              v
         Visual Interface
```

O servidor mantém a autoridade sobre os dados, regras de negócio e permissões.

## 3. Estrutura de pastas

```text
customerhub/
│
├── config/
│   ├── settings/
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
│
├── apps/
│   ├── core/
│   ├── accounts/
│   ├── tenants/
│   ├── crm/
│   ├── whatsapp/
│   ├── inbox/
│   ├── appointments/
│   ├── automation/
│   ├── knowledge/
│   ├── marketing/
│   ├── analytics/
│   ├── billing/
│   └── notifications/
│
├── templates/
│   ├── base/
│   │   ├── base.html
│   │   ├── dashboard_base.html
│   │   └── auth_base.html
│   │
│   ├── components/
│   │   ├── layout/
│   │   ├── navigation/
│   │   ├── buttons/
│   │   ├── forms/
│   │   ├── data_display/
│   │   ├── feedback/
│   │   ├── overlays/
│   │   └── analytics/
│   │
│   ├── dashboard/
│   ├── crm/
│   ├── whatsapp/
│   ├── inbox/
│   ├── appointments/
│   ├── automation/
│   ├── knowledge/
│   ├── marketing/
│   ├── analytics/
│   ├── billing/
│   └── accounts/
│
├── static/
│   ├── src/
│   │   └── input.css
│   ├── css/
│   ├── js/
│   │   ├── app.js
│   │   └── modules/
│   ├── images/
│   └── fonts/
│
├── DESIGN_SYSTEM.md
├── UI_COMPONENTS.md
├── UI_ARCHITECTURE.md
├── PRD.md
├── ARCHITECTURE.md
└── manage.py
```

A estrutura poderá ser ajustada à medida que os módulos forem implementados, sem misturar templates com lógica de negócio.

## 4. Layouts principais

### base.html

Responsável por:
- HTML base.
- Meta tags.
- Fontes.
- CSS.
- JavaScript.
- Blocos de conteúdo.
- Mensagens globais.

### dashboard_base.html

Responsável por:
- Sidebar.
- Topbar.
- Área de conteúdo.
- Notificações.
- Estrutura do workspace.

### auth_base.html

Responsável por:
- Login.
- Registo.
- Recuperação de senha.
- Verificação de conta.

## 5. Padrão de páginas

Cada módulo deverá seguir uma estrutura consistente:

```text
crm/
├── contacts/
│   ├── list.html
│   ├── detail.html
│   ├── create.html
│   └── edit.html
│
└── partials/
    ├── contact_table.html
    ├── contact_row.html
    ├── contact_filters.html
    └── contact_form.html
```

A página principal estende o layout global.

Os partials são utilizados para apresentar componentes ou actualizar partes da página.

## 6. Padrão HTMX

HTMX deve ser utilizado quando uma operação exigir actualização parcial da interface.

Exemplo de pesquisa:

```html
<input
    type="search"
    name="q"
    placeholder="Pesquisar contactos..."
    hx-get="{% url 'crm:contact_list' %}"
    hx-trigger="keyup changed delay:400ms"
    hx-target="#contacts-table"
    hx-push-url="true"
>
```

A view deverá identificar se o pedido é HTMX e devolver:

- Template completo para pedidos normais.
- Partial HTML para pedidos HTMX.

Exemplo conceptual:

```python
def contact_list(request):
    contacts = Contact.objects.all()

    if request.GET.get("q"):
        contacts = contacts.filter(
            name__icontains=request.GET["q"]
        )

    template = (
        "crm/partials/contact_table.html"
        if request.headers.get("HX-Request")
        else "crm/contacts/list.html"
    )

    return render(
        request,
        template,
        {"contacts": contacts}
    )
```

Este exemplo é ilustrativo. A implementação real deverá incluir tenant scope, permissões, filtros validados e paginação.

## 7. Padrão Alpine.js

Alpine.js deverá gerir interacções locais.

Exemplo:

```html
<div x-data="{ open: false }">
    <button
        type="button"
        @click="open = !open"
        :aria-expanded="open.toString()"
    >
        Abrir menu
    </button>

    <div x-show="open" @click.outside="open = false">
        Conteúdo do menu
    </div>
</div>
```

Utilizar Alpine.js para:
- Abrir e fechar menus.
- Gerir modais.
- Controlar tabs.
- Gerir estados locais.
- Mostrar e esconder elementos.

Não utilizar Alpine.js para substituir regras de negócio ou permissões do backend.

## 8. Formulários e submissões

Todos os formulários devem:

1. Utilizar validação Django.
2. Apresentar erros junto aos campos.
3. Suportar CSRF.
4. Respeitar permissões.
5. Apresentar feedback de sucesso ou erro.
6. Impedir submissões duplicadas quando necessário.

Exemplo:

```html
<form
    method="post"
    hx-post="{% url 'crm:contact_create' %}"
    hx-target="#contact-form-container"
    hx-swap="innerHTML"
>
    {% csrf_token %}

    <!-- Campos do formulário -->

    <button type="submit">
        Guardar contacto
    </button>
</form>
```

Após uma operação bem-sucedida, utilizar uma resposta HTMX apropriada, por exemplo, para actualizar a tabela e apresentar uma mensagem de confirmação.

## 9. Segurança e multi-tenancy

Esta secção é obrigatória.

O frontend nunca deverá ser considerado uma camada de segurança.

Regras:

- Todas as views devem validar autenticação.
- Todas as operações devem validar autorização.
- Todos os registos devem respeitar o tenant activo.
- Não confiar em tenant_id enviado pelo browser.
- Não permitir acesso directo a registos de outras empresas.
- Validar uploads no backend.
- Aplicar CSRF nos formulários.
- Escapar conteúdo apresentado nos templates.
- Proteger endpoints HTMX da mesma forma que endpoints normais.
- Validar acesso a tarefas e operações assíncronas.

A filtragem multi-tenant deve ser aplicada na camada de serviços e queries, não apenas na interface.

## 10. Real-time e notificações

Para funcionalidades em tempo real:

- Django Channels poderá ser utilizado para WebSockets.
- Redis poderá funcionar como channel layer.
- HTMX poderá actualizar partes da interface.
- Alpine.js poderá gerir estados locais.

A Inbox WhatsApp poderá utilizar este padrão para mensagens recebidas e alterações de estado.

Não introduzir WebSockets em todos os módulos sem necessidade.

## 11. Organização de JavaScript

```text
static/js/
├── app.js
├── modules/
│   ├── inbox.js
│   ├── charts.js
│   ├── automation.js
│   └── notifications.js
└── utils/
    ├── formatting.js
    └── validation.js
```

Regras:
- Evitar JavaScript global desnecessário.
- Separar funcionalidades por módulo.
- Não duplicar comportamentos já disponíveis em HTMX ou Alpine.js.
- Não guardar informação sensível no browser.

## 12. Organização de CSS

O Tailwind CSS deverá ser a ferramenta principal.

O CSS adicional deverá conter:
- Design tokens.
- Ajustes específicos.
- Estilos de bibliotecas externas.
- Componentes excepcionais.

Evitar criar um segundo sistema de estilos paralelo ao Tailwind.

## 13. Gráficos

Biblioteca proposta: Chart.js.

Os dados devem ser preparados no backend.

O frontend deve receber apenas os dados necessários à visualização.

Gráficos devem possuir:
- Título.
- Período.
- Legenda quando necessária.
- Estado vazio.
- Tratamento de erros.
- Alternativa textual ou resumo dos dados.

## 14. Regras de desempenho

- Paginação no servidor.
- Pesquisa com debounce.
- Evitar carregar grandes conjuntos de registos.
- Utilizar partials leves.
- Evitar consultas repetidas.
- Aplicar select_related e prefetch_related quando apropriado.
- Carregar gráficos apenas quando necessário.
- Optimizar imagens e assets.
- Evitar dependências JavaScript desnecessárias.

## 15. Testes da interface

Cada módulo deve contemplar:

- Renderização normal.
- Pedidos HTMX.
- Submissão de formulários.
- Validação de erros.
- Estados vazios.
- Estados de carregamento.
- Permissões.
- Isolamento entre tenants.
- Responsividade.
- Navegação por teclado.

## 16. Ordem de implementação

1. Configuração dos assets e Tailwind.
2. Layout base.
3. Sidebar.
4. Topbar.
5. Biblioteca de botões.
6. Biblioteca de formulários.
7. Cards e indicadores.
8. Tabelas e filtros.
9. Modais e notificações.
10. Componentes de analytics.
11. Dashboard.
12. Implementação progressiva dos módulos.

## 17. Definition of Done

Uma página estará concluída quando:

- Respeitar o Design System.
- Utilizar componentes reutilizáveis.
- Funcionar com Django Templates.
- Utilizar HTMX e Alpine.js adequadamente.
- Respeitar as permissões.
- Respeitar o isolamento multi-tenant.
- Ser responsiva.
- Apresentar estados de erro e vazio.
- Ter testes adequados.
- Não introduzir duplicação desnecessária.

---

**Este documento define a arquitectura oficial da interface do CustomerHub.**