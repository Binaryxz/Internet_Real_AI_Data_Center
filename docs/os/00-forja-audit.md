# 00 — Auditoria da Forja

**Data:** 05/12/2026 · **Repositório:** `Binaryxz/Internet_Real_AI_Data_Center` · **Branch:** `claude/sleepy-hopper-31yodm`

## Achado principal

O repositório estava **vazio** no início desta sessão: nenhum commit, nenhum branch remoto, tamanho 0 na API do GitHub.
Nenhum repositório da conta se chama "Forja". O responsável decidiu construir tudo aqui.

Consequência: o prompt mestre pressupunha uma Forja pronta, com pipeline de 12 estágios, motor Soup, control plane, gateway, MCP, A2A, canais e worker de GPU. **Nada disso existe ainda.**

## O que foi feito em vez de reutilizar

| Capacidade da Forja pressuposta | Situação | Onde está agora |
|---|---|---|
| Audit log com hash encadeado | **Construído** (núcleo do OS) | `binary_ai_os/store.py` |
| Fila de aprovações | **Construída** | `binary_ai_os/polimata.py` (`request_approval`/`decide`) |
| Kill switch global e por pipeline | **Construído** | `binary_ai_os/polimata.py` (`kill`, `kill_all`, cancelamento de tarefas) |
| Artifact store com hash | **Construído** (endereçado por sha256) | `binary_ai_os/artifacts.py` |
| Pipeline de treino validate→SFT→DPO→GRPO→…→register | **Não existe** | contrato em `binary_ai_os/forja.py` (`ForjaClient`) + `LocalForjaStub` |
| Gateway OpenAI-compatível | **Não existe** | blueprint `llm_gateway` (Fase 2) |
| Servidor MCP / toolbox MCP | **Não existe** | Fase 2 (executores de papel) |
| A2A, swarm, heartbeat | **Não existe** | Fase 2 |
| Canais (Telegram, WhatsApp, Slack, voz, e-mail) | **Não existe** | Fase 3 |
| Inference manager (llama-server) | **Não existe** | blueprint `model_infrastructure` |
| Worker de GPU externo | **Não existe** | Fase 3 |
| Painel web | **Construído** (identidade Binary Tech Operations) | `binary_ai_os/ui/` |

## Pontos de extensão definidos

- `ForjaClient` (`submit_recipe`, `job`, `transcribe`, `engine_status`). Quando a Forja existir, basta implementar esse protocolo e injetá-lo em `create_app(forja=...)`.
- O stub **nunca simula resultado**: jobs voltam com `status="stub"`, e o painel exibe "stub" em cada camada do motor.
- `KeyRing` aceita chaves públicas de agentes via `BAIOS_TRUSTED_SIGNERS`. Cada executor da Fase 2 terá a sua.

## Riscos abertos

1. **Escopo:** construir a Forja do zero (treino, export GGUF, gates) é um projeto à parte, maior que o próprio OS. Recomendação: começar a Fase 2 pelos blueprints que não exigem treino (gateway, observabilidade) e decidir num ADR se a Forja será construída ou se adotaremos um motor de treino aberto (ex.: TRL/Axolotl) atrás do `ForjaClient`.
2. **Licenças não verificadas:** os 44 componentes em `docs/os/licenses.md` estão `unverified`, porque esta sessão só tinha acesso a este repositório.
3. **Preços (Flux/Akash/io.net):** não revalidados. A FluxEdge (GPU) foi desligada, segundo o briefing.
4. **Cérebro dos agentes:** a escolha de modelo aberto vs. API comercial no runtime ainda não está em ADR.
5. **Chave de API no WebSocket:** o painel passa a chave na query string do stream. Antes de expor fora da rede interna, trocar por ticket de curta duração.
