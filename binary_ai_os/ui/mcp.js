"use strict";
// Conectar no Claude: endereço do MCP remoto do Polímata + Forja, cabeçalho pronto, gerar chave
// dedicada (admin) e testar a conexão. Usa h(), section(), lu(), KEY, api()/post(), toast() e o
// roteador de app.js. O servidor é binary_ai_os/os_mcp.py em POST /os/mcp/rpc.

const MCP_TOOLS = [
  ["status", "visão geral da fábrica"],
  ["listar_ias", "lista as IAs/pipelines"],
  ["ver_pipeline", "detalhe de uma IA (estágio, aprovações, mensagens)"],
  ["criar_ia", "cria uma IA a partir de uma ideia em texto"],
  ["rodar", "põe o Polímata para trabalhar no pipeline"],
  ["aprovar", "aprova a etapa pendente"],
  ["rejeitar", "rejeita a etapa pendente"],
  ["matar", "interrompe um pipeline (kill switch)"],
  ["conversar", "pergunta (responde sem parar) ou ajuste (vira iteração)"],
  ["treinar_na_forja", "treina/destila um modelo próprio na Forja"],
  ["forja_status", "status dos jobs da Forja"],
  ["listar_modelos", "catálogo de modelos do OS"],
];

function mcpCopyRow(label, value) {
  const inp = h("input", { class: "bx-input", readonly: true, value, onclick: (e) => e.target.select() });
  const copy = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button" }, lu("copy"), " Copiar");
  copy.onclick = async () => {
    try { await navigator.clipboard.writeText(value); toast("Copiado."); }
    catch (_) { inp.select(); toast("Selecione e copie (Ctrl+C).", true); }
  };
  return h("div", { class: "bx-field" }, h("label", {}, label),
    h("div", { class: "bx-hstack", style: "gap:8px" }, inp, copy));
}

VIEWS.mcp = () => {
  const base = `${location.origin}/os/mcp/rpc`;
  const header = `Authorization: Bearer ${KEY || "bxo_SUA_CHAVE"}`;

  // chave dedicada só para o Claude (admin): usa /os/keys, mostra uma vez
  const keyOut = h("div", { class: "bx-mt-4" });
  const genBtn = h("button", { class: "bx-btn bx-btn--sm", type: "button",
    disabled: S.meRole !== "admin" || undefined }, "Gerar chave dedicada (Claude MCP)");
  genBtn.onclick = async () => {
    genBtn.disabled = true;
    try {
      const r = await post("/os/keys", { name: `Claude MCP ${new Date().toISOString().slice(0, 10)}`, role: "operator" });
      keyOut.replaceChildren(
        h("p", { class: "bx-small" }, "Guarde agora — a chave não aparece de novo:"),
        mcpCopyRow("Chave nova", r.key),
        mcpCopyRow("Cabeçalho pronto", `Authorization: Bearer ${r.key}`));
      toast("Chave criada.");
    } catch (e) { toast(e.message, true); }
    finally { genBtn.disabled = S.meRole !== "admin" || false; }
  };

  // testar a conexão: um tools/list contra o próprio endpoint, com a chave da sessão
  const testOut = h("span", { class: "bx-small bx-muted" });
  const testBtn = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button" }, "Testar conexão");
  testBtn.onclick = async () => {
    if (!KEY) { toast("Entre com sua chave de operador primeiro.", true); return; }
    testBtn.disabled = true; testOut.textContent = "testando…";
    try {
      const r = await fetch(base, { method: "POST",
        headers: { "content-type": "application/json", "authorization": `Bearer ${KEY}` },
        body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/list" }) });
      let n = 0;
      try { const j = await r.json(); n = ((j.result || {}).tools || []).length; } catch (_) { /* */ }
      testOut.textContent = r.ok && n ? `OK — ${n} ferramentas disponíveis.` : `Resposta inesperada (${r.status}).`;
    } catch (e) { testOut.textContent = "falhou: " + e.message; }
    finally { testBtn.disabled = false; }
  };

  const steps = h("ol", { class: "bx-prose" },
    h("li", {}, "No Claude: Configurações → Conectores → Adicionar conector personalizado."),
    h("li", {}, "URL: cole o endereço do MCP ao lado."),
    h("li", {}, "Cabeçalho de autenticação: cole a linha Authorization (Bearer + sua chave de operador)."),
    h("li", {}, "Salvar. As 12 ferramentas abaixo passam a aparecer para o Claude usar."));

  return [
    section("bx-deep pm-start", h("div", { class: "bx-wrap" },
      h("span", { class: "bx-badge" }, "CONECTAR NO CLAUDE"),
      h("h1", { class: "bx-display bx-mt-5" }, "Comande o Polímata de dentro do Claude"),
      h("p", { class: "bx-prose bx-mt-4" }, "Um servidor MCP que faz tudo: criar IA, rodar o Polímata, " +
        "aprovar/rejeitar as etapas, conversar, treinar na Forja e ver status — com a mesma auditoria e o " +
        "mesmo portão de aprovação humana do console."))),
    section("bx-sage bx-section--tight",
      h("div", { class: "bx-panel" },
        h("div", { class: "bx-panel__main" },
          h("div", { class: "bx-label" }, "Endereço e chave"),
          mcpCopyRow("Endereço do MCP (URL)", base),
          mcpCopyRow("Cabeçalho de autenticação", header),
          h("p", { class: "bx-small bx-muted" }, KEY
            ? "O cabeçalho usa a chave com que você entrou. Para uma chave separada só do Claude, gere abaixo (admin)."
            : "Entre com sua chave de operador no topo para ver o cabeçalho pronto."),
          h("div", { class: "bx-hstack bx-mt-4", style: "gap:8px" }, genBtn),
          keyOut,
          h("div", { class: "bx-hstack bx-mt-4", style: "gap:8px" }, testBtn, testOut)),
        h("div", { class: "bx-panel__aside" },
          h("div", { class: "bx-label" }, "Passo a passo"), steps))),
    section("bx-cream bx-section--tight",
      h("h2", { class: "bx-h2" }, "O que o Claude passa a fazer"),
      h("div", { class: "bx-grid bx-mt-4" }, MCP_TOOLS.map(([n, d]) =>
        h("div", { class: "bx-item" },
          h("div", {}, h("div", { class: "bx-item__title" }, n), h("div", { class: "bx-item__sub" }, d)))))),
  ];
};

ROUTES.unshift([/^#\/mcp$/, "mcp", "#/mcp"]);
