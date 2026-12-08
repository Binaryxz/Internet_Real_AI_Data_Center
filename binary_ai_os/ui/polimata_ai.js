"use strict";
// Polímata · a IA criada: usar (conversa, status, API e docs), dados de treino com peso e integrações.
// Segredos só são enviados; a API nunca devolve, a tela mostra "configurado".

var PMAI = { shown: null, v: null, chat: [], newKey: null, hook: {}, pid: null, reload: null };

const pmaiState = (t) => ({ "operacional": "ok", "registrado": "ok", "sem versão no ar": "", "degradado": "warn", "fora do ar": "bad", "com erro": "bad", "sem modelo": "bad" })[t] ?? "";
const pmaiTag = (t) => h("span", { class: `bx-tag pm-st pm-st--${pmaiState(t) || "idle"}` }, t);

async function pmAiShow(tab) {
  const pane = PM.refs[tab];
  PMAI.shown = `${PM.pid}:${tab}`;
  PMAI.pid = PM.pid;
  PMAI.reload = () => { PMAI.shown = null; pmAiShow(PM.tab); };
  pane.replaceChildren(h("div", { class: "pm-empty" }, "carregando…"));
  try {
    PMAI.v = await api(`/os/ai/${PM.pid}`);
  } catch (err) {
    pane.replaceChildren(h("div", { class: "pm-empty" }, err.message));
    return;
  }
  if (PMAI.root !== PMAI.v.root) { PMAI.root = PMAI.v.root; PMAI.chat = []; PMAI.newKey = null; }
  const render = { usar: pmAiUse, dados: pmAiData, canais: pmAiChannels }[tab];
  pane.replaceChildren(...render(PMAI.v));
}
const pmAiReload = () => PMAI.reload && PMAI.reload();

function pmaiCard(title, ...kids) {
  return h("div", { class: "pm-card" }, title ? h("h3", { class: "pm-card__h" }, title) : null, ...kids);
}
function pmaiCode(text) {
  const pre = h("pre", { class: "pm-src pm-code" }, text);
  const copy = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost pm-copy", type: "button", onclick: async () => {
    try { await navigator.clipboard.writeText(text); toast("Copiado."); } catch (_) { toast("Não deu para copiar.", true); }
  } }, "copiar");
  return h("div", { class: "pm-codebox" }, pre, copy);
}

// Lê o SSE de /os/ai/{pid}/chat/stream e chama onDelta(texto) a cada pedaço. Resolve com o evento "done".
async function pmAiStream(pid, messages, onDelta) {
  const r = await fetch(`/os/ai/${pid}/chat/stream`, { method: "POST",
    headers: { "x-api-key": KEY, "content-type": "application/json" }, body: JSON.stringify({ messages }) });
  if (!r.ok || !r.body) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (_) { /* não-JSON */ }
    throw new Error(msg);
  }
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = "", done = null;
  for (;;) {
    const { value, done: fin } = await reader.read();
    if (fin) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) !== -1) {
      const frame = buf.slice(0, i); buf = buf.slice(i + 2);
      const line = frame.split("\n").find((l) => l.startsWith("data:"));
      if (!line) continue;
      let ev; try { ev = JSON.parse(line.slice(5).trim()); } catch (_) { continue; }
      if (ev.type === "delta") onDelta(ev.text);
      else if (ev.type === "done") done = ev;
      else if (ev.type === "error") throw new Error(ev.message || "falha no streaming");
    }
  }
  return done || {};
}

