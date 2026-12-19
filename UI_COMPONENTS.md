# umclique — UI Components Specification

**Versão:** 1.0  
**Objectivo:** Especificar a biblioteca de componentes reutilizáveis da interface.

## 1. Princípios

Os componentes devem ser:

- Reutilizáveis.
- Independentes dos módulos.
- Configuráveis através de parâmetros.
- Compatíveis com Django Templates.
- Compatíveis com HTMX e Alpine.js.
- Acessíveis e responsivos.
- Consistentes com DESIGN_SYSTEM.md.

A lógica de negócio não deve estar dentro dos componentes visuais.

## 2. Estrutura da biblioteca

```text
templates/components/
├── layout/
│   ├── sidebar.html
│   ├── topbar.html
│   ├── page_container.html
│   └── breadcrumbs.html
│
├── navigation/
│   ├── nav_item.html
│   ├── dropdown_menu.html
│   └── pagination.html
│
├── buttons/
│   ├── button.html
│   ├── icon_button.html
│   └── button_group.html
│
├── forms/
│   ├── input.html
│   ├── textarea.html
│   ├── select.html
│   ├── checkbox.html
│   ├── radio.html
│   └── file_upload.html
│
├── data_display/
│   ├── stat_card.html
│   ├── data_table.html
│   ├── status_badge.html
│   ├── avatar.html
│   ├── tooltip.html
│   └── empty_state.html
│
├── feedback/
│   ├── alert.html
│   ├── toast.html
│   ├── spinner.html
│   ├── skeleton.html
│   └── confirm_dialog.html
│
├── overlays/
│   ├── modal.html
│   ├── drawer.html
│   └── popover.html
│
└── analytics/
    ├── chart_card.html
    ├── progress_bar.html
    └── activity_timeline.html
```

## 3. Componentes de layout

### Sidebar

Responsabilidade:
- Mostrar navegação principal.
- Apresentar identidade umclique.
- Exibir módulos autorizados.
- Indicar página activa.
- Permitir colapsar.
- Apresentar opções de suporte e configuração.

Parâmetros:
- active_item
- navigation_items
- collapsed
- user_permissions

### Topbar

Responsabilidade:
- Pesquisa global.
- Notificações.
- Perfil do utilizador.
- Menu de conta.
- Alternância de workspace, se aplicável.

Parâmetros:
- user
- notifications_count
- workspace
- search_enabled

### Page Header

Responsabilidade:
- Título.
- Descrição.
- Breadcrumbs.
- Acções principais.
- Acções secundárias.

Parâmetros:
- title
- subtitle
- breadcrumbs
- primary_action
- secondary_actions

## 4. Componentes de navegação

### Nav Item

- Ícone.
- Label.
- URL.
- Estado activo.
- Contador opcional.
- Permissão necessária.

### Dropdown Menu

- Lista de opções.
- Ícones opcionais.
- Separadores.
- Estado disabled.
- Acções e links.

### Pagination

- Página actual.
- Total de páginas.
- Total de registos.
- Quantidade por página.
- Navegação anterior e seguinte.

Deve permitir integração com HTMX.

## 5. Componentes de botões

### Button

Variantes:
- primary
- secondary
- outline
- ghost
- danger

Parâmetros:
- label
- type
- size
- disabled
- loading
- icon
- icon_position

### Icon Button

Botão apenas com ícone.

Obrigatório:
- aria-label.
- Tooltip quando necessário.
- Focus visível.

### Button Group

Agrupa acções relacionadas, mantendo alinhamento e espaçamento.

## 6. Componentes de formulário

### Input

Parâmetros:
- name
- label
- type
- value
- placeholder
- required
- disabled
- help_text
- error

### Textarea

Parâmetros:
- name
- label
- value
- rows
- maxlength
- placeholder
- error

### Select

Parâmetros:
- name
- label
- options
- selected
- searchable
- multiple
- disabled
- error

### Checkbox e Radio

Devem suportar:
- Label.
- Descrição.
- Estado seleccionado.
- Estado disabled.
- Validação.

### File Upload

Deve suportar:
- Tipo de ficheiro permitido.
- Tamanho máximo.
- Nome do ficheiro.
- Estado de upload.
- Erros de validação.

