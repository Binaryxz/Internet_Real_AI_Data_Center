# ADR 0007: ecossistema MCP por agente

Status: proposto · 2026-12-05

## Decisão

1. **Registro único em `mcp/servers.yaml`.** Cada ferramenta tem uma classe de acesso: `read`, `write`, `untrusted_input`, `spend`, `deploy` ou `admin`. As versões de terceiros ficam fixadas (npm/PyPI de 2026-12-05).
2. **Cada `role.yaml` declara `mcp:`**, a lista de servidores e ferramentas do papel. O OS se recusa a subir se a política falhar.
3. **Regras:**
   - quem lê conteúdo externo não escreve nem publica no mesmo papel;
   - `deploy` só com `can_deploy`, e cada chamada exige aprovação humana aprovada, ligada a um pipeline;
   - `spend` só com orçamento em USD;
   - `admin` nunca vai para agente;
   - obliterado nunca vai para `qa_safety`.
4. **Portão (`McpGate`) e auditoria.** O portão decide cada chamada e registra o resultado na auditoria encadeada. Runtimes de agente consultam `POST /os/mcp/check`.
5. **Config por agente** em `GET /os/roles/{id}/mcp-config`, no formato `mcpServers` com `allowedTools`. Só os nomes das variáveis vão na config, nunca os valores.
6. **Três servidores próprios** (SDK oficial `mcp` 2.x, stdio):
   - `baios-os`: pipelines, aprovações e evidências;
   - `baios-models`: catálogo, spec Flux e pergunta ao cérebro do papel;
   - `baios-abliterated`: saldo e chat na API de obliterados.

## Ressalva

Ainda não há runtime de agente que chame MCP sozinho. Os executores da fábrica são código determinístico. O portão, a config e os servidores estão prontos para quando o runtime (OpenHands ou outro) entrar. Até lá, servem para conectar clientes MCP de fora (Claude Code, IDEs) com o escopo de cada papel.