// ------------------------------------------------------------------ Usar
function pmAiUse(v) {
  const st = v.status;
  const cards = [["Geral", st.overall], ["Conversa", st.chat.state, `via ${st.chat.via}`],
    ["App", st.app.state, st.app.latency_ms != null ? `${fmt(st.app.latency_ms, 0)} ms` : ""]];
  if (st.model) cards.push(["Modelo próprio", st.model.state, st.model.id]);
  for (const [k, c] of Object.entries(v.integrations)) if (c.enabled) cards.push([c.label, c.last_error ? "com erro" : "operacional", `${fmt(c.events)} mensagens`]);
  const status = pmaiCard(null, h("div", { class: "bx-hstack pm-between" }, h("b", {}, `Status · ${st.title}`),
    h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: pmAiReload }, "atualizar")),
  h("div", { class: "pm-stgrid" }, cards.map(([t, s, sub]) => h("div", { class: "pm-stcell" },
    h("div", { class: "bx-small bx-muted" }, t), pmaiTag(s), sub ? h("div", { class: "bx-small bx-muted" }, sub) : null))),
  st.app.state === "sem versão no ar" ? h("p", { class: "bx-small bx-muted" }, "Nenhuma versão no ar ainda: a conversa já funciona com o modelo da Binary e a persona da IA; o app e os endpoints dele aparecem quando você aprovar a publicação.") : null);

  // conversa direta com a IA
  const log = h("div", { class: "pm-aichat", "aria-live": "polite" });
  const draw = () => {
    log.replaceChildren(...(PMAI.chat.length ? PMAI.chat.map((m) => h("div", { class: `pm-msg pm-msg--${m.role === "user" ? "user" : "polimata"}${m.streaming ? " pm-msg--stream" : ""}` },
      h("div", { class: "pm-msg__who" }, m.role === "user" ? "Você" : `IA${m.via ? ` · ${m.via}` : ""}${m.ms ? ` · ${fmt(m.ms / 1000, 1)} s` : ""}`),
      h("span", { class: "pm-msg__text" }, m.content), m.streaming ? h("span", { class: "pm-cursor", "aria-hidden": "true" }) : null,
      m.tools && m.tools.length ? h("div", { class: "bx-small" }, `ferramentas: ${m.tools.map((t) => `${t.tool}${t.ok ? "" : " (erro)"}`).join(", ")}`) : null))
      : [h("div", { class: "pm-empty" }, "Converse direto com a IA criada. É o mesmo cérebro que responde na API, no WhatsApp, no Telegram, no Slack e no e-mail.")]));
    log.scrollTop = log.scrollHeight;
  };
  draw();
  const box = h("textarea", { class: "bx-textarea", rows: 2, maxlength: 8000, placeholder: "Escreva para a sua IA…" });
  const send = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Enviar");
  const form = h("form", { class: "pm-compose" }, box, h("div", { class: "bx-hstack" }, send,
    h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: () => { PMAI.chat = []; draw(); } }, "limpar"),
    h("span", { class: "bx-small bx-muted" }, "Enter envia · Shift+Enter quebra linha")));
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = box.value.trim();
    if (!text) return;
    PMAI.chat.push({ role: "user", content: text });
    box.value = ""; send.disabled = true;
    const slot = { role: "assistant", content: "", streaming: true };
    PMAI.chat.push(slot);
    draw();
    const msgs = PMAI.chat.slice(0, -1).slice(-20).map(({ role, content }) => ({ role, content }));
    let pending = false;
    const onDelta = (d) => { slot.content += d; if (!pending) { pending = true; requestAnimationFrame(() => { pending = false; draw(); }); } };
    try {
      const out = await pmAiStream(PMAI.pid, msgs, onDelta);
      slot.streaming = false; slot.via = out.via; slot.ms = out.latency_ms; slot.tools = out.tools_used;
      if (typeof out.content === "string" && out.content) slot.content = out.content;
      if (!slot.content) slot.content = "(sem resposta)";
    } catch (err) { slot.content = `Erro: ${err.message}`; slot.streaming = false; }
    send.disabled = false; draw(); box.focus();
  });
  const chat = pmaiCard("Conversar com a IA", log, form);

  // API
  const keyForm = h("form", { class: "bx-hstack" });
  const keyName = h("input", { class: "bx-input", placeholder: "nome da chave (ex.: site da loja)", maxlength: 60 });
  keyForm.append(keyName, h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Criar chave"));
  keyForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { PMAI.newKey = await post(`/os/ai/${PMAI.pid}/keys`, { name: keyName.value.trim() || "chave" }); pmAiReload(); }
    catch (err) { toast(err.message, true); }
  });
  const keyList = v.keys.length ? h("div", { class: "pm-rows" }, v.keys.map((k) => h("div", { class: "pm-row" },
    h("b", {}, k.name), h("code", {}, `${k.prefix}…`), h("span", { class: "bx-small bx-muted" }, new Date(k.created_at * 1000).toLocaleDateString("pt-BR")),
    k.active ? h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: async () => {
      if (!confirm(`Revogar a chave "${k.name}"? Quem usa para de funcionar na hora.`)) return;
      try { await post(`/os/ai/${PMAI.pid}/keys/${k.id}/revoke`, {}); pmAiReload(); } catch (err) { toast(err.message, true); }
    } }, "revogar") : h("span", { class: "bx-tag" }, "revogada")))) : h("p", { class: "bx-small bx-muted" }, "Nenhuma chave ainda.");
  const fresh = PMAI.newKey ? h("div", { class: "pm-claim" }, h("div", { class: "bx-eyebrow" }, "Chave nova · aparece só agora"),
    h("code", { class: "pm-claim__code" }, PMAI.newKey.key), h("p", { class: "bx-small bx-muted" }, "Guarde num cofre. Ela não aparece de novo; se perder, revogue e crie outra.")) : null;
  const key = PMAI.newKey ? PMAI.newKey.key : "aik_SUA_CHAVE";
  const docsToggle = h("button", { class: `bx-btn bx-btn--sm ${v.docs_public ? "bx-btn--ghost" : ""}`, type: "button", onclick: async () => {
    try { await post(`/os/ai/${PMAI.pid}/docs`, { public: !v.docs_public }); pmAiReload(); } catch (err) { toast(err.message, true); }
  } }, v.docs_public ? "Despublicar documentação" : "Publicar documentação e status");
  const api_ = pmaiCard("API REST",
    h("p", { class: "bx-small bx-muted" }, "Endpoint de conversa compatível com OpenAI (troque só a base_url) e os endpoints do próprio app, todos com a chave da IA."),
    h("div", { class: "bx-field" }, h("label", {}, "Base URL"), pmaiCode(v.base_url)),
    fresh, keyList, keyForm,
    h("div", { class: "bx-field" }, h("label", {}, "Conversar (curl)"), pmaiCode(`curl ${v.base_url}/v1/chat/completions \\\n  -H "Authorization: Bearer ${key}" -H "Content-Type: application/json" \\\n  -d '{"messages":[{"role":"user","content":"Olá"}]}'`)),
    h("div", { class: "bx-field" }, h("label", {}, "Python (SDK da OpenAI)"), pmaiCode(`from openai import OpenAI\nc = OpenAI(base_url="${v.base_url}/v1", api_key="${key}")\nr = c.chat.completions.create(model="ia", messages=[{"role": "user", "content": "Olá"}])\nprint(r.choices[0].message.content)`)),
    v.app_paths.length ? h("div", { class: "bx-field" }, h("label", {}, "Endpoints do app (via /app)"),
      h("div", { class: "pm-rows" }, v.app_paths.map((p) => h("div", { class: "pm-row" }, h("code", {}, `${v.base_url}/app${p}`))))) : null,
    h("div", { class: "bx-hstack" }, docsToggle, v.docs_public ? h("a", { class: "bx-link bx-small", href: v.docs_url, target: "_blank", rel: "noopener" }, "abrir documentação pública →") : null,
      h("span", { class: "bx-small bx-muted" }, v.docs_public ? "Qualquer pessoa com o link vê a doc e o status (sem as chaves)." : "Fechada: só você vê.")));
  return [status, chat, api_];
}