A validação final deve ocorrer no servidor.

## 7. Componentes de apresentação

### Stat Card

Estrutura:

- Ícone.
- Título.
- Valor.
- Variação.
- Período.
- Informação complementar.

Utilização:
- Dashboard.
- CRM.
- WhatsApp.
- Marketing.
- Analytics.

### Data Table

Funcionalidades:

- Cabeçalho configurável.
- Colunas configuráveis.
- Ordenação.
- Pesquisa.
- Filtros.
- Paginação.
- Selecção múltipla.
- Acções por registo.
- Empty state.
- Loading state.

Regras:
- Não colocar regras de negócio no componente.
- Receber dados processados pela view.
- Respeitar permissões do servidor.
- Escapar conteúdo dinâmico.
- Utilizar partials para actualizações HTMX.

### Status Badge

Estados genéricos:
- active
- inactive
- pending
- completed
- failed
- cancelled
- draft

A tradução e cor devem ser configuráveis conforme o contexto.

### Avatar

Suportar:
- Fotografia.
- Iniciais.
- Nome.
- Tamanho.
- Estado online opcional.

### Empty State

Apresentar:
- Ícone.
- Título.
- Descrição.
- Acção opcional.

### Activity Timeline

Apresentar:
- Autor.
- Evento.
- Data.
- Descrição.
- Referência ao registo relacionado.

## 8. Componentes de feedback

### Alert

Tipos:
- Success
- Warning
- Error
- Info

### Toast

Mensagens temporárias de:
- Sucesso.
- Erro.
- Aviso.
- Informação.

### Spinner e Skeleton

Indicar carregamento sem bloquear desnecessariamente toda a página.

### Confirm Dialog

Utilizado para operações sensíveis:
- Eliminar.
- Desactivar.
- Cancelar.
- Remover associação.

Deve apresentar claramente a consequência da acção.

## 9. Overlays

### Modal

Utilização:
- Criar registos.
- Editar registos.
- Confirmar acções.
- Apresentar formulários curtos.

### Drawer

Utilização:
- Detalhes de contactos.
- Perfil de clientes.
- Configurações rápidas.
- Informação contextual.

### Popover

Utilização:
- Menus contextuais.
- Filtros rápidos.
- Ajuda adicional.

## 10. Componentes de analytics

### Chart Card

Deve incluir:
- Título.
- Descrição.
- Filtro temporal.
- Gráfico.
- Legenda.
- Informação complementar.

Biblioteca de gráficos: Chart.js.

### Progress Bar

Apresenta progresso de:
- Metas.
- Campanhas.
- Planos.
- Execuções.

### Activity Timeline

Apresenta cronologicamente eventos e actividades.

## 11. Componentes específicos de domínio

Além dos componentes genéricos, cada módulo pode possuir componentes próprios.

### CRM
- Contact Card.
- Lead Card.
- Pipeline Column.
- Deal Card.
- Contact Profile.

### WhatsApp
- Conversation List Item.
- Message Bubble.
- Conversation Header.
- Message Composer.
- Attachment Preview.
- Assignment Selector.
- Conversation Status.

### Automação
- Workflow Node.
- Workflow Connector.
- Trigger Selector.
- Condition Builder.
- Action Configuration.
- Execution Log.

### Conhecimento e IA
- Knowledge Source Card.
- Document Upload.
- Agent Configuration Card.
- Knowledge Test Panel.

### Marketing
- Campaign Card.
- Audience Segment.
- Campaign Status.
- Campaign Performance.

Estes componentes específicos devem reutilizar os componentes genéricos sempre que possível.

## 12. Regras de implementação

1. Utilizar Django Template Includes ou Template Tags.
2. Utilizar HTMX para actualizações parciais.
3. Utilizar Alpine.js para interacções locais.
4. Utilizar Tailwind CSS para estilos.
5. Evitar JavaScript duplicado.
6. Não colocar chamadas de API ou lógica de negócio em componentes visuais.
7. Manter os componentes pequenos e especializados.
8. Criar documentação de utilização para cada componente.
9. Testar estados normais, vazios, erros e permissões.
10. Não introduzir componentes sem necessidade funcional.

---

**Este documento define a biblioteca de interface reutilizável do umclique.**