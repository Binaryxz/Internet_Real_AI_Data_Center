# Design system — Binary Tech Operations

O design system da **plataforma de operação** do Binary AI OS, extraído do Figma "AI OS — Binary Tech Operations".

- Tokens (fonte de verdade): `binary_ai_os/ui/ds/tokens.json`, espelhado em `ds/tokens.css`
- Componentes: `binary_ai_os/ui/ds/components.css` (prefixo `bx-`)
- Página viva: `/ui/ds.html` com o servidor rodando

Os blueprints herdam esses tokens. O `design_tokens.json` de cada app aponta para eles, e o papel **Designer de produto** é avaliado por aderência a eles.

## Princípios

1. **Títulos leves e grandes.** Peso 300, tracking negativo. O peso 400 fica só para o rótulo de um item.
2. **Duas superfícies.** O verde profundo marca operação e ênfase (topbar, card de estado, motor, gaveta de ação). Sálvia e creme servem para leitura (listas, painéis, métricas).
3. **Uma ação primária por bloco:** a pílula menta com ↗. As outras ações usam pílula vazada; ações destrutivas usam a variante `--danger`.
4. **Divisórias de 1px em vez de caixas.** Cards quase sem raio (2px).
5. **Números como protagonistas.** Métrica grande em peso leve, comparações em barras horizontais sobre trilho claro.
6. **Nada de violeta/índigo** nem gradientes chamativos. A única exceção são as camadas de vidro do motor.

## Componentes

| Componente | Classe | Uso no console |
|---|---|---|
| Topbar | `.bx-topbar`, `.bx-nav`, `.bx-logo` | navegação entre áreas; `aria-current="page"` sublinha em menta |
| Cabeçalho de página | `.bx-pagehead` | título à esquerda, contexto/ações à direita |
| Botões | `.bx-btn`, `--ghost`, `--danger`, `--sm`, `.bx-link` | aprovar, rejeitar, executar etapa, interromper |
| Painel de métrica | `.bx-panel`, `.bx-metric__*`, `.bx-bar` (`--soft`, `--over`) | orçamento, contagem por etapa |
| Linhas | `.bx-rows`, `.bx-row` | papéis, componentes de app |
| Lista compacta | `.bx-list`, `.bx-item`, `.bx-mini-steps` | pipelines, aprovações, audit |
| Card de estado | `.bx-card-deep`, `.bx-stepper`, `.bx-step--done/--now/--bad` | pipeline selecionado e próximas ações |
| Números | `.bx-numbers` | as 5 etapas do pipeline |
| Tags | `.bx-tag` `--deep/--ok/--wait/--bad`, `.bx-chip`, `.bx-badge`, `.bx-boxes` | estado, hardware, modalidade, licenças |
| Campos | `.bx-field`, `.bx-input`, `.bx-textarea`, `.bx-select`, `.bx-file` | nova ideia, chave de API |
| Timeline | `.bx-timeline` | histórico de transições |
| Motor | `.bx-engine`, `.bx-stack--active/--idle`, `.bx-plate` | estado das 3 camadas da Forja |
| Feedback | `.bx-toast`, `.bx-drawer`, `.bx-scrim`, `.bx-strip` | confirmação, formulário lateral, avisos |

## Acessibilidade

- Foco visível em todos os elementos interativos: verde em superfícies claras, menta nas escuras.
- Contraste WCAG medido (texto pequeno exige ≥ 4,5):

| Par | Contraste |
|---|---|
| `ink` / `sage-50` | 14,4 |
| `ink-soft` / `sage-50` | 6,6 |
| `ink-soft` / `sage-200` | 5,8 |
| `on-deep` / `deep-900` | 14,7 |
| `on-deep-soft` / `deep-900` | 8,2 |
| `mint-ink` / `mint` | 11,8 |
| `green` / `sage-50` | 6,1 |
| `bad` / `sage-50` | 5,3 |
| `wait` / `sage-50` | 5,0 (escurecido de #b58a1b, que dava 3,0); sobre `sage-200` cai para 4,4: usar só em tags (fundo próprio) |
| `ink-faint` / `sage-50` | 4,7 (escurecido de #7d8f83, que dava 3,2); não usar sobre `sage-200` (4,1) |
- `prefers-reduced-motion` desliga as transições.