// ------------------------------------------------------------------ Dados
function pmAiData(v) {
  const s = v.datasets_summary;
  const files = h("input", { type: "file", multiple: true, accept: ".jsonl,.json,.csv,.tsv,.txt,.md" });
  const weight = h("input", { class: "bx-input", type: "number", min: "0.1", max: "10", step: "0.1", value: "1" });
  const status = h("div", { class: "bx-small bx-muted" });
  const go = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Enviar arquivos");
  const form = h("form", { class: "pm-upform" }, h("label", { class: "bx-file" }, files, h("span", {}, "+ escolher arquivos (até 500 MB cada)")),
    h("div", { class: "bx-field pm-w" }, h("label", {}, "Peso"), weight), go, status);
  files.addEventListener("change", () => { form.querySelector(".bx-file span").textContent = files.files.length ? `${files.files.length} arquivo(s)` : "+ escolher arquivos (até 500 MB cada)"; });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!files.files.length) return;
    go.disabled = true;
    let ok = 0;
    for (const [i, f] of [...files.files].entries()) {
      status.textContent = `enviando ${i + 1}/${files.files.length}: ${f.name}`;
      const fd = new FormData();
      fd.append("file", f); fd.append("weight", weight.value || "1");
      try { await api(`/os/ai/${PMAI.pid}/datasets`, { method: "POST", body: fd }); ok++; }
      catch (err) { toast(`${f.name}: ${err.message}`, true); }
    }
    toast(`${ok} arquivo(s) adicionados.`);
    pmAiReload();
  });
  const rows = v.datasets.map((d) => {
    const w = h("input", { class: "bx-input pm-wsm", type: "number", min: "0", max: "10", step: "0.1", value: String(d.weight), "aria-label": `peso de ${d.name}` });
    w.addEventListener("change", async () => {
      try { await api(`/os/ai/${PMAI.pid}/datasets/${d.id}`, { method: "PATCH", headers: { "content-type": "application/json" }, body: JSON.stringify({ weight: +w.value }) }); toast("Peso salvo."); pmAiReload(); }
      catch (err) { toast(err.message, true); }
    });
    const on = h("input", { type: "checkbox", checked: d.enabled, "aria-label": `usar ${d.name}` });
    on.addEventListener("change", async () => {
      try { await api(`/os/ai/${PMAI.pid}/datasets/${d.id}`, { method: "PATCH", headers: { "content-type": "application/json" }, body: JSON.stringify({ enabled: on.checked }) }); pmAiReload(); }
      catch (err) { toast(err.message, true); }
    });
    const origin = h("div", { class: "bx-small" }, `${MKT_SRC[d.source || "upload"] || d.source}${d.part ? ` · ${d.part}` : ""}${d.rows_total ? ` · ${fmt(d.rows_imported)} de ${fmt(d.rows_total)} linhas` : ""} `,
      mktLicense({ license: d.license || "dados do dono", commercial: d.commercial === undefined ? true : d.commercial }));
    return h("tr", {}, h("td", {}, on), h("td", {}, h("b", {}, d.url ? h("a", { class: "bx-link", href: d.url, target: "_blank", rel: "noopener" }, d.name) : d.name),
      h("div", { class: "bx-small bx-muted" }, `${d.format} · ${fmt(d.bytes / 1024, 0)} KB · sha256 ${d.sha256.slice(0, 10)}…`), origin),
      h("td", { class: "pm-num" }, fmt(d.pairs)), h("td", { class: "pm-num" }, fmt(d.chunks)), h("td", {}, w),
      h("td", {}, h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: async () => {
        if (!confirm(`Remover ${d.name}?`)) return;
        try { await api(`/os/ai/${PMAI.pid}/datasets/${d.id}`, { method: "DELETE" }); pmAiReload(); } catch (err) { toast(err.message, true); }
      } }, "remover")));
  });
  const table = v.datasets.length ? h("table", { class: "pm-table" }, h("thead", {}, h("tr", {}, h("th", {}, "usar"), h("th", {}, "arquivo"), h("th", { class: "pm-num" }, "pares"), h("th", { class: "pm-num" }, "trechos"), h("th", {}, "peso"), h("th", {}, ""))), h("tbody", {}, rows))
    : h("p", { class: "bx-small bx-muted" }, "Nenhum arquivo ainda.");
  const train = h("button", { class: "bx-btn bx-btn--sm", type: "button", disabled: !s.files, onclick: async () => {
    train.disabled = true;
    try {
      await post("/os/forja/jobs", { pipeline_id: PMAI.pid, n: Math.min(400, Math.max(24, s.weighted_pairs)) });
      if (PM.refs && PM.pid === PMAI.pid) { PM.tab = "forja"; pmTabs(); }
      else { toast("Forja começou. Acompanhe na sessão ao vivo."); location.hash = `#/polimata/${PMAI.pid}`; }
    }
    catch (err) { toast(err.message, true); train.disabled = false; }
  } }, "Ensinar a IA com estes dados (Forja)");
  return [
    pmaiCard("Dados de treino", h("p", { class: "bx-small bx-muted" }, "Envie em massa: pares pergunta → resposta (.jsonl, .json, .csv) entram direto no treino; texto (.txt, .md, ou coluna text) vira conhecimento — o professor cria perguntas que o trecho responde e responde com base nele. O peso multiplica a presença de cada arquivo: 2 conta em dobro, 0,5 pela metade. Dados pessoais (e-mail, telefone, CPF) são removidos antes de treinar."),
      form),
    mktPanel(v),
    pmaiCard(null, h("div", { class: "pm-kpis" },
      h("div", {}, h("div", { class: "bx-numbers__n" }, fmt(s.files)), h("span", { class: "bx-small bx-muted" }, "arquivos em uso")),
      h("div", {}, h("div", { class: "bx-numbers__n" }, fmt(s.weighted_pairs)), h("span", { class: "bx-small bx-muted" }, `pares com peso (${fmt(s.pairs)} sem peso)`)),
      h("div", {}, h("div", { class: "bx-numbers__n" }, fmt(s.weighted_chunks)), h("span", { class: "bx-small bx-muted" }, `trechos com peso (${fmt(s.chunks)} sem peso)`))),
    table, h("div", { class: "bx-hstack" }, train, h("span", { class: "bx-small bx-muted" }, "A Forja usa até 1.500 pares e 80 trechos por rodada, sorteados pelo peso."))),
    pmaiCard("Formatos aceitos", pmaiCode('{"prompt": "Qual o prazo de troca?", "response": "30 dias com nota."}\n{"messages": [{"role": "user", "content": "…"}, {"role": "assistant", "content": "…"}]}\n{"text": "Manual da loja: …"}\n\npergunta,resposta\nTem estacionamento?,Sim, gratuito')),
  ];
}

