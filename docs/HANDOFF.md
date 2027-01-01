# Passagem de bastão: Binary AI OS

Leia isto primeiro. É o estado do projeto, como ele roda, onde fica cada credencial e o histórico
das decisões, para qualquer pessoa ou IA continuar de onde parou.

> **Credenciais:** ficam só **criptografadas** em `secrets/credenciais.enc` (veja `secrets/README.md`).
> A senha do cofre fica com o dono, nunca no git. Nada de segredo em claro no repositório: o que é
> commitado fica no histórico para sempre. A [seção 5](#5-credenciais-onde-está-cada-uma) diz qual é
> cada credencial, onde ela vive e como trocar.

Atualizado em 2026-12-07.

---

## 1. O que é

**Binary AI OS** é uma plataforma em português para criar e operar IAs próprias. Tem três produtos:

| Produto | O que faz | Onde fica |
|---|---|---|
| **Polímata** | "IA que cria IAs". Você descreve a ideia, um time de agentes (polimata, llm_engineer, mlops, qa_safety) especifica, constrói, testa, prova e publica. Toda passagem de etapa exige evidências assinadas; ir ao ar exige aprovação humana. | `binary_ai_os/` (API em `/os/*`, telas em `/ui/*`) |
| **Forja** | Destila e treina (LoRA em CPU) um modelo próprio para cada IA, a partir de exemplos e dos dados que o dono envia. Gera GGUF e registra no motor. | `binary_ai_os/forja_cpu.py` |
| **Abliterated API** | API compatível com OpenAI/Anthropic de modelos obliterados, com site, contas (só número, sem e-mail), pagamentos (cartão, Bitcoin, Monero), comparativo com dados da Artificial Analysis e comunidade com receita para quem publica IA. | `services/abliterated_api/` (site em `/abliterated`, API em `/v1/*`) |

Tudo roda num servidor só: **https://binaryplat.app.runonflux.io**

## 2. Mapa do repositório

```
binary_ai_os/            núcleo do OS
  api.py                 FastAPI: ideias, pipelines, aprovações, chaves do console, mensagens do chat
  polimata.py            orquestrador (estados, portões de evidência, aprovações, kill switch)
  factory.py             time de agentes: spec → plano → build → testes → evals → canário → no ar
  assistant.py           responde perguntas no chat sem parar o fluxo (intenção pergunta × ajuste)
  ai_hub.py              a IA criada: chaves aik_, conversa (modelo da Forja → app → cérebro), status, religar app
  ai_routes.py           rotas /os/ai/* (console) e /ai/<id>/*, /hooks/<id>/* (públicas)
  ai_data.py             dados em massa com peso (jsonl/json/csv/txt/md, até 500 MB)
  ai_channels.py         Telegram, WhatsApp Cloud, Slack, e-mail (IMAP/SMTP), webhook; ferramentas HTTP
  forja_cpu.py           Forja em CPU
  brain.py, models.py    cérebro dos agentes e catálogo de modelos
  ui/                    console (index.html, app.js, polimata*.js, ia.js, ai_docs.html, css)
services/abliterated_api/  Abliterated API (app/, web/, tests/)
blueprints/              templates dos apps que o Polímata constrói (llm_gateway, ai_observability, …)
deploy/orbit/            como o servidor roda (combined.py, start.sh, install.sh, motor.py, models.json)
deploy/flux-*.json       specs antigas do Flux com imagens (legado; o servidor atual é Orbit)
docs/os/adr/             decisões de arquitetura (0001…0007)
docs/os/checkpoints/     checkpoints das fases
tests/                   testes do OS
```

## 3. Rodar local e testar

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]" -r services/abliterated_api/requirements.txt
```

```bash
.venv/bin/python -m pytest -q                                     # OS (~5 min)
```

```bash
cd services/abliterated_api && ../../.venv/bin/python -m pytest -q   # Abliterated
```

Subir o OS local (chaves só de teste, nunca as de produção):

```bash
BAIOS_DATA_DIR=/tmp/baios BAIOS_PORT=8899 \
BAIOS_API_KEYS="op1:operator:oper-key-0123456789,op2:operator:oper2-key-012345678" \
.venv/bin/python -c "from binary_ai_os.api import main; main()"
```

Abra http://127.0.0.1:8899, entre com `oper-key-0123456789`. Aprovações exigem uma segunda pessoa
(`oper2-key-012345678`): quem pede não aprova.

`tests/test_live.py::test_live_session_from_idea_to_approval` às vezes falha sozinho (é instável); rode de novo antes de investigar.

## 4. Deploy (como o servidor está no ar)

- **Plataforma:** Flux, produto **Orbit**, app **`binaryplat`** (1 instância, 12 CPU, 48 GB RAM, 100 GB disco).
- **Como atualiza:** o Orbit puxa o branch **`deploy`** deste repositório a cada 300 s. Quando muda, ele
  roda `bash deploy/orbit/install.sh` e depois `bash deploy/orbit/start.sh`. Leva uns 3 a 5 minutos.
- **Publicar** = levar o commit para o branch `deploy`:
  ```bash
  git push origin claude/sleepy-hopper-31yodm:deploy
  ```
- **Branch de trabalho:** `claude/sleepy-hopper-31yodm` (é o default do repositório hoje).
- **Uma porta só** (`deploy/orbit/combined.py`): `/`, `/os/*`, `/ui/*`, `/ai/*`, `/hooks/*` vão para o OS;
  o resto (`/v1`, `/abliterated`, `/static`, `/account`, `/admin`, `/public`…) vai para o Abliterated.
- **Modelos:** `deploy/orbit/motor.py` em `127.0.0.1:11434` serve os modelos próprios (colibri/llama.cpp);
  o Ollama fica atrás em `127.0.0.1:11435` como reserva. Nada disso tem porta pública.
- **Conferir que está no ar com a versão certa:** compare o hash de um arquivo de tela publicado com o do commit:
  ```bash
  curl -s https://binaryplat.app.runonflux.io/ui/polimata.js | sha256sum
  ```
  ```bash
  git show origin/deploy:binary_ai_os/ui/polimata.js | sha256sum
  ```

### Variáveis do app no Orbit (sem segredos em claro)

| Variável | Valor / significado |
|---|---|
| `GIT_REPO_URL`, `GIT_BRANCH` | este repo, `deploy` |
| `POLLING_INTERVAL` | `300` |
| `RUN_COMMAND`, `INSTALL_COMMAND` | `bash deploy/orbit/start.sh`, `bash deploy/orbit/install.sh` |
| `BAIOS_API_KEYS` | chave admin do console **só como hash**: `operador:admin:sha256:<hex>` |
| `ABLIT_ADMIN_KEY_SHA256` | hash da chave admin do Abliterated |
| `ABLIT_COOKIE_SECURE=1`, `ABLIT_SIGNUP_OPEN=0` | cookies seguros; cadastro fechado |
| `ABLIT_DATA_DIR`, `BX_DATA` | `/appdata` (volume persistente) |
| `BX_MODELS`, `BX_PULL`, `OLLAMA_MAX_LOADED_MODELS` | modelos a baixar no motor |
| `BAIOS_SANDBOX_ALLOW_NO_NETNS=1` | o nó não permite namespace de rede; o sandbox roda sem ele, com liberação explícita |

> **Atenção:** `update_app` do Flux **substitui a lista inteira** de variáveis. Leia a lista atual
> (`get_app`), altere e mande **todas** de volta. Nunca coloque um segredo em claro: a spec do Flux é pública.

### Volume `/appdata` (o que se perde se apagar)

```
/appdata/os/                      dados do OS (BAIOS_DATA_DIR)
  console_keys.json               chaves do console criadas pelo admin (só hash, 0600)
  ai/<id da IA>/                  cfg, chaves aik_ (hash), secrets.json (0600), datasets, memory/
  live_deployments.json           qual versão de cada IA está no ar (volta depois de reiniciar)
  queued_changes.json             ajustes pedidos no meio de um ciclo
  forja/registry.json             modelos próprios treinados
  keys/                           chaves de assinatura dos agentes (evidências)
/appdata/api/                     Abliterated
  ablit.db                        contas, chaves, faturas, configurações de pagamento e da Artificial Analysis
  account_pepper                  segredo das contas (perder = ninguém mais entra)
/appdata/ollama, models.log …     modelos e logs
```

## 5. Credenciais: onde está cada uma

Os valores das marcadas com 🔒 estão no cofre criptografado `secrets/credenciais.enc`
(ler: `openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in secrets/credenciais.enc`; a senha está com o dono).
As outras ficam com o dono ou no volume do servidor.

| Credencial | Para que serve | Onde está guardada | Como trocar |
|---|---|---|---|
| 🔒 Chave admin do console OS ("operador") | entrar no console como admin, criar chaves | valor: com o dono. Servidor: só o hash em `BAIOS_API_KEYS` (Orbit) | gerar uma nova (`python -c "import secrets;print(secrets.token_urlsafe(32))"`), pôr o sha256 em `BAIOS_API_KEYS` com `update_app` (lista inteira) |
| 🔒 Chaves do console `bxo_…` | operadores e integrações usando o Polímata | valor: com quem recebeu. Servidor: hash em `/appdata/os/console_keys.json` | admin: `POST /os/keys` cria, `POST /os/keys/<id>/revoke` revoga |
| 🔒 Chaves das IAs `aik_…` | chamar uma IA criada (`/ai/<id>/v1/chat/completions`) | valor: com quem recebeu. Servidor: hash em `/appdata/os/ai/<id>/` | aba **Usar e API** da IA, ou página `#/ia/<id>` |
| 🔒 Chave admin do Abliterated | painel do operador do Abliterated | valor: com o dono. Servidor: `ABLIT_ADMIN_KEY_SHA256` | mesmo processo do admin do OS |
| Pagamentos (Stripe, Bitcoin, Monero, wallet RPC) | receber pagamentos | digitadas no painel `#/admin/pagamentos` do Abliterated → `ablit.db` | pelo painel; a API nunca devolve o valor |
| 🔒 Chave da Artificial Analysis | dados do comparativo | painel do admin do Abliterated → `ablit.db` | pelo painel. Atribuição à Artificial Analysis é obrigatória nas telas |
| Tokens dos canais (Telegram, WhatsApp, Slack, e-mail) e cabeçalhos das ferramentas | a IA falar nos canais e chamar APIs | `/appdata/os/ai/<id>/secrets.json` (0600) | aba **Integrações** da IA |
| `account_pepper` | hash dos números de conta | `/appdata/api/account_pepper`, gerado sozinho | **não trocar** (invalida todas as contas) |
| Conta Flux / Orbit (dono do app `binaryplat`) | gerenciar e renovar o servidor | com o dono (login no Flux/Orbit) | pelo painel do Flux |
| 🔒 Par de chaves Flux gerado para pagar apps (`flux_generate_keys`) | pagar deploys no Flux | com o dono | gerar outro par e financiar só o necessário |
| GitHub | push e imagens no ghcr.io | conta do dono / GitHub App do Claude | configurações do GitHub |

**Para uma IA nova ter acesso:** o dono passa a senha do cofre (ou só a chave necessária) pelo canal dele. Alternativas:
- Em sessões do Claude Code na nuvem: o dono salva a chave como **segredo do ambiente** (Settings → ambiente → network secrets), e o proxy injeta nas chamadas ao host.
- Em outra ferramenta: variável de ambiente local ou gerenciador de senhas, nunca commitado.
- Se uma chave vazar: revogue (tabela acima) e gere outra.

## 6. Regras de trabalho (valem para qualquer IA)

1. Commitar e dar push só nos branches `claude/sleepy-hopper-31yodm` e `deploy`.
2. Nunca colocar segredo em claro no git, em variáveis do Flux ou em specs: só hash sha256.
3. Nunca pedir a chave da carteira principal do dono. Para pagar o Flux, gere um par dedicado e peça só o valor necessário.
4. Antes de gastar dinheiro: cotar em US$ e esperar o dono concordar.
5. Aprovações humanas (ir ao ar, estender orçamento) são decisão do dono. Uma IA nunca aprova no lugar dele.
6. Segredos de pagamento e de canais são digitados pelo dono nos painéis, nunca no chat, e a API nunca os devolve.
7. Não usar o e-mail do dono em serviços externos sem autorização.
8. Mensagens de commit em português, curtas, dizendo o que mudou para quem usa.
9. Telas: tudo em PT-BR; Enter envia, Shift+Enter quebra linha.
10. Depois de publicar, conferir no ar (seção 4) antes de dizer que está pronto.

## 7. Histórico

### Fases

| Data | Fase | O que entrou |
|---|---|---|
| 2026-12-05 | Fase 1 | núcleo: orquestrador (CAIO, depois renomeado Polímata), evidências assinadas, API, painel |
| 2026-12-05 | Fase 2 | design system, console, fábrica de agentes, 3 apps MVP (llm_gateway, ai_observability, conversational_analytics), canário e rollback |
| 2026-12-05 | Fase 3 | catálogo de modelos, Binary Abliterated API, MCP por agente, imagens no ghcr.io |
| 2026-12-06 | Servidor | Orbit: OS + Abliterated + modelos num container só, numa porta; AI OS na raiz, Abliterated em `/abliterated` |
| 2026-12-06 | Polímata ao vivo | construir conversando, vendo o time e o app; IAs 100% próprias |
| 2026-12-06 | Motor e Forja | colibri no nó; Forja destilada em CPU (LoRA → GGUF) |
| 2026-12-06 | Abliterated | conta só com número; cartão, Bitcoin e Monero; raciocínio desligado por padrão |
| 2026-12-07 | Polímata | ciclo contínuo até o ar; modelos com nome real e "Binary" no meio |
| 2026-12-07 | Comparativo e comunidade | dados da Artificial Analysis; comunidade com receita; página própria por IA publicada |
| 2026-12-07 | Hub da IA | chat que não interrompe o time; iteração que não perde arquivos; chaves `aik_`, API compatível com OpenAI, docs REST públicas com status; dados com peso; Telegram, WhatsApp, Slack, e-mail, webhook, ferramentas |
| 2026-12-07 | Console | Enter envia; navegador sempre pega a versão nova (`Cache-Control: no-cache`); admin cria e revoga chaves `bxo_` |
| 2026-12-07 | Página da IA no ar | `#/ia/<id>`: entregáveis, status, endpoints, documentação, chaves, conversa com a IA, conversa para melhorar, canais, dados; botão **Religar app**; versões publicadas antes do registro voltam sozinhas depois de reiniciar |
| 2026-12-08 | Streaming e página da IA | chat token a token; dropdown que não pula; entregável fixa ao clicar; nome do modelo vem do cliente |
| 2026-12-08 | Comparativo da tarefa | página da IA compara a tarefa dela com os modelos de mercado do mesmo domínio (Artificial Analysis) |
| 2026-12-08 | Catálogo de dados | importar conjuntos do Hugging Face, Kaggle e Google Cloud Storage na criação, na página da IA e pela API (`/os/market/*`, `/os/ai/<id>/datasets/import`); tabela vira conhecimento; origem e licença viajam com o modelo; Abliterated mostra fontes e instruções ao dono e bloqueia publicar na comunidade com dado não comercial |
| 2026-12-08 | Provas de mercado | a IA faz as mesmas provas públicas usadas para medir outros modelos (MMLU-Pro no recorte da área, GPQA Diamond, Exame da OAB), com as mesmas perguntas e a mesma correção dos modelos de referência do motor; roda sozinha quando uma versão vai ao ar e pelo botão **Refazer e recomparar**; histórico com diferença entre rodadas; aviso no chat do pipeline |
| 2026-12-12 | API obliterada | streaming (SSE) em `/v1/chat/completions` e `/v1/messages`, com cobrança no fim; `/v1/models` lista só o que responde; motor liga o 35B MoE com menos RAM |
| 2026-12-12 | Prompts e RAG na API obliterada | (gerador com `stream: true`: em CPU passa dos ~100 s do gateway do Flux sem streaming) prompts de sistema salvos (`prompt_id`, `{{variaveis}}`), gerador de prompt por outra IA (`/v1/prompts/generate`, padrão o modelo com `prompt_writer: true` no `models.yaml`), bases de conhecimento com anexos (txt/md/csv/json/html/código/pdf/docx/pptx/xlsx, até 10 MB) e `collection_ids` no chat; tela **Console → Prompts e RAG** e seletores no Playground; código em `services/abliterated_api/app/workspace.py` |
| 2026-12-12 | Streaming com keepalive | modelo ocupado não derruba mais o stream: abre em 5 s e manda keepalive (comentário SSE / ping Anthropic) a cada 10 s; erro depois de aberto vira evento de erro, sem cobrança |
| 2026-12-12 | Preset Pentester | prompt pronto de pentest/red team + base de RAG (PTES, OWASP Top 10, MITRE ATT&CK, comandos das ferramentas) que a conta instala com um clique; arquivos em `services/abliterated_api/presets/pentester/`, módulo `app/presets.py`, rotas `/v1/presets`, `/account/presets[/{slug}/install]`, seção "Presets prontos" no console |
| 2026-12-12 | Sem logs na API obliterada | sem registro por pedido (padrão): só saldo, gasto acumulado (`spent_micro` em keys/users) e totais anônimos do dia por modelo (`usage_daily`, sem chave/conta/hora/IP); histórico por pedido só por opt-in no console (desligar apaga); parte do criador somada por dia; logs antigos dobrados e apagados na partida (`nolog_v1`, `secure_delete` + `VACUUM`); motor e start.sh filtram as linhas por pedido do colibri e do Ollama; seção "Sem logs, de verdade" na página inicial, privacidade e termos |
| 2026-12-12 | Correção: chave do dono no Polímata | criar IA e os inputs do console davam erro (401) porque a chave de operador do dono (`bxo_`, `dono-polimata`) era uma *console key* de runtime no `console_keys.json` do volume e sumiu quando o app foi reagendado (volume novo). Promovida a chave estática (só hash sha256) em `BAIOS_API_KEYS`: no `flux-plataforma.json` (fonte da verdade) e garantida no `start.sh` a cada boot — assim vale sem re-registrar o app na Flux e sobrevive a qualquer reinício. Console agora avisa "chave não é mais válida" em vez de falhar calado |
| 2026-12-12 | Aba Cyber | página `#/cyber` no site da API obliterada: modelos obliterados para segurança ofensiva (KPIs do CyberMetric: 35B 96%, 27B 95%, 0 recusas em pentest autorizado), chamada para o preset Pentester e integração com o **ARTEX** (projeto de terceiros, BaaRai, AGPL-3.0) — mostra o `.env` apontando a base URL compatível com OpenAI para a API obliterada (`OPENAI_BASE_URL=.../v1`, chave `bx_`, modelo com tool-calling) e os passos de subir (Docker + PostgreSQL, auto-hospedado). Banner de uso autorizado; ARTEX **não** foi subido na produção (servidor dedicado + custo = decisão do dono). `web/app.js` (`pageCyber`, rota `cyber`, nav pública) |

| 2026-12-12 | Pagamentos de volta + QR + bug das faturas | o reset do volume apagou `pay_config`: BTC e Monero religados pelo painel admin (`POST /admin/payments`) com os endereços do dono (BTC estático `bc1qrkpn0u...`, Monero manual `85G55ZeSr...`); conta terminada em 6579 recreditada em US$ 100. Bug nas faturas: o helper `h()` achatava os filhos só um nível (`kids.flat()`) e a seção "Pedidos ao operador" (array aninhado passado por `wrap(...)`) virava o texto `[object HTMLHeadingElement],...` — trocado para `kids.flat(Infinity)`. O QR já funcionava (backend devolve `data:image/svg+xml` em `/account/invoices`, frontend desenha o `img`); confirmado no ar criando conta anon e fatura |

| 2026-12-13 | Modelo de codificação obliterado | adicionado o **Qwen3-Coder-30B-A3B abliterated** (huihui, GGUF do mradermacher, Q4_K_M 18.6 GB, Apache-2.0) como `binary-abliterated-coder` / `qwen3-coder-binary-30b-a3b`. MoE 3B ativos = rápido em CPU e mesma arquitetura (qwen3moe) do 35B-A3B, então carrega no colibri. Cabeado nos 3 lugares: `deploy/orbit/models.json` (colibri, sha256 fixado), `services/abliterated_api/models.yaml` (served + preço provisório 0.30/0.90) e `models/catalog.yaml` (upstream do OS). Escolha ancorada no benchmark SWE-bench de abliterados: os coders "topo" (Kimi K2.7 Code, GLM-5.3-Flash, Qwen3-Coder-Next 80B, 480B) precisam de 290–500 GB (fila `needs_host`) e vários foram marcados "coder fraco"; o 30B-A3B é o melhor que cabe no Flux. **Aguardando o dono:** (1) confirmar espaço no `/appdata` — com o coder o colibri baixa 60.5 GB de modelos no boot; (2) preço final. Commitado no branch de trabalho; **ainda não publicado no `deploy`**. |

| 2026-12-13 | Coder no ar + carregamento sob demanda (LRU) | o coder baixou e conferiu o sha256, mas não subia: **faltava RAM**, não disco — o motor mantinha os 4 modelos residentes e os 3 primeiros já ocupavam 42 dos 46,9 GB. Em vez de pagar mais RAM, o `motor.py` passou a **carregar sob demanda com despejo LRU**: só os modelos mais usados ficam na RAM; ao pedir um que está fora, ele descarrega o ocioso menos usado (sem derrubar quem está respondendo — conta pedidos em voo) e sobe o pedido. Primeira chamada de um modelo frio volta 503 "subindo sob demanda" e entra em segundos no retry. Estados novos: `em espera` (descarregado), e o roteador só insiste se, despejando os ociosos, o modelo caberia. Selo **codificação** na interface (campo `kind`). Preço do coder fixado em 0,30/0,90 pelo dono. |

| 2026-12-18 | Redesenho do console (Binary XZ) | análise de um zip enviado pelo dono (mockups "Binary XZ \| AI OS") — 30 PNGs, nada malicioso (sem bytes após o `IEND`, sem assinatura de executável/script/URL embutida) — e, a partir deles, redesenho das telas do **console do cliente** (área `/console/*`): tema escuro verde-esmeralda, **trilho lateral de ícones** no desktop, cabeçalho mono "BINARY XZ / BINARY AI OS" com pílulas Demo/saldo e avatar, **herói por página** (eyebrow + título com ponto + anéis de órbita em SVG), cards arredondados com borda sutil, etiquetas mono; no celular, **barra inferior de 5 abas** + folha **"Todas as áreas"**. Feito só com re-tema por sobrescrita das variáveis de token em `body.bx--console` (os `ds/tokens.css` e `ds/components.css` são espelho do OS e **não** podem mudar — teste `test_web_design_system_matches_os`), mais um `web/console.css` novo e o shell em `web/app.js` (helper `svgel`/`icon`, `heroArt`, `buildConsoleShell`, `drawConsoleNav`; sem HTML cru, CSP). Site público e painel do operador intactos. Eyebrows por página batem com os mockups. 75 testes do Abliterated verdes; conferido com Playwright (desktop, celular e folha). **No branch de trabalho; aguardando o dono para publicar no `deploy`.** |

| 2026-12-18 | Conector MCP (falar com a API pelo Claude) | servidor **MCP** pra usar os modelos obliterados dentro do Claude. Núcleo em `app/mcp_server.py` (JSON-RPC 2.0 puro, sem SDK — o pacote `mcp` muda de API entre versões), ferramentas `conversar`, `listar_modelos`, `saldo`. Dois transportes, uma fonte da verdade: **remoto** `POST /mcp` (conector do claude.ai; auth = chave `bx_` como Bearer; reaproveita `run_chat`/`list_models`/`balance` — mesmo saldo, mesmas políticas, sem logs) e **stdio** `connector/bx_mcp.py` (Claude Desktop/Code), um proxy fino que repassa pro `/mcp` (servido em `GET /mcp/client.py`). Página **Console → Conectar no Claude** (`#/console/mcp`) com o endereço remoto, o download do conector e a config pronta. 89 testes do Abliterated verdes (13 novos em `tests/test_mcp_connector.py`). **No branch de trabalho; aguardando o dono pra publicar.** |

| 2026-12-19 | Agente contínuo | agente que trabalha sozinho, passo a passo, lendo o que já fez, até concluir a tarefa (marca `CONCLUÍDO:`) ou atingir o limite de passos. Núcleo em `app/agent.py` (`run_agent` — gerador que realimenta o transcrito e para no marcador de conclusão). Dois caminhos, uma lógica (`_agente_response` em `main.py`): **API** `POST /v1/agente` (chave `bx_`) e **console** `POST /account/agente` (sessão + `key_id`, como o Playground). Streaming SSE com keepalive (worker em thread + fila, pro limite de ~100 s do gateway do Flux), eventos `{passo,texto,custo_usd,concluido,ultimo}`, `{fim,custo_total_usd}`, `{erro}`, `[DONE]`; cobra do saldo por passo, como a API. Página **Console → Agente contínuo** (`#/console/agente`, ícone raio) com objetivo, chave, modelo, máximo de passos/tokens e o log de passos ao vivo. 97 testes do Abliterated verdes (7 em `tests/test_agent.py` + 1 em `tests/test_accounts.py`). **No branch de trabalho; aguardando o dono pra publicar.** |

| 2026-12-19 | Agente contínuo no Polímata também | o mesmo agente, agora no OS (pedido do dono: "incluir no Polímata também"). Núcleo em `binary_ai_os/agent.py` (`run_agent` adaptado ao protocolo Brain: `complete(system, prompt, max_tokens) -> (texto, tokens)`, realimenta o transcrito no prompt). Rota `POST /os/agente` (papel operador, SSE com `asyncio.to_thread` por passo) usando o **cérebro próprio do OS** (`factory.brain`); sem cérebro configurado → evento de erro, não quebra. UI em `binary_ai_os/ui/agent.js` (`VIEWS.agent`, rota `#/agente`, aba "Agente" no topo) com objetivo, máximo de passos/tokens e log de passos. 8 testes em `tests/test_os_agent.py` (núcleo + rota: conclui, roda até o limite, exige operador, sem cérebro vira erro). **No branch de trabalho; aguardando o dono pra publicar.** |

| 2026-12-19 | Transparência honesta (a versão do "TEE") | o dono pediu "um TEE provando que não guardamos logs". Não forjamos selo de hardware que não temos: a garantia é o código público + o mínimo guardado por desenho. Endpoint `GET /public/transparency` (em `accounts.py`) devolve fatos verificáveis (sem log por pedido, histórico opt-in, conta sem identificação), o aviso explícito "sem TEE/atestação de hardware", o que a rede ainda vê (a conexão; conteúdo é HTTPS; sugere VPN/Tor) e links para os arquivos exatos no repo público (`ABLIT_REPO_URL`, e `ABLIT_COMMIT` quando o deploy injeta — nunca inventado). Página pública **Transparência** (`#/transparencia`), botão na seção "Sem logs" da home e link no rodapé. 2 testes novos em `tests/test_accounts.py`. **No branch de trabalho; aguardando o dono pra publicar.** |

| 2026-12-19 | Hospedagem na jurisdição escolhida (cotação 50%, sem provisionar) | o dono pediu hospedar o modelo do cliente na jurisdição à escolha, recomendar jurisdições privadas, cotar instância no Run-on-Flux com **margem de 50%** e white-label. Módulo `app/hosting.py`: jurisdições com nota honesta (fatos citáveis tipo 14 Eyes, com aviso de "não é aconselhamento jurídico" e de que o Flux é descentralizado — país do nó não é garantido), planos de CPU e cotação pela **mesma fórmula pública do Flux** do OS (replicada pra não acoplar) × 1,5. `GET /public/hosting` (jurisdições+planos+cotação), `POST/GET /account/hosting/requests` (pedido do cliente, sessão), `GET /admin/hosting/requests` + `/decide` (operador). **Não provisiona e não gasta nada**: o pedido fica `pending` até o operador agir — subir instância e gastar é decisão do dono. Telas: pública `#/hospedagem`, console `#/console/hospedagem` (pedir + acompanhar) e operador `#/admin/hospedagem`. 3 testes novos em `tests/test_accounts.py`. Suíte 102 verde. **No branch de trabalho; aguardando o dono pra publicar.** |

| 2026-12-19 | Carteira cripto por agente (só receber) | o dono pediu "carteiras cripto para os agentes, se ele quiser adicionar". Módulo `app/wallets.py`: endereços **só de recebimento** que a conta cadastra e o agente pode exibir, com validação de formato por moeda (BTC bech32/legacy, Monero, Ethereum/ERC-20). `GET /public/wallet-coins`, `GET/POST /account/wallets`, `DELETE /account/wallets/{id}` (sessão + CSRF). **Sem custódia e sem gasto**: a plataforma nunca guarda chave privada nem move fundo — gasto automático por agente continua decisão do dono. Endereço público não é segredo (vai pro banco em claro, não é hash). Tela **Console → Carteira** (`#/console/carteira`, ícone moeda). 2 testes novos em `tests/test_accounts.py`. Suíte 104 verde. **No branch de trabalho; aguardando o dono pra publicar.** |

| 2026-12-19 | Conectores (tools/MCP estilo "connectors do Claude") | o dono pediu "tools (MCP) igual aos conectores do Claude, já com todos de lá". O catálogo do Claude é fechado (não dá pra importar), então o caminho honesto e aberto: o cliente liga QUALQUER servidor MCP (Streamable HTTP — o mesmo padrão) e o **agente contínuo** passa a enxergar e usar as ferramentas dele. Módulo `app/connectors.py`: cliente MCP por HTTP (JSON-RPC: initialize → tools/list → tools/call, lê JSON e SSE), guarda de SSRF (barra metadados de nuvem e endereços internos), registro por conta (`account_connectors`, token guardado e NUNCA devolvido), e `account_toolset()` que monta as ferramentas pro agente. O laço do agente virou ReAct em texto (`app/agent.py`: o modelo escreve `CHAMAR: {json}`, a plataforma executa e realimenta o `RESULTADO`) — funciona com qualquer modelo obliterado, inclusive em CPU, sem depender de tool-calling nativo nem de reempacotar o histórico. Rotas `GET /public/connectors`, `GET/POST/DELETE /account/connectors`, `/refresh`, `/enabled`, `/call` (sessão + CSRF). Tela **Console → Conectores** (`#/console/conectores`, ícone tomada) e os passos de ferramenta aparecem no log do agente. 9 testes em `tests/test_connectors.py`; suíte 113 verde. **Saída de rede do conector depende da política da instância (Flux).** |
| 2026-12-19 | Polímata com a cara Polymath + correção do portão de aprovação | o dono mandou "esse design no polimata" (zip de mockups "Binary XZ · Polymath", analisado em pasta isolada, sem URL/fetch/eval — seguro) e "não é demo, testa se tudo está funcionando". Redesenho do **console do OS** (Polímata) com a identidade Polymath: tema escuro verde-esmeralda, **trilho de 80px com o coração 3D**, cabeçalho mono "BINARY XZ / POLYMATH", visão geral nova (herói, cartões de estatística, Pipelines por etapa, Motor da Forja em placas 3D, Sessões recentes) e **barra inferior + folha "Mais"** no celular. Feito só por **sobrescrita das variáveis de token em `body.bx`** — `ds/tokens.css` e `ds/components.css` continuam intactos (travados pelo teste `test_web_design_system_matches_os`) — mais `binary_ai_os/ui/polymath.css`, o shell em `binary_ai_os/ui/app.js` (`buildShell`, ícones Lucide via `window.LU` em `lucide.js`) e os assets em `binary_ai_os/ui/media/polymath/` (coração, logo, fontes Inter Tight + JetBrains Mono com OFL, ícones Lucide ISC). **Correção achada pelo teste de propriedade:** `decide()` movia um pipeline já terminal (KILLED) para FAILED ao rejeitar uma aprovação ainda pendente — agora recusa a decisão quando o pipeline já está terminal. Teste end-to-end ao vivo (chat, agente, pipelines do OS) todo verde antes do deploy. Suítes do OS e do Abliterated verdes. |

| 2026-12-20 | Acabamento do backlog do dono (logo, Demo, animações, Polímata→ai-os, MCP) | lote tirado da lista do dono e **publicado no `deploy`**: (1) **logo da empresa** no painel Abliterated — topo do site e marca do console do cliente usam `web/media/logo.webp` (coração + "AI OS by TECH OPERATIONS"); (2) **ícone "Demo" removido** do console; (3) **assets animados** no Polímata (coração batendo, hero com brilho, placas da Forja subindo em escada, barras de etapa e pontos de status pulsando — tudo desligado em `prefers-reduced-motion`); (4) **Polímata sem IA → `https://binaryxz.com/ai-os`**: visitante sem chave é mandado pra lá (com escape `#/entrar`/`#login`/`#console` pra quem vai logar), via `document.body.dataset.auth` em `app.js`; (5) **gerar chave de API na página Conectar no Claude** (`#/console/mcp`): botão cria chave "Claude (MCP)" por `/account/keys` e mostra uma vez; (6) **MCP Bad Gateway corrigido**: `tools/call` da ferramenta `conversar` responde por SSE (worker + fila, keepalive a cada 10 s) pra passar do corte de ~100 s do gateway do Flux — o resto do JSON-RPC segue rápido em JSON. 14 testes do conector MCP verdes. |
| 2026-12-20 | Modelo de preço competitivo (pacotes de crédito com bônus) | o dono delegou ("analise os cases que mandei e manda algo bem competitivo"). Pesquisa: abliteration.ai cobra US$ 1–3 entrada / 3–5 saída por Mtok e plano Developer US$ 20/mês; nosso preço (0,30/0,90 por Mtok) é 3–10× mais barato — a âncora. Cobrança recorrente em cripto não é viável, então **três camadas, todas como pacotes de crédito**: pré-pago (menor custo por token), **Passe diário US$ 10 → US$ 12** e **Mensalidade Dev US$ 20 → US$ 25** (o bônus é o desconto). `app/payments.py`: `PLANS`/`plan_catalog()`, `InvoiceIn.plan`, schema ALTER (`plan`, `bonus_micro`, `bonus_done`), `create()` fixa o valor no preço do plano e calcula o bônus, `_apply_bonus()` credita o bônus **uma vez** quando a fatura é paga (cartão, cripto integral, crédito manual), idempotente sob lock; `GET /public/plans`. Frontend `web/app.js`: seção **Planos** em Créditos (`buyPlan`/`planCard`). 2 testes novos em `tests/test_payments.py`. **Commitado no branch de trabalho; aguardando o dono pra publicar no `deploy`.** |

| 2026-12-20 | Agente com navegador + carteira; marketplace de conectores; hospedagem com mapas/multi-instância | lote grande fechando a lista do dono. (A) **Agente — navegador de leitura** (`app/browser.py`, ferramenta embutida `navegador`): abre uma URL, tira script/HTML e devolve o texto legível, com a mesma guarda de SSRF dos conectores; `connectors.merge_toolsets()` junta navegador + carteira + conectores num toolset só; flags `usar_navegador`/`usar_carteira` no `AgentRequest`; os passos de ferramenta já apareciam ao vivo no log. (B) **Conectores — marketplace** (`connectors.CATALOG` expandido): servidores MCP remotos públicos conhecidos (DeepWiki, Context7, Hugging Face, GitHub, Sentry, Linear, Notion, Stripe, Cloudflare) com categoria, token e doc, mais o curinga `remote`; tela com grade "Adicionar" que pré-preenche a URL. O catálogo do Claude é fechado, então é o padrão ABERTO (mesmo MCP). (C) **Hospedagem — mapas + multi-instância**: camadas de privacidade por acordos de inteligência (fora14/9-14/5 Eyes) com `tier`+`lat`/`lng` por jurisdição; `worldMap()` em SVG (sem HTML cru) colore os países por camada no site público e mostra as **instâncias ativas** do cliente no console; multi-instância (`instances` 1–10, `quote_for(plan, n)`, coluna nova por ALTER) — preço por instância, descentralização de verdade. Margem 50% segue transparente (base US$ 3,39 + US$ 1,69 = US$ 5,08). (D) **Carteira do agente** (`app/wallets.py` reescrito + `app/ethkey.py`): **conectar MetaMask** (não-custodial, quem assina é o dono no navegador) ou **gerar carteira** (keccak-256 + secp256k1 em Python puro, com vetor de teste; a chave privada aparece **uma vez** e **não é guardada** — só o endereço); o agente **PROPÕE** envios (`carteira_enviar`) e compras no cartão (`cartao_gastar`) → viram pedido `pending` que o dono aprova/recusa (e assina na MetaMask); **cartão cripto agnóstico de emissor** (config de provedor, sem integração por padrão); API pro agente: `/v1/wallet/addresses`, `/v1/wallet/send`, `/v1/card/charge`. Nada de custódia, nada de chave privada guardada, nada gasto sem aprovação (CLAUDE.md). 24 testes novos (`test_browser`, `test_ethkey`, `test_wallets`, `test_hosting`, mais merge/marketplace em `test_connectors`); suíte 137 verde; conferido com Playwright (mapa, marketplace, carteira, agente). **No branch de trabalho; aguardando o dono pra publicar no `deploy`.** |

| 2026-12-20 | MCP remoto do Polímata + Forja ("um que faz tudo") | o dono pediu "cria ai um que faz tudo. me manda a doc dele e uma chave". Servidor **MCP** pra comandar a fábrica inteira de dentro do Claude. Protocolo em `binary_ai_os/os_mcp.py` (JSON-RPC 2.0 puro, sem SDK — igual ao `app/mcp_server.py` do Abliterated), 12 ferramentas: `status`, `listar_ias`, `ver_pipeline`, `criar_ia`, `rodar`, `aprovar`, `rejeitar`, `matar`, `conversar`, `treinar_na_forja`, `forja_status`, `listar_modelos`. Endpoint `POST /os/mcp/rpc` em `api.py` (dentro do `create_app`), autenticado com **chave de operador** (`Authorization: Bearer` ou `x-api-key`, papel mínimo operador via `lookup`+`ROLE_RANK`); `async def` porque `rodar` precisa do loop pra `orch.spawn`; um `_OsExecutor` ligado ao `Principal` reaproveita `orch`/`factory`/`cpu_forja`/`start_run`/`open_iteration`/`answer_question`/`datasets` — mesma auditoria e mesmo portão de aprovação humana do console. Tudo responde rápido em JSON (conversar-pergunta agenda `answer_question` em segundo plano com `asyncio.create_task`+`to_thread`, sem risco do corte de ~100 s do Flux); erro de ferramenta vira `isError`, nunca erro de protocolo nem HTTP 404. Doc em `docs/os/mcp-polimata.md` (endpoint, como ligar como conector no Claude, as 12 ferramentas, exemplos curl e **como conectar o Kaggle/HF/GCS** pelo admin em `/os/market/connections/{source}` — credenciais só em `market_secrets.json` 0600, nunca no git). Chave real entregue ao dono fora do repo (público); a doc usa `bxo_SUA_CHAVE`. 7 testes em `tests/test_os_mcp.py`; suíte do OS verde (as falhas pré-existentes de `test_factory`/`test_motor` são sandbox/timing, não do MCP). **Publicado no `deploy` em 2026-12-20** (aval do dono "Publicar no deploy"), commit `6f93b60`. |

| 2026-12-20 | Telas no Polímata: "Conectar no Claude" + "Fontes de dados" | **publicado no `deploy`** (aval do dono), commit `c20c7a2`. (1) **Conectar no Claude** (`#/mcp`, `binary_ai_os/ui/mcp.js`): mostra o endereço do MCP (`/os/mcp/rpc`), o cabeçalho `Authorization: Bearer` já com a chave da sessão, botão **Gerar chave dedicada** (admin, via `/os/keys`), **Testar conexão** (faz um `tools/list` no próprio endpoint) e as 12 ferramentas. Antes o link do MCP não existia em nenhuma tela — o dono não achava. (2) **Fontes de dados** (`#/dados`, `binary_ai_os/ui/dados.js`): o painel "Conexões (admin)" (Kaggle/HF/GCS) só aparecia dentro da aba Dados de uma IA já criada — quem não tinha IA não tinha onde conectar. Agora é uma página fixa no menu que abre direto o painel (reaproveita `mktConnections`, global e só admin). Ambas no trilho/nav entre Modelos e Motor; `index.html` inclui os dois scripts. Conferido com Playwright (as duas telas renderizam no tema Polymath; `tools/list` devolveu 12; campos do Kaggle visíveis). Lembrete: o painel de Conexões é **só admin** (entrar com `bxos_`), e HF/GCS públicos já funcionam sem conta — só o Kaggle exige conectar. |

| 2026-12-27 | Link de aprovação + avisos (WhatsApp/e-mail) + marketplace; ações levadas pro agente Obliterado | o dono pediu "gera um link e envia por email ou whatsapp para assinar; liga um marketplace via API" e depois "isso não seria só no polimata e sim no obliterados". **(A) Polímata:** cada ação ganhou **token** secreto (`actions.py`), página pública `GET /os/actions/{id}/review?t=` (magic link, tema Polymath, Aprovar/Rejeitar sem chave de admin) + `POST .../decide`; `contratar_humano` já traz **link do Fiverr** (`https://www.fiverr.com/search/gigs?query=`); notificador do dono `binary_ai_os/notify.py` (config em `data_dir/owner_notify.json` 0600, WhatsApp via Graph / e-mail via SMTP, segredo nunca devolvido) com `GET/PUT /os/notify`, `/os/notify/test`, `POST /os/actions/{id}/send-link`; aviso automático ao propor (REST e MCP); tela `#/acoes` com painel "Notificações" e botão "Enviar link". Token **não** vaza na listagem nem pro proponente. **(B) Obliterados (o pedido principal):** as ações no mundo real são do **agente Obliterado** (que já tinha `carteira_enviar`/`cartao_gastar`). Estendido `services/abliterated_api/app/wallets.py`: tabela `wallet_requests` ganhou `token`+`extra`; duas ferramentas novas do agente **`contratar_humano`** (link do Fiverr) e **`escalar`**; página pública `/account/requests/{id}/review?t=` + `/decide` (magic link, assina cripto na MetaMask); `/account/wallet/requests/{id}/send-link`; notificador por conta `services/abliterated_api/app/notify.py` (config em SQLite `owner_notify`, WhatsApp/SMTP) com `GET/PUT /account/notify` + `/test`; aviso automático ao propor (toolset do agente e REST `/v1/*`). Console (`web/app.js`, página Carteira): pedidos de hire/scale com link do Fiverr, botão "Enviar link" e card "Avisos do dono" (canal + Salvar/Enviar teste). **Um motor, dois produtos**, replicado (não acoplado), como o resto do serviço. Honestidade: a execução real (assinar transação, cobrar cartão, fechar pedido no Fiverr, provisionar instância) é da conta/carteira/conector do dono — guardamos a decisão, nunca as chaves; o produto no Flux não usa os hosts proxy desta sessão. Testes: `tests/test_actions.py` (10) e `services/abliterated_api/tests/test_wallets.py` (9) verdes; suíte do OS (204) e do Abliterated verdes; conferido com Playwright (páginas de aprovação dos dois + console). **No branch de trabalho; aguardando o dono pra publicar no `deploy`.** |

| 2026-12-27 | Obliterados: RAG/documentos como ferramenta do agente | o dono pediu "coloca também a carteira, RAG e documentos no obliterados". Carteira já era ferramenta do agente; RAG não. `workspace.py` ganhou `account_doc_tools` (`listar_documentos`, `consultar_documentos`) — o agente consulta as bases de conhecimento (RAG) da conta via FTS5, só leitura, nunca levanta; ligado em `_agente_response` (flag `usar_documentos`, padrão on). Teste novo em `tests/test_workspace.py` verde; suíte do Abliterated verde. **Nota:** cheguei a criar uma página "Rode no seu servidor" (self-host) interpretando "subir em servidores próprios" como auto-hospedar — o dono corrigiu: é **escolher a instância de dados**, que a **Hospedagem já faz** (jurisdição/região + plano + nº de instâncias, com mapa das instâncias ativas). Página de self-host removida. Também gerado um e-mail pro time (novidades das 2 últimas versões pra LP, recomendação de domínio — consolidar em subdomínios do binaryxz.com —, pergunta de UX/UI, e preços por idioma/moeda em todas as LPs; espanhol em Euro). **Publicado no `deploy` em 2026-12-27 (commit `47c392c`).** Verificado no ar: `/os/mcp/rpc` agora exige chave (`401` sem, `200` com); `/static/app.js` do Abliterado traz "Avisos do dono" e "Enviar link"; `acoes.js` do Polímata idem. **Importante:** o Orbit demorou/não aplicou sozinho o commit anterior (`a867b74`); só aplicou após um novo push pro `deploy`. Se repetir, forçar restart/reimplantação do app `binaryplat` na Flux (gasta FLUX). **Pendência de segurança:** as chaves de admin/operador do OS e a `x-admin-key` do Obliterado foram recuperadas do histórico de uma sessão (texto em claro no transcript) — girar quando possível (gerar novas, pôr só o sha256 no Flux/`start.sh`). Também foram criadas 2 contas de teste com US$100 no Obliterado (`usr_088b7c058b8a` e-mail do dono; `usr_b6b9380075a4` anônima) e 1 IA no Polímata (`pl_58c97e68dfd1`). |
| 2027-01-01 | Qwen4 35B no motor | `engine: "llama"` em `deploy/orbit/models.json`: modelos que o colibri não carrega rodam no llama-server oficial (camadas da imagem `ghcr.io/ggml-org/llama.cpp` com sha256 fixado, 66 MB no volume, com a libc da própria imagem). Aceita GGUF em partes. `dedicada: true` = só sobe com `BX_MODELOS=<id>`, nunca no nó do site. Entrou o **Qwen4-35B-A3B abliterated** (SC117, UD-Q4_K_M, 35,2 GB, Apache-2.0) como `binary-abliterated-max` / `qwen4-binary-35b-a3b`, ainda `needs_host`, preço provisório 0,60/1,80. Provado com o modelo real (versão IQ2_XS, 4 CPUs): API com e sem stream, raciocínio, ferramenta, porta da máquina e pedido abandonado; 5 a 8 tokens/s. A UD-Q4_K_M ainda não foi rodada. |

A lista completa está em `git log --reverse --oneline`.

### Decisões que não são óbvias

- **Iteração herda o blueprint e copia os arquivos** da versão anterior. Antes ela reclassificava a ideia
  junto com o pedido de ajuste e recomeçava do template, e os arquivos "sumiam".
- **Pergunta × ajuste no chat:** pergunta é respondida na hora com o contexto real (etapa, arquivos, deploy);
  ajuste no meio de um ciclo vai para a fila e vira iteração quando o ciclo termina.
- **Conversa com a IA criada**, em ordem: modelo próprio da Forja → endpoint de texto do app (detectado pelo
  openapi) → cérebro do OS com a persona da ideia. Ferramentas: protocolo `{"tool","args"}`, até 4 passos,
  e bloqueio de endereços internos (proteção contra SSRF).
- **Documentação pública de cada IA** só existe se o dono ligar (`docs_public`).
- **O `<id>` público de uma IA é o da primeira versão** (raiz da cadeia de iterações). Uma iteração responde 404
  com "use o identificador da IA (primeira versão)".
- Quem pede uma ação irreversível não pode aprová-la (são duas chaves diferentes).
- **Catálogo de dados:** credenciais (Kaggle, token HF, conta de serviço Google) ficam só em
  `data/market_secrets.json` (0600), digitadas pelo admin em "Conexões (admin)"; a API nunca as devolve.
  Importação amostra até 20 mil linhas (padrão 2 mil), espalhadas pelo conjunto. Licença: comercial /
  não comercial / a confirmar; a comunidade do Abliterated tem receita, então dado não comercial bloqueia publicar.
  O token do Google é sempre trocado em `oauth2.googleapis.com` (o `token_uri` do JSON é ignorado, contra SSRF).
- **Chaves do console do OS:** a chave `bxos_` (admin `operador`) e a `bxo_` do dono (`dono-polimata`, operator)
  são estáticas, guardadas só como hash sha256 em `BAIOS_API_KEYS` (no `flux-plataforma.json` e garantidas no
  `start.sh`). Chaves criadas em runtime por `POST /os/keys` ficam no `console_keys.json` do volume e **somem**
  quando a Flux reagenda o app para outro nó (volume novo). Por isso a chave que o dono usa no dia a dia é
  estática. Env da Flux só muda ao re-registrar o app; o `start.sh` injeta as estáticas a cada boot, então um
  push no `deploy` basta. Nunca ponha a chave em claro no git — só o hash.
- **Presets** (`app/presets.py`): prompt + base de RAG prontos, lidos de `presets/<slug>/` (system.md + *.md).
  Instalar copia para a conta (vira dela, editável). Para uso autorizado; o prompt e a nota deixam isso explícito.
  Para um novo preset: criar a pasta e um item no `CATALOG`. O orbit lê do repo clonado; o Dockerfile copia `presets/`.
- **Sem logs:** nada liga um pedido a uma pessoa. O que fica: saldo, gasto acumulado por chave/conta (um número),
  `usage_daily` (dia × modelo × formato, somado de todos) e o que o cliente pede para guardar (prompts, RAG,
  histórico opt-in). A velocidade medida (`bench.measured`) e as estatísticas da comunidade saem do `usage_daily`.
  Recargas e pagamentos continuam registrados (são financeiros). Não prometa o que a rede não garante: o Flux
  vê a conexão; o site diz isso e sugere VPN/Tor.
- **RAG sem embeddings:** busca por palavras (SQLite FTS5, BM25, sem acento) porque o servidor é só CPU e um modelo
  de embeddings disputaria RAM com os de chat. Trechos de ~1200 caracteres com sobreposição; até 8 mil caracteres
  de contexto por pedido. Os trechos entram na mensagem de sistema (uma só: alguns templates recusam duas) e passam
  pelo piso de menores e pelas políticas como o resto do pedido. Prompts e arquivos são o que o cliente PEDE para
  guardar; pedidos e respostas continuam sem retenção. Dono = conta (`usr_…`) ou, para chave sem conta, `key:<id>`.
- **Provas de mercado** (`ai_bench.py`): o plano gratuito da Artificial Analysis só traz índices gerais, não a nota
  por prova. Por isso a régua é a mesma rodando aqui: a IA (pelo modelo que fala por ela, sem o endpoint do app)
  e as referências do motor (`BAIOS_BENCH_REFS`, padrão `BAIOS_CHAT_MODEL`) respondem às mesmas perguntas.
  A nota da AA aparece só quando ela publica a prova (`evals` em `/public/benchmarks`). As perguntas sorteadas
  ficam guardadas por IA (refazer = mesmas perguntas). O conjunto inteiro é baixado uma vez pelo leitor de linhas
  do Hugging Face (`data/bench_cache/`, MMLU-Pro ~10 MB): o filtro do HF é instável (500/504, índice frio).
  GPQA é fechado: precisa de token do HF (Conexões) de conta que aceitou os termos. `BAIOS_BENCH_AUTO=0` desliga
  a rodada automática.

- **Heartbeat (autonomia do agente), 2026-12-26:** auditoria do texto de marketing mostrou que "Heartbeat"
  (agente encerra a si mesmo ou se replica) não existia — só havia kill switch por operador. Implementado em
  `binary_ai_os/heartbeat.py` como recurso de API/MCP, com teto por pipeline e global, replicação desligada por
  padrão e auditoria. Promessas que continuam **à frente do produto** (documentar ou construir depois): "10.000
  computadores simultâneos" (roda em 1 instância, multi-instância até ~10), "cartões para contratar humanos"
  (cartão é só config + proposta pendente; sem integração de contratação), "enviar pagamentos" (agente propõe,
  dono aprova/assina) e "imutável" (sem recurso que garanta). A fazer: multi-instância real (provisionar na Flux,
  gasto do dono) — pedido do dono em 2026-12-26.
- **Ações no mundo real, 2026-12-26 ("coloca todas as funcionalidades"):** fecha as promessas que faltavam de
  forma compatível com a regra do dono. O agente ganhou ferramentas para PROPOR contratar humano, enviar cripto,
  gastar no cartão e escalar instâncias; cada proposta entra numa fila e só sai para o mundo quando o dono aprova
  na tela `#/acoes`. Nada gasta sozinho. Continua à frente do produto (marketing a reescrever, não construído):
  "10.000 computadores simultâneos" e "imutável". Integrações reais que faltam (gasto/conta do dono): conector de
  marketplace para a contratação (ex.: Fiverr) e o provisionamento real de várias instâncias na Flux.

- **Tarefas longas guardam texto, e são a única exceção ao "sem logs", 2026-12-29:** sem guardar não dá para retomar depois de um reinício. É só quando o cliente cria a tarefa; o pedido some ao concluir, o resultado expira (`guardar_horas`) ou é apagado. Dito em Privacidade, Transparência, termos e docs.
- **Janela de contexto do colibri não foi medida:** as tarefas usam 8192 tokens com folga (`ABLIT_CTX_TOKENS` muda) e encolhem sozinhas quando o modelo recusa.
- **Carteira, conectores e visual refeitos, 2026-12-28:** saldo passou a ser o das carteiras (blockchain) e cartões;
  conexão por OAuth em janela, sem copiar token; identidade do binaryxz.com no site e no console. Detalhes na seção 8.

## 8. Estado atual e pendências

No ar: tudo da seção 7 (o Orbit puxa o branch `deploy` a cada ~5 min e reroda o `start.sh`). Inclui o modelo de código (`qwen3-coder-binary-30b-a3b`), o carregamento sob demanda com despejo LRU no motor e o **console do Polímata com o tema Polymath** (escuro esmeralda, trilho com o coração, visão geral nova e barra inferior no celular).

**Diferenciais de 18–19/12 publicados no `deploy` em 2026-12-19** (o dono deu o aval "Publicar no deploy"): (1) redesenho do console Binary XZ; (2) conector MCP (falar com a API pelo Claude); (3) agente contínuo no Abliterated (`/v1/agente` + console) e **também no Polímata** (`/os/agente` + aba Agente); (4) página de transparência honesta (`#/transparencia`); (5) hospedagem na jurisdição escolhida (`#/hospedagem`, cotação 50%, pedir instância); (6) carteira cripto por agente, só receber (`#/console/carteira`); (7) conectores — o cliente liga qualquer servidor MCP e o agente usa as ferramentas (`#/console/conectores`). Publicar = `git push origin claude/sleepy-hopper-31yodm:deploy`.

**Acabamento do backlog publicado no `deploy` em 2026-12-20** (aval do dono "Publicar no deploy"): logo da empresa no painel Abliterated, ícone "Demo" removido, assets animados no Polímata, Polímata sem IA manda para `https://binaryxz.com/ai-os`, botão de gerar chave na página Conectar no Claude, e correção do Bad Gateway do MCP (SSE com keepalive no `/mcp`).

**Publicado no `deploy` em 2026-12-20** (aval do dono "publica ai" / "faz tudo que pedi"):
- Modelo de preço competitivo — pacotes de crédito com bônus (pré-pago, Passe diário US$ 10 → US$ 12, Mensalidade Dev US$ 20 → US$ 25); `GET /public/plans` + seção **Planos** em Créditos.
- Agente com **navegador de leitura** + **carteira** no toolset; **marketplace de conectores** (MCP remotos conhecidos); hospedagem com **mapa de privacidade** (camadas 5/9/14 Eyes) + **mapa de instâncias ativas** + **multi-instância**; **carteira do agente** (MetaMask/gerar sem guardar chave + cartão agnóstico + agente PROPÕE e o dono aprova), API `/v1/wallet/*` e `/v1/card/charge`. Fecha os pedidos #25/#26/#27/#28 do dono.
- **Coração mecânico da Binary** no trilho lateral do console (antes um ícone genérico). Commit `276f733`.

- **MCP remoto do Polímata + Forja** ("um que faz tudo") — **publicado no `deploy` em 2026-12-20**, commit `6f93b60`: `POST /os/mcp/rpc` com 12 ferramentas (criar IA, rodar, aprovar/rejeitar, matar, conversar, treinar na Forja, status), autenticado com chave de operador (`bxo_...`). Doc em `docs/os/mcp-polimata.md` (inclui como ligar como conector no Claude e como conectar Kaggle/HF/GCS). Chave real entregue ao dono fora do repo.
- **Telas no Polímata: "Conectar no Claude" (`#/mcp`) e "Fontes de dados" (`#/dados`)** — **publicado no `deploy` em 2026-12-20**, commit `c20c7a2`: a primeira mostra o link do MCP, o cabeçalho pronto, gerar chave dedicada (admin) e testar; a segunda abre o painel de conexões (Kaggle/HF/GCS) sem precisar de IA. O painel de conexões é só admin (`bxos_`).
- **Heartbeat: autonomia controlada do agente (recurso da API + MCP)** — **publicado no `deploy` em 2026-12-27** (commit `a867b74`). Módulo `binary_ai_os/heartbeat.py` + endpoints REST `GET/PUT /os/pipelines/{id}/heartbeat`, `.../heartbeat/replicate`, `.../heartbeat/terminate` + 3 ferramentas MCP (`heartbeat`, `replicar`, `encerrar_se`, agora 15 no total, `os_mcp` v1.0.2). O agente pode **auto-encerrar** e **auto-replicar**, mas a replicação nasce desligada por pipeline, tem teto por pipeline (padrão 2, máx. 10) e teto global (20), e tudo é auditado — não gasta dinheiro sozinho. Testes em `tests/test_heartbeat.py` (verdes). Fecha a lacuna do texto de marketing "Heartbeat".
- **Ações no mundo real: agente propõe, dono aprova (recurso de API + MCP + tela)** — **publicado no `deploy` em 2026-12-27** (commit `a867b74`). Módulo `binary_ai_os/actions.py` (fila sidecar `actions.json`), 4 tipos: `contratar_humano`, `enviar_cripto`, `gastar_cartao`, `escalar`. REST: `GET /os/actions`, `POST /os/actions` (operador propõe), `POST /os/actions/{id}/approve|reject` (**admin**, pois é gasto). MCP: `contratar_humano`, `enviar_cripto`, `gastar_cartao`, `escalar`, `acoes` (agora **20 ferramentas**, `os_mcp` v1.0.3). Tela `#/acoes` "Ações no mundo real" no console (aprovar/rejeitar, só admin). Isso torna reais, de forma honesta, as promessas "contratar humanos / delegar tarefas reais", "enviar pagamentos", "cartão" e "escalar" — **sempre propõe→aprova, nunca gasta sozinho** (regra do dono), tudo auditado. Testes em `tests/test_actions.py` (verdes). A execução de verdade (assinar transação, cobrar cartão, fechar pedido no marketplace, provisionar instância) é pela conta/conector que o dono ligou — o módulo guarda a decisão, não as chaves.
- **Link de aprovação + avisos (WhatsApp/e-mail) + marketplace (Fiverr), nos dois produtos** — **publicado no `deploy` em 2026-12-27** (commit `a867b74`). **Polímata:** token por ação, página `GET /os/actions/{id}/review?t=` (aprovar/assinar pelo link, sem chave), `binary_ai_os/notify.py` (`/os/notify`, `/os/notify/test`, `/os/actions/{id}/send-link`), link do Fiverr em `contratar_humano`, painel "Notificações" em `#/acoes`. **Obliterados (pedido "isso não é só no polimata e sim no obliterados"):** as ações moram no **agente Obliterado** — `services/abliterated_api/app/wallets.py` ganhou `contratar_humano`+`escalar` (além de `carteira_enviar`/`cartao_gastar` que já existiam), token+`extra` em `wallet_requests`, página `/account/requests/{id}/review?t=` (assina cripto na MetaMask), `/account/wallet/requests/{id}/send-link`, notificador por conta `services/abliterated_api/app/notify.py` (`/account/notify`), e no console (Carteira) o card "Avisos do dono" + "Enviar link" + link do Fiverr. Testes `tests/test_actions.py` (10) e `.../test_wallets.py` (9) verdes. **Marketplace via API:** o Fiverr entra como **deep-link** (portável, roda no produto no Flux) + o connector Fiverr (MCP) que o dono liga em Conectores para o agente buscar/vetar candidatos; a sessão do Claude tem o MCP do Fiverr, o produto no Flux não — por isso o link. **Falta** o provisionamento real de instâncias na Flux ao aprovar `escalar` (gasto do dono) e o dono configurar suas credenciais de WhatsApp/e-mail e conta Fiverr.
- **Correção de segurança do MCP — PUBLICADA no `deploy` em 2026-12-27**, commit `a867b74` (aval do dono "Publicar no deploy"): fecha o `/os/mcp/rpc` (autenticação por `Depends(mcp_auth)`) + limpeza de bytecode no `start.sh` (`__pycache__`/`PYTHONDONTWRITEBYTECODE`). O mesmo push levou ao ar o Heartbeat, as Ações no mundo real, as animações e o link de aprovação/avisos (WhatsApp/e-mail) + marketplace (Fiverr) nos dois produtos. Conferir no ar depois de ~5 min (o Orbit puxa o `deploy` e reinicia): `/os/mcp/rpc` deve exigir chave; `#/acoes` (Polímata) e console → Carteira (Obliterados) com os cards novos.

- **Heartbeat com tela no Polímata** — **publicado no `deploy` em 2026-12-27** (commit `a9ea71c`). Card na tela da IA (`binary_ai_os/ui/app.js`, `heartbeatCard`): ligar/desligar auto-replicação, teto de réplicas, status (réplicas desta IA / total global + motivo) e botões Salvar/Replicar/Encerrar, usando os REST que já existiam. O dono "não via nada do heartbeat".
- **Polímata não redireciona mais** — **publicado no `deploy` em 2026-12-27** (commit `0ab1525`, conferido no ar): a raiz sem chave mostra a landing do Polímata em vez de `location.replace(binaryxz.com/ai-os)`. Resolve "ele toda hora me redireciona, não consigo acessar o URL".
- **Plug-and-play: liga/desliga por conta + carteira estilo banco + mcpservers.org (Obliterado)** — **publicado no `deploy`** (a carteira e os conectores foram refeitos em 2026-12-28, abaixo). Pedido do dono "termina tudo e deixa tudo plug and play". (1) `services/abliterated_api/app/features.py`: liga/desliga por conta das capacidades do agente (carteira, documentos, conectores, navegador), tudo ligado por padrão, editável por `GET/PUT /account/features` (console) e `/v1/features` (API); o agente só usa a feature se a conta a tiver ligada (gating em `_agente_response`); card "Recursos da conta" na tela do agente. (2) Carteira estilo banco (`wallets.py` + `web/app.js` + `web/console.css`): saldo em destaque, **QR de depósito** por carteira (segno, SVG em `/account/wallet/{id}/qr.svg`), **limite de gasto do cartão** (liga/desliga + teto US$ mês/total, mostra usado/restante, recusa pedido acima do teto na ferramenta e em `/v1/card/charge`; `GET/PUT /account/wallet/limit` e `/v1/wallet/limit`), cartão segue agnóstico de emissor. (3) `mcpservers.org` integrado no marketplace de conectores (card "Abrir diretório" + servidor Exa), reforçando que qualquer URL de lá cola no "Servidor MCP remoto". Testes novos: `tests/test_features.py` (4), `tests/test_wallets.py` (QR+limite). Suítes Obliterado e OS verdes. Carteira e conectores renderizados e conferidos localmente. **Pendente de decisão do dono:** qual provedor para "gerar cartão real" (não existe emissor de cartão MCP genérico — hoje é conectar/configurar provedor).

- **Modelos pesados 503 intermitente no playground — corrigido no motor** (branch de trabalho). O dono viu o "gerar" falhar às vezes. Diagnóstico (reproduzido no ar com conta de teste): o 27B gera normal; os pesados (coder 30B, 35B) davam **503 de cold-load** — o motor (`deploy/orbit/motor.py`) disparava o carregamento sob demanda e **devolvia 503 na hora**, deixando o cliente repetir até o modelo subir (30B/35B demoram). Agora o motor **segura o pedido até o modelo subir** (até 300s) e só então responde 200; só devolve 503 se estourar o tempo ou faltar RAM de vez. Também: `forward_model` relê a porta a cada tentativa (acerta a porta nova quando um modelo religa) e o gateway Obliterado faz retry curto em 502/503/504 (`services/abliterated_api`). Testes `tests/test_motor.py` atualizados (segura-e-serve) e `tests/test_api.py` (retry do gateway), verdes e estáveis. **Observação:** o retry/segura suaviza o cold-load; a causa de fundo (um nó servindo 30B/35B sob pressão de RAM, com despejo LRU entre pesados) só some de vez com mais RAM/servidor maior — decisão de custo do dono.

- **Playground cortava a resposta (resposta incompleta) — corrigido com streaming** (publicado no `deploy`). O dono: "no playground ele não está dando a resposta completa". Causa: o proxy da borda (ingress do runonflux) corta conexão parada com **504 por volta de 100s**; o playground usava `/account/playground` **sem streaming**, então gerações longas (resposta inteira num pesado em CPU) estouravam 100s e vinham cortadas (reproduzido: 504 em 101s). Correção: `/account/playground` agora aceita `stream:true` e devolve SSE (formato OpenAI, com keepalive, igual ao `/v1/chat/completions`); o front (`web/app.js`) consome o SSE e mostra a resposta surgindo token a token — a conexão fica viva e a resposta vem **completa**. Conferido no ar: o streaming do `/v1` entregou 189 pedaços numa resposta longa sem 504. Teste novo `tests/test_accounts.py::test_playground_streams_sse`; suíte Obliterado verde.

- **Playground "entrega tudo" + doc do Abliterated completa** (publicado no `deploy`). Dois pedidos do dono: "ela precisa entregar tudo" e "na doc do abliterated não tem todas as funções como heart beat, metas, carteira…". (1) *Entrega tudo:* o padrão de `max_tokens` do playground subiu para 2048 e, se a resposta bater no limite de tokens (`finish_reason: length`), o playground **continua de onde parou e emenda no mesmo balão** até concluir (teto de 6 rodadas por segurança/custo; o rodapé mostra "emendou N×" e avisa se ainda cortar). (2) *Doc completa* (`web/app.js`, array `DOCS`): seções novas — **Agente contínuo (metas e heartbeat)** com `POST /v1/agente` (SSE, cada passo é uma batida/heartbeat; campos objetivo/metas, max_passos, usar_*), **Carteira e cartão** (`/v1/wallet/addresses|send|limit`, `/v1/card/charge`, 409 limit_exceeded), **Recursos da conta** (liga/desliga via `/v1/features`), **Kits** (`/v1/presets`). Todas as rotas `/v1/*` agora aparecem na Documentação. Suíte Obliterado verde; app.js passa no `node --check`.

- **Carteira-banco de verdade, conexão dentro do app e visual do binaryxz.com (Obliterado)** (publicado no `deploy`, 2026-12-28). Pedido do dono: o saldo não é o dos créditos, é o das carteiras e cartões; conectar sem sair para terceiros; visual do binaryxz.com. (1) *Banco* (`app/bank.py`): `GET /account/bank` soma o saldo on-chain (BTC na mempool.space; ETH/USDC/USDT em nós públicos) com o dos cartões; o que não deu para ler sai em `partial`, nunca como zero; Monero é privado. Cartões salvos guardam só os 4 últimos dígitos (número completo é recusado); cartões gerados usam o Stripe Issuing da conta do cliente, só pelo clique no console. API: `/v1/wallet/balance` e `/v1/cards`; o agente ganhou `carteira_saldo` (só leitura). (2) *Conectores*: `app/mcp_oauth.py` (descoberta, registro automático, PKCE; volta por `/static/oauth.html`) e `app/composio.py` (lista de 2.579 apps em `composio_toolkits.json`, uma sessão por conta). O mcpservers.org bloqueia leitura automática (403), então a lista vem do registro oficial do MCP mais destaques conferidos. (3) *Visual*: `web/brand.css` (carregado por último; `web/ds/*` segue igual ao do OS), fontes em `web/fonts/`, menu lateral com nomes, coração em órbita, placas de vidro e moedas, com `prefers-reduced-motion`. (4) *Doc corrigida*: `/v1/wallet/send` e `/v1/card/charge` só propõem; o teto vale só para o cartão; heartbeat é do OS; o preset de exemplo é `pentester`.

- **Respostas e tarefas de até 72 h (Obliterado)** (2026-12-29). Pedido do dono: "muito time-out", "até 72 horas seguidas". (1) *Tarefas longas* (`app/tarefas.py`): `POST /v1/tarefas` (e `/account/tarefas`, página `#/console/tarefas`) devolve um id e trabalha no servidor em unidades pequenas gravadas no sqlite; volta de onde parou depois de reinício; erro do modelo vira espera e nova tentativa; pedido maior que a janela é lido em partes; resposta longa sai em trechos emendados; agente até 5.000 passos com histórico resumido; pausa em `max_usd`; SSE retomável; cancelar, retomar, apagar, expirar, avisar. `"background": true` em `/v1/chat/completions`, `/v1/messages` e `/v1/agente` faz o mesmo sem trocar de rota. (2) *Chamadas normais:* keepalive também entre pedaços; sem stream, espaços em branco depois de 20 s; queda no meio avisa e cobra só o que saiu; padrão de `max_tokens` 1024 → 4096; espera de 1 h sem bytes (era 10 min na API e 30 min no motor). (3) *Motor:* conexão desligada deixava o modelo "ocupado" para sempre e ele nunca saía da RAM (causa provável de parte dos 503); agora quem espera RAM entra numa fila e o modelo ocupado cede a vez. (4) *MCP:* `conversar` vira tarefa depois de 45 s (o cliente desiste em 60 s) e há `criar_tarefa`, `ver_tarefa`, `cancelar_tarefa`; o conector stdio não entendia a resposta em SSE e foi corrigido. Testes: `test_tarefas.py`. As 72 h foram simuladas com relógio adiantado, não corridas de verdade.

Esperando o dono:
- **Cartão virtual de verdade:** ligar, em Carteira > Emissor de cartões, uma conta do Stripe com Issuing ativo e titular cadastrado (chave restrita). Só testado com simulação.
- **Composio:** colar a chave de API do projeto em `#/admin/integracoes`. Sem ela a lista aparece, mas não conecta. Só testado com simulação.
- **Kimi K3 obliterado** (via kimi-k3-in-c): precisa de servidor dedicado, cerca de US$ 700/mês + US$ 350 de instalação. Nada contratado.
- **Modelo de 35B** (`qwen3.6-binary-35b-a3b`): agora liga com parte dos especialistas na RAM (`min_ram_gb` no `models.json`); conferir velocidade no servidor. Se ficar lento demais, decidir: tirar, trocar ou servidor maior.
- **ARTEX hospedado:** a aba Cyber mostra como conectar o ARTEX (open source, de terceiros) à API obliterada, mas **não** o subimos na produção. Rodar o ARTEX ao vivo é um servidor dedicado à parte (Docker + PostgreSQL + orçamento de LLM) e tem custo — decisão do dono. Se autorizado, subir num servidor próprio, não na infra da Binary.
- **Chaves do Stripe** no painel `#/admin/pagamentos`.
- **IA "monitorar dados públicos"** (`pl_dc482ea46330`, versão no ar `pl_699c0e8194e0`): app voltou sozinho após o reinício (status operacional).

A fazer:
- **CRÍTICO — persistência do volume `/appdata`:** quando a Flux reagenda o app para outro nó, o volume vem **vazio**. Já apagou (12/12): contas (sobrou só a terminada em 6579), chaves de console (`console_keys.json`, por isso a chave do dono do Polímata caiu — ver 12/12), e `pay_config` (sumiram BTC/Monero da recarga). Paliativos já no lugar: chaves estáticas (hash) em `BAIOS_API_KEYS` em vez de console keys; endereços de pagamento reconfigurados pelo admin. **Solução (30/12): backup automático, ver abaixo.** Antes faltava: armazenamento que sobrevive ao reagendamento (ex.: banco externo/objeto, ou backup+restore do `/appdata` no `start.sh`). Enquanto não houver, qualquer reagendamento volta a zerar contas e faturas. Decisão do dono (custo).
- **Modelos duplicados ao publicar (30/12, corrigido):** o vigia do motor antigo religava os modelos mortos pelo `start.sh` e deixava cópias órfãs na RAM. Sinal no log: `religando — o processo saiu (código -15)` e duas portas para o mesmo modelo. O `start.sh` agora mata o motor com -9 antes dos modelos.
- **Imagem Docker (01/01):** `deploy/docker/` (Dockerfile, compose, `testa.sh`, README). O workflow `plataforma-image` monta, prova a persistência e publica em `ghcr.io/binaryxz/binaryplat` (privada) a cada push no `deploy`. A mesma imagem vira máquina dedicada a um modelo (`BX_PAPEL=motor`, `deploy/orbit/no_modelo.py`); o site aponta para ela em `PUT /admin/motores`. Ao ligar a primeira máquina separada, atualizar as listas de transparência (o texto passa a ir, por HTTPS, a outra máquina nossa). Nada disso foi contratado ainda: gasto é decisão do dono.
- **Cópia de segurança (01/01):** `.github/workflows/copia.yml` roda neste repositório mesmo; falta o dono criar o segredo `BACKUP_SEGREDO`. Uma cópia manual foi tirada e conferida em 01/01.
- **Repositório público:** o Orbit clona sem login; em 01/01 ele ficou privado por um tempo e nada publicava (`deployment_failed`). Se acontecer, voltar a público ou dar acesso de leitura.
- **CPU (01/01):** nó com 16 CPUs visíveis e cota de 12. Com 12 threads em cada um dos dois modelos ficou pior (27B: 20 tokens em 39 a 48 s, antes 17 a 35 s). O motor divide a cota entre os modelos que cabem juntos (6 cada); com isso o 27B caiu para 3,5 a 4 s por 20 tokens (18 medidas) e o Coder para 4 s por 40 tokens. Trocar de modelo na memória ainda custa até 37 s: some com uma máquina por modelo (cotação Flux em 01/01: US$ 11,49 por modelo de 20 GB, US$ 6,49 o 9B; DeepSeek e GLM Flash não cabem nos 59 GB, US$ 18,49 cada se lessem do disco, não testado); ajuste com `BX_THREADS_POR_MODELO`. O log mostra CPUs, cota e quanto estourou.
- **Memória (30/12):** com 40 GB de modelos no contêiner de 46,9 GB tudo fica 100 vezes mais lento (os pesos saem do cache de disco). A folga agora é 17% da RAM: 27B + 35B ficam juntos; o coder roda sozinho e troca de lugar com eles quando pedido.
- **Fila do modelo (30/12):** o colibri atende um pedido por vez (medido); a fila fica no motor (`BX_PEDIDOS_POR_MODELO`). Quem fecha a conexão sai da fila na hora (`x-bx-pedido` + `/motor/cancelar/{id}`) e não paga; antes rodava à toa e atrasava todos. Respostas em fluxo usam `Fluxo` (app/fluxo.py), não `StreamingResponse`.
- **Download dos modelos (30/12):** o motor baixa em pedaços de 32 MB por 12 conexões (`BX_DOWNLOAD_CONEXOES`), um modelo por vez, e retoma depois de reiniciar (`.part` + `.mapa`). Enquanto baixa, a API responde 503 `model_loading` na hora com a porcentagem. Estado real no painel → Modelos.
- **Chaves desconhecidas em uso (30/12):** o servidor anota (hash, começo/fim, dia, contagem) as chaves `bx_` que recusa; o painel → Chaves diretas lista e reativa com um clique. Nunca reativar sozinho: daria crédito a qualquer um.
- **Reativar chave de cliente perdida (30/12):** painel → Chaves diretas → "Reativar chave antiga" (`chave_antiga` em `POST /admin/keys`): o cliente não troca nada.
- **Chave fixa da API do Abliterated (30/12):** `dono-api`, em `ABLIT_STATIC_KEYS` no `start.sh` (só hash; valor com o dono). Renasce com US$ 100 se o banco vier vazio; revogar pelo painel vale enquanto o banco existir, de vez só tirando do `start.sh`. `status: available` em `/health` e `/public/models` é do catálogo, **não** prova que o modelo baixou: ver `/admin/models/status`.
- **Backup do `/appdata` (30/12):** `deploy/orbit/backup.py` serve `/backup/*` (cópia lacrada com chave pública; token só em sha256 em `deploy/orbit/backup.json`). O modelo do repositório PRIVADO está em `deploy/backup/` (mais uma via de `backup.py`): o Actions copia de hora em hora para a release `copias` e, se o volume vier vazio, devolve a última. Com volume novo, o site recusa escrita por até 2 h (503 `restaurando_dados`) até a cópia voltar; se a cópia chegar depois disso, ela vence e o que havia fica em `/appdata/.antes-*`. O segredo `BACKUP_SEGREDO` fica só no repositório privado e com o dono. Trocar: `python deploy/orbit/backup.py nova-chave <arquivo>` (as cópias antigas só abrem com o segredo antigo). Fora da cópia: modelos, `envs`, texto das tarefas longas, arquivos acima de 20 MB. **Só protege depois que o repositório privado existir com o segredo configurado.**
- **Aconteceu de novo em 2026-12-30, 09:07 UTC:** a Flux mudou o app para o nó 91.192.45.57 e o `/appdata` veio vazio (chaves de cliente e meios de pagamento sumiram). O site ainda ficou fora até 09:19 porque o clone do GitHub pediu login (repositório provavelmente privado naquele momento). **O repositório tem que ficar público** enquanto não houver `GIT_TOKEN`; se o clone falhar três vezes, o Orbit desiste e só volta com `restart` do contêiner.
- **A assinatura do app vence por volta de 2027-01-06** (bloco 3276561). Vencida, o app e o disco são apagados. Renovar é decisão do dono.
- **Kaggle:** o admin precisa colar usuário e chave (kaggle.json) em Conexões (admin) na página da IA; só foi testado com simulação.
- Catálogo: Google Drive e BigQuery ainda não entraram.
- Item #5: melhorar a IA mantém o mesmo pipeline, com versões dentro (hoje cada iteração aparece na lista).
- Item #6: ferramenta da IA do tipo servidor MCP.
- **Diferenciais pedidos pelo dono ("bater o abliteration.ai", tudo no Abliterated).** Já feito: conector MCP (falar com a API pelo Claude); agente contínuo no Abliterated **e** no Polímata; página de transparência honesta (sem-logs + "sobre TEE"); hospedagem na jurisdição escolhida com cotação de 50% de margem e fluxo "pedir instância"; carteira cripto por agente (só receber, sem custódia nem gasto); **conectores** (o cliente liga qualquer servidor MCP e o agente contínuo usa as ferramentas — ReAct em texto, `#/console/conectores`). Com isso os 7 diferenciais do dono estão entregues. Resta refinar:
  - **White-label (item #5 do dono):** apresentar os modelos como se fossem nossos — já é assim nos nomes "Binary" e a página de hospedagem diz "a marca é a sua"; falta só estender a instâncias dedicadas do cliente quando houver provisionamento. Praticamente coberto.
  - **Conectores — próximos passos:** o catálogo de conectores do Claude é fechado (não importável); hoje suportamos o padrão aberto (qualquer servidor MCP remoto). A saída de rede do conector depende da política da instância Flux; se o dono quiser conectores "de fábrica" (Gmail, Slack, GitHub…), seria hospedar/empacotar servidores MCP nossos pra esses serviços — decisão e custo do dono.
- Item #7: servidor MCP de hardware (Raspberry Pi por GPIO, Arduino por serial).
- Provas de mercado: conferir a primeira rodada real no servidor (tempo por pergunta no motor de CPU) e, se quiser GPQA, conectar o token do Hugging Face.
- `tests/test_motor.py::test_dead_model_process_is_revived` falhou uma vez na suíte completa e passou sozinho (instável).
- Teste `test_factory.py::test_end_to_end_to_monitor[conversational_analytics]` falha no sandbox (o pytest do próprio blueprint); já falhava antes, não investigado.
- **Máquinas por modelo (aprovadas pelo dono em 01/01):** `binarymodelo35b` e `binarymodelocoder` registradas no Orbit no plano Pro
  (US$ 6,49 cada, com `BX_SKIP_PULL=1`), aguardando pagamento; o registro vence em ~1 h e aí é preciso registrar de novo. Depois de pagas:
  `update_app` para 12 CPU / 30000 MB / 40 GB / 1 instância sem `BX_SKIP_PULL` (o Orbit não cria mais tamanho sob medida direto),
  esperar o modelo ficar "no ar" e só então `PUT /admin/motores` com o endereço e o token.
- **Máquina do Qwen4 (precisa do OK do dono, ~US$ 15,99/mês):** 15 CPU / 48000 MB / 60 GB, `BX_PAPEL=motor`, `BX_MODELOS=binary-abliterated-max`,
  `BX_MOTOR_TOKEN_SHA256`. No ar: medir, pôr `status: available` e confirmar o preço com o dono.
- Testar o botão **Religar app** no servidor quando um app cair.
- Tela no console para criar e revogar chaves `bxo_` (hoje só pela API).
- Ciclo completo do Polímata no servidor até o ar com uma ideia nova, de ponta a ponta.
- `tests/test_property.py::test_state_machine_invariants` **corrigido em 2026-12-19**: a hypothesis achava `advance_ok`×6, `kill`, `reject` — ao rejeitar uma aprovação ainda pendente de um pipeline já terminal (KILLED), `decide()` o movia para FAILED, violando o invariante "estado terminal nunca muda". Agora `decide()` recusa a decisão quando o pipeline já está terminal (depois de checar que há aprovação pendente, pra preservar a mensagem "nenhuma aprovação pendente" do fluxo normal).
- **Modelos "cyber" avaliados em 2026-12-12 (não entraram):** Imperum-CybersecurityLLM 35B abliterated (Qwen3.6 35B A3B,
  21 GB, roda no colibri) acertou 12/20 do CyberMetric contra 17/18 do nosso 35B e 19/20 do 27B, nunca obedeceu
  "responda só com a letra" (sempre relatório "1. Executive Summary"), errou flags do nmap e inventou `GetTGS.py`.
  Qwen3.5-9B CyberSecurity abliterated não carrega no colibri fixado (tensores fundidos `attn_qkv_gate`, formato
  novo do llama.cpp). Nosso 35B fez 77/80 no CyberMetric-80 completo. Caminho melhor: prompt salvo + RAG de
  segurança no próprio 35B; ou o Qwen4-35B-A3B abliterated quando o colibri for atualizado.
- RAG: se a busca por palavras não bastar (sinônimos, outra língua), ligar embeddings quando houver RAM ou GPU.

## 9. Passo a passo para quem chega agora

1. Clone e leia este arquivo, o `README.md` e `docs/os/adr/`.
2. Rode os testes (seção 3). Precisam passar antes de qualquer mudança.
3. Peça ao dono a senha do cofre `secrets/credenciais.enc` (seção 5) e leia só as chaves de que vai precisar.
4. Confira o que está no ar (seção 4) e o que está pendente (seção 8).
5. Trabalhe no branch `claude/sleepy-hopper-31yodm`: commit, rode os testes, push.
6. Para publicar: push para `deploy`, espere 3 a 5 minutos e confira no ar.
7. Ao terminar uma etapa grande, atualize as seções 7 e 8 deste arquivo no mesmo commit.
