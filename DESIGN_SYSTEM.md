# umclique — Design System

**Versão:** 1.0  
**Estado:** Especificação inicial  
**Produto:** umclique  
**Objectivo:** Definir a identidade visual e as regras de consistência da interface.

---

## 1. Filosofia visual

O umclique deverá transmitir:

- Profissionalismo e confiança.
- Simplicidade e clareza.
- Produtividade e organização.
- Inteligência e inovação.
- Consistência entre todos os módulos.

A interface deve seguir uma abordagem SaaS moderna, minimalista e funcional.

### Referências visuais

- Nexus: estrutura, navegação, tabelas e organização.
- Coinest: apresentação de indicadores, gráficos e distribuição de informação.

Não reproduzir directamente os templates. Criar uma identidade visual própria.

## 2. Paleta de cores

### Cores principais

| Token | Hexadecimal | Aplicação |
|---|---|---|
| Primary | #174D43 | Sidebar, elementos principais |
| Primary Hover | #123D36 | Hover e estados activos |
| Accent | #17B890 | Botões e acções principais |
| Accent Light | #E8F7F1 | Fundos de destaque |
| Background | #F7F9FA | Fundo geral |
| Surface | #FFFFFF | Cards e formulários |
| Text Primary | #25343B | Texto principal |
| Text Secondary | #718096 | Texto secundário |
| Border | #E5EBE9 | Bordas e divisores |

### Cores semânticas

| Estado | Cor | Fundo |
|---|---|---|
| Success | #16A36A | #E8F7EF |
| Warning | #D99A20 | #FFF6DF |
| Danger | #DC5555 | #FDECEC |
| Info | #3485D1 | #EAF3FC |
| Neutral | #64748B | #F1F5F9 |

### Regras

- Verde escuro para identidade e elementos estruturais.
- Verde menta para acções principais.
- Branco para superfícies.
- Cinzento claro para áreas secundárias.
- Cores semânticas exclusivamente para comunicar estados.
- Evitar gradientes decorativos excessivos.

## 3. Tipografia

**Família principal:** Inter.

Alternativa: Geist.

| Elemento | Tamanho | Peso |
|---|---:|---:|
| Page Title | 24px | 600 |
| Section Title | 18px | 600 |
| Card Title | 15px | 600 |
| Body | 14px | 400 |
| Small | 12px | 400 |
| Label | 13px | 500 |
| Button | 14px | 500 |
| KPI | 26px | 600 |

Regras:

- Utilizar hierarquia tipográfica consistente.
- Evitar excesso de pesos tipográficos.
- Priorizar legibilidade.
- Utilizar números tabulares para indicadores e valores financeiros.

## 4. Espaçamentos

Adoptar uma escala baseada em múltiplos de 4px.

| Token | Valor |
|---|---:|
| space-1 | 4px |
| space-2 | 8px |
| space-3 | 12px |
| space-4 | 16px |
| space-5 | 20px |
| space-6 | 24px |
| space-8 | 32px |
| space-10 | 40px |
| space-12 | 48px |

Regras:

- Padding dos cards: 20–24px.
- Espaçamento entre secções: 24–32px.
- Espaçamento entre campos: 16px.
- Padding dos botões: 10–14px verticalmente.

## 5. Bordas e raios

| Elemento | Border Radius |
|---|---:|
| Small controls | 6px |
| Inputs | 8px |
| Buttons | 8px |
| Cards | 12px |
| Modals | 14px |
| Large panels | 16px |
| Pills | 999px |

Utilizar bordas discretas de 1px.

## 6. Sombras

| Token | Aplicação |
|---|---|
| shadow-sm | Inputs e pequenos elementos |
| shadow-card | Cards |
| shadow-dropdown | Menus |
| shadow-modal | Modais |

Valores CSS recomendados:

```css
--shadow-sm: 0 1px 2px rgba(16, 24, 40, .05);
--shadow-card: 0 2px 8px rgba(16, 24, 40, .04);
--shadow-dropdown: 0 8px 24px rgba(16, 24, 40, .10);
--shadow-modal: 0 16px 48px rgba(16, 24, 40, .16);
```

As sombras devem ser discretas. Priorizar separação através de superfícies e bordas.

## 7. Ícones

Biblioteca: Lucide Icons.

Regras:

- Utilizar ícones Lucide de forma consistente.
- Tamanho padrão: 18px.
- Sidebar: 18px.
- Botões: 16px.
- Acções pequenas: 14px.
- Não misturar bibliotecas de ícones.
- Evitar emojis como ícones funcionais.

## 8. Botões

Variantes:

- Primary
- Secondary
- Outline
- Ghost
- Danger
- Icon Button

Estados obrigatórios:

- Default
- Hover
- Focus
- Active
- Disabled
- Loading

O botão principal deve utilizar Accent (#17B890), com texto contrastante.

## 9. Formulários

Todos os campos devem ter:

- Label.
- Campo de entrada.
- Placeholder quando necessário.
- Mensagem de ajuda opcional.
- Mensagem de erro.
- Estado disabled.
- Estado focus.

Tipos:

- Text
- Email
- Password
- Number
- Phone
- Date
- DateTime
- Select
- Multi-select
- Checkbox
- Radio
- Textarea
- File upload

Não utilizar placeholders como substitutos das labels.

## 10. Cards e indicadores

Cards de indicadores devem apresentar:

- Título.
- Valor principal.
- Variação percentual, quando existir.
- Período de referência.
- Ícone opcional.

Não apresentar variações ou métricas fictícias em ambiente de produção.

## 11. Tabelas

Características:

- Cabeçalho com fundo discreto.
- Linhas com separadores.
- Hover subtil.
- Ordenação quando aplicável.
- Pesquisa e filtros.
- Paginação.
- Selecção de registos quando necessária.
- Acções por linha.

As tabelas devem ser responsivas, permitindo scroll horizontal em ecrãs pequenos quando necessário.

## 12. Estados da interface

Todos os módulos devem prever:

- Loading.
- Empty State.
- Error State.
- Success State.
- Permission Denied.
- Not Found.
- Disabled State.

Não deixar áreas vazias sem orientação ao utilizador.

## 13. Responsividade

Breakpoints de referência:

| Dispositivo | Largura |
|---|---:|
| Mobile | até 639px |
| Tablet | 640–1023px |
| Desktop | 1024–1279px |
| Large Desktop | 1280px ou superior |

Regras:

- Sidebar colapsável.
- Tabelas adaptáveis.
- Cards em grelha responsiva.
- Modais adequados ao ecrã.
- Menus acessíveis por toque.
- Inbox optimizada para mobile.

## 14. Acessibilidade

- Contraste adequado.
- Navegação por teclado.
- Focus visível.
- Labels associados aos campos.
- Botões com nomes acessíveis.
- Não depender exclusivamente das cores para comunicar estados.
- Respeitar preferências de redução de movimento.

## 15. Regras gerais

1. Todas as páginas devem respeitar este Design System.
2. Não criar cores isoladas sem actualizar os tokens.
3. Não criar componentes duplicados.
4. Não utilizar estilos inline sem justificação.
5. Não introduzir bibliotecas visuais adicionais sem autorização.
6. Priorizar consistência sobre criatividade isolada.
7. O design deve ser funcional e não apenas decorativo.

---

**Este documento é a referência oficial da identidade visual do umclique.**