// ------------------------------------------------------------------ Integrações
const PMAI_CH = {
  whatsapp: { fields: [["phone_number_id", "Phone number ID", false], ["access_token", "Access token (permanente)", true], ["app_secret", "App secret (assinatura)", true]],
    help: "Meta for Developers → seu app → WhatsApp → Configuração: cole a URL do webhook e o token de verificação abaixo e assine o campo messages." },
  telegram: { fields: [["bot_token", "Token do bot (@BotFather)", true]], help: "Crie o bot no @BotFather, cole o token e ligue: o webhook é registrado sozinho." },
  slack: { fields: [["bot_token", "Bot token (xoxb-…)", true], ["signing_secret", "Signing secret", true]],
    help: "api.slack.com/apps → Event Subscriptions: cole a URL do webhook e assine app_mention e message.im. Escopos: chat:write, app_mentions:read, im:history." },
  email: { fields: [["imap_host", "Servidor IMAP", false], ["imap_port", "Porta IMAP (993)", false], ["smtp_host", "Servidor SMTP", false], ["smtp_port", "Porta SMTP (465)", false],
    ["username", "Usuário", false], ["password", "Senha de app", true], ["from_address", "Responder como", false]],
    help: "Lê a caixa de entrada a cada minuto (só mensagens não lidas) e responde no mesmo fio. Use uma senha de app, não a senha principal." },
  webhook: { fields: [], help: "POST com {\"text\": \"…\", \"session\": \"cliente-1\"} e o cabeçalho X-Hook-Secret. A resposta volta no mesmo pedido: serve para Zapier, n8n, Make, CRM ou o seu backend." },
};

function pmAiChannels(v) {
  const out = [pmaiCard(null, h("p", { class: "bx-small bx-muted" }, "Plugue a IA onde as pessoas já estão. Cada canal verifica a origem (assinatura da Meta e do Slack, segredo do Telegram e do webhook) e mantém uma memória curta por conversa. Tokens e senhas ficam no servidor e nunca voltam para a tela."))];
  for (const [ch, meta] of Object.entries(PMAI_CH)) {
    const c = v.integrations[ch];
    const inputs = {};
    const fields = meta.fields.map(([k, label, secret]) => {
      const have = secret ? c.secrets[k] : c.config[k];
      inputs[k] = h("input", { class: "bx-input", type: secret ? "password" : "text", autocomplete: "off",
        placeholder: secret ? (have ? "configurado (deixe vazio para manter)" : "") : "", value: secret ? "" : (c.config[k] || "") });
      return h("div", { class: "bx-field" }, h("label", {}, label), inputs[k]);
    });
    const save = (enabled) => async () => {
      const config = {};
      for (const [k, el] of Object.entries(inputs)) if (el.value.trim()) config[k] = el.value.trim();
      try {
        const r = await api(`/os/ai/${PMAI.pid}/integrations/${ch}`, { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ enabled, config }) });
        PMAI.hook[ch] = r;
        if (r.setup && !r.setup.ok) toast(`Telegram recusou o webhook: ${r.setup.detail || "?"}`, true);
        else toast(enabled ? `${c.label} ligado.` : "Salvo.");
        pmAiReload();
      } catch (err) { toast(err.message, true); }
    };
    for (const el of Object.values(inputs)) el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); save(true)(); }
    });
    const url = `${v.hook_base}/hooks/${v.root}/${ch}`;
    const extra = [];
    if (ch !== "email") extra.push(h("div", { class: "bx-field" }, h("label", {}, "URL do webhook"), pmaiCode(url)));
    if (ch === "whatsapp" && c.verify_token) extra.push(h("div", { class: "bx-field" }, h("label", {}, "Token de verificação"), pmaiCode(c.verify_token)));
    if (ch === "webhook" && PMAI.hook.webhook && PMAI.hook.webhook.hook_secret) extra.push(h("div", { class: "pm-claim" },
      h("div", { class: "bx-eyebrow" }, "X-Hook-Secret · aparece só agora"), h("code", { class: "pm-claim__code" }, PMAI.hook.webhook.hook_secret),
      pmaiCode(`curl -X POST ${url} -H "X-Hook-Secret: ${PMAI.hook.webhook.hook_secret}" \\\n  -H "Content-Type: application/json" -d '{"text":"Olá","session":"cliente-1"}'`)));
    const test = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: async () => {
      test.disabled = true;
      try { const r = await post(`/os/ai/${PMAI.pid}/integrations/${ch}/test`, {}); toast(`${r.ok ? "Funcionando" : "Falhou"}: ${r.detail || ""}`, !r.ok); }
      catch (err) { toast(err.message, true); }
      test.disabled = false;
    } }, "testar conexão");
    const head = h("div", { class: "bx-hstack pm-between" }, h("b", {}, c.label),
      h("span", { class: "bx-hstack" }, pmaiTag(c.enabled ? (c.last_error ? "com erro" : "operacional") : "desligado"),
        c.events ? h("span", { class: "bx-small bx-muted" }, `${fmt(c.events)} mensagens`) : null));
    out.push(pmaiCard(null, head, h("p", { class: "bx-small bx-muted" }, meta.help),
      c.last_error ? h("p", { class: "bx-small pm-proof__bad" }, `último erro: ${c.last_error}`) : null,
      fields.length ? h("div", { class: "pm-grid2" }, fields) : null, ...extra,
      h("div", { class: "bx-hstack" },
        c.enabled ? h("button", { class: "bx-btn bx-btn--sm", type: "button", onclick: save(true) }, "Salvar")
          : h("button", { class: "bx-btn bx-btn--sm", type: "button", onclick: save(true) }, "Ligar"),
        c.enabled ? h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: save(false) }, "Desligar") : null,
        c.enabled || Object.values(c.secrets).some(Boolean) ? test : null,
        Object.values(c.secrets).some(Boolean) || c.enabled ? h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", type: "button", onclick: async () => {
          if (!confirm(`Remover ${c.label} e apagar os tokens salvos?`)) return;
          try { await api(`/os/ai/${PMAI.pid}/integrations/${ch}`, { method: "DELETE" }); delete PMAI.hook[ch]; pmAiReload(); } catch (err) { toast(err.message, true); }
        } }, "remover") : null)));
  }
  out.push(pmAiTools(v));
  return out;
}

function pmAiTools(v) {
  const name = h("input", { class: "bx-input", placeholder: "consultar_pedido", maxlength: 40 });
  const desc = h("input", { class: "bx-input", placeholder: "Busca o status de um pedido pelo número", maxlength: 500 });
  const method = h("select", { class: "bx-select" }, ["GET", "POST", "PUT", "PATCH", "DELETE"].map((m) => h("option", {}, m)));
  const url = h("input", { class: "bx-input", placeholder: "https://api.sualoja.com/pedidos/{numero}" });
  const args = h("input", { class: "bx-input", placeholder: '{"numero": "número do pedido"}' });
  const headers = h("input", { class: "bx-input", type: "password", autocomplete: "off", placeholder: '{"Authorization": "Bearer …"} (opcional, fica no servidor)' });
  const form = h("form", { class: "bx-stack-v" }, h("div", { class: "pm-grid2" },
    h("div", { class: "bx-field" }, h("label", {}, "Nome"), name), h("div", { class: "bx-field" }, h("label", {}, "Método"), method),
    h("div", { class: "bx-field" }, h("label", {}, "O que faz"), desc), h("div", { class: "bx-field" }, h("label", {}, "URL ({arg} no caminho)"), url),
    h("div", { class: "bx-field" }, h("label", {}, "Argumentos (JSON: nome → descrição)"), args), h("div", { class: "bx-field" }, h("label", {}, "Cabeçalhos secretos (JSON)"), headers)),
  h("div", {}, h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Salvar ferramenta")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    let a = {}, hs = null;
    try { a = args.value.trim() ? JSON.parse(args.value) : {}; hs = headers.value.trim() ? JSON.parse(headers.value) : null; }
    catch (_) { toast("Argumentos e cabeçalhos precisam ser JSON.", true); return; }
    try {
      await api(`/os/ai/${PMAI.pid}/tools/${encodeURIComponent(name.value.trim())}`, { method: "PUT", headers: { "content-type": "application/json" },
        body: JSON.stringify({ description: desc.value.trim(), method: method.value, url: url.value.trim(), args: a, headers_secret: hs }) });
      toast("Ferramenta salva."); pmAiReload();
    } catch (err) { toast(err.message, true); }
  });
  const list = v.tools.length ? h("div", { class: "pm-rows" }, v.tools.map((t) => h("div", { class: "pm-row" },
    h("b", {}, t.name), h("span", { class: "bx-tag" }, t.method), h("code", {}, t.url), h("span", { class: "bx-small bx-muted" }, t.description),
    t.has_secret_headers ? h("span", { class: "bx-tag" }, "cabeçalho secreto") : null,
    h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: async () => {
      try { await api(`/os/ai/${PMAI.pid}/tools/${t.name}`, { method: "DELETE" }); pmAiReload(); } catch (err) { toast(err.message, true); }
    } }, "remover")))) : h("p", { class: "bx-small bx-muted" }, "Nenhuma ferramenta ainda.");
  return pmaiCard("Ferramentas (APIs que a IA pode chamar)",
    h("p", { class: "bx-small bx-muted" }, "A IA decide quando chamar: consultar pedido, estoque, agenda, CRM… Só endereços públicos (a rede interna do servidor é bloqueada). Teste na aba Usar."),
    list, form);
}
