"use strict";
// Polímata Studio no console do Binary AI OS: você pede, o time constrói ao vivo.
// Usa h(), api(), post(), toast() e o roteador de app.js. Texto da API só por textContent.

const PM_SUGGEST = [
  'Um app de agendamento para barbearia chamado "Navalha" em azul',
  'Uma lista de tarefas chamada "Foco" com tema escuro',
  'Um cardápio de hamburgueria chamado "Brasa" em laranja, com preços e FAQ',
  'Uma página para minha consultoria chamada "Norte" com depoimentos e contato',
];
const PM_WHO = { polimata: "Polímata", arquiteto: "Arquiteto", designer: "Designer", dev: "Dev", qa: "QA", user: "Você" };
const PM = { sid: null, root: null, ws: null, data: null, tab: "preview", file: "index.html", device: "desktop",
  version: null, buffers: {}, writing: null, refs: {} };

const pmTime = (iso) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

// ------------------------------------------------------------------ início
VIEWS.polimata = async () => {
  pmClose();
  const list = await api("/os/studio");
  const box = h("textarea", { class: "bx-textarea", id: "pm-prompt", maxlength: 4000,
    placeholder: "Descreva o app. Ex.: um app de agendamento para barbearia, em azul, com preços." });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Construir");
  const form = h("form", { class: "pm-start__box bx-stack-v" }, box,
    h("div", { class: "bx-hstack" }, go, h("span", { class: "bx-small bx-muted" }, "Ctrl+Enter envia")),
    h("div", { class: "pm-chips" }, PM_SUGGEST.map((s) => h("button", { class: "pm-chip", type: "button", onclick: () => { box.value = s; box.focus(); } }, s))));
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) form.requestSubmit(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!box.value.trim()) return;
    go.disabled = true;
    try {
      const p = await post("/os/studio", { prompt: box.value.trim() });
      location.hash = `#/polimata/${p.id}`;
    } catch (err) { toast(err.message, true); go.disabled = false; }
  });
  const mode = list.mode === "modelo"
    ? `Time ligado a ${list.brain}. Se o modelo não responder, o time usa o modo demonstração e avisa na conversa.`
    : "Sem modelo configurado: o time trabalha no modo demonstração (tipo de app, nome, cores, tema e seções).";
  setTimeout(() => box.focus(), 30);
  return [
    h("section", { class: "bx-deep pm-start" }, h("div", { class: "bx-wrap" },
      h("div", { class: "bx-hstack" }, h("span", { class: "bx-badge" }, "POLÍMATA"), h("span", { class: "bx-small bx-muted" }, mode)),
      h("h1", { class: "bx-display bx-mt-5" }, "O que vamos construir?"),
      h("p", { class: "bx-prose bx-mt-4" }, "Escreva o pedido e acompanhe o time trabalhando: o Arquiteto planeja, o Designer e o Dev escrevem os arquivos na sua frente, o QA roda as provas e a prévia atualiza a cada versão. Depois é só seguir conversando."),
      form)),
    section("bx-section",
      pagehead("Projetos", "Cada pedido vira uma versão. Volte a qualquer uma, publique quando o QA aprovar.",
        [h("button", { class: "bx-btn bx-btn--ghost", type: "button", onclick: () => openIdea() }, "Pipeline completo com aprovação")]),
      list.projects.length
        ? h("div", { class: "bx-list" }, list.projects.map((p) => h("div", { class: "bx-item bx-item--click", onclick: () => (location.hash = `#/polimata/${p.id}`) },
          h("div", {}, h("div", { class: "bx-item__title" }, p.title), h("div", { class: "bx-item__sub" }, `${p.id} · modo ${p.mode}`)),
          h("div", { class: "bx-small bx-muted" }, `${p.versions} versão(ões) · ${when(p.updated_at)}`),
          p.running ? h("span", { class: "bx-tag bx-tag--wait" }, "construindo") : p.published ? h("span", { class: "bx-tag bx-tag--ok" }, "publicado") : h("span", { class: "bx-tag" }, "rascunho"),
          h("span", { class: "bx-small" }, "Abrir →"))))
        : h("p", { class: "bx-muted" }, "Nenhum projeto ainda. Comece pelo pedido acima.")),
  ];
};

// ------------------------------------------------------------------ projeto
VIEWS.polimataProject = async (sid) => {
  if (PM.sid === sid && PM.root) return PM.root; // re-render do console não derruba a sessão ao vivo
  pmClose();
  const data = await api(`/os/studio/${sid}`);
  Object.assign(PM, { sid, data, buffers: {}, writing: null, version: null, tab: "preview", file: "index.html" });
  if (data.versions.length) PM.buffers = await api(`/os/studio/${sid}/files`);
  PM.root = pmBuild();
  pmRenderAll();
  pmConnect();
  return PM.root;
};

function pmClose() {
  if (PM.ws) { PM.ws.onclose = null; PM.ws.close(); }
  Object.assign(PM, { ws: null, sid: null, root: null });
}

function pmBuild() {
  const r = PM.refs;
  r.title = h("h1", {}, PM.data.title);
  r.mode = h("span", { class: "bx-tag" }, `modo ${PM.data.mode}`);
  r.team = h("div", { class: "pm-team" }, PM.data.team.map((m) => {
    const card = h("div", { class: "pm-agent", title: m.does },
      h("div", { class: "pm-agent__top" }, h("span", { class: "bx-dot" }), m.name),
      h("div", { class: "pm-agent__act" }, m.does));
    r[`agent_${m.id}`] = card;
    return card;
  }));
  r.chat = h("div", { class: "pm-chat", "aria-live": "polite" });
  r.typing = h("div", { class: "pm-typing", hidden: true }, h("span", { class: "bx-dot" }), h("span", {}, "o time está trabalhando…"));
  r.input = h("textarea", { class: "bx-textarea", maxlength: 4000, placeholder: "Peça uma mudança. Ex.: muda para roxo e adiciona depoimentos" });
  r.send = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Enviar");
  const form = h("form", { class: "pm-compose" }, r.input, h("div", { class: "bx-hstack" }, r.send, h("span", { class: "bx-small bx-muted" }, "Ctrl+Enter envia")));
  r.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) form.requestSubmit(); });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = r.input.value.trim();
    if (!text || PM.data.running) return;
    PM.data.running = true;
    pmBusy();
    try {
      await post(`/os/studio/${PM.sid}/messages`, { prompt: text });
      r.input.value = "";
    } catch (err) { toast(err.message, true); PM.data.running = false; pmBusy(); }
  });

  // palco
  const tab = (id, label) => h("button", { class: "pm-tab", type: "button", role: "tab", "data-tab": id, onclick: () => { PM.tab = id; pmTabs(); } }, label);
  r.tabs = h("div", { class: "pm-tabs", role: "tablist" }, tab("preview", "Prévia"), tab("code", "Código"), tab("log", "Atividade"));
  r.versions = h("select", { class: "bx-select", "aria-label": "Versão" });
  r.versions.addEventListener("change", () => { PM.version = Number(r.versions.value); pmLoadVersion(); });
  r.device = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", type: "button", onclick: () => { PM.device = PM.device === "desktop" ? "mobile" : "desktop"; pmPreview(); } }, "Celular");
  r.open = h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", target: "_blank", rel: "noopener" }, "Abrir em nova aba");
  r.revert = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", type: "button", onclick: pmRevert }, "Voltar para esta");
  r.publish = h("button", { class: "bx-btn bx-btn--sm", type: "button", onclick: pmPublish }, "Publicar");
  r.pubLink = h("a", { class: "bx-small bx-link", target: "_blank", rel: "noopener" });
  const bar = h("div", { class: "pm-bar" }, r.tabs, h("span", { class: "pm-grow" }), r.versions, r.revert, r.device, r.open, r.pubLink, r.publish);

  r.frame = h("iframe", { title: "Prévia do app", sandbox: "allow-scripts allow-forms allow-modals", referrerpolicy: "no-referrer" });
  r.empty = h("div", { class: "pm-empty" }, "A prévia aparece aqui assim que o time terminar a primeira versão.");
  r.liveFile = h("span", {});
  r.livePre = h("pre", {});
  r.live = h("div", { class: "pm-live" }, h("div", { class: "pm-live__head" }, h("span", { class: "bx-dot" }), r.liveFile), r.livePre);
  r.preview = h("div", { class: "pm-pane pm-preview" }, r.empty, r.frame, r.live);
  r.files = h("div", { class: "pm-files", role: "tablist", "aria-label": "Arquivos" });
  r.src = h("pre", { class: "pm-src" });
  r.code = h("div", { class: "pm-pane pm-code" }, r.files, r.src);
  r.log = h("div", { class: "pm-pane pm-log" });
  const stage = h("div", { class: "pm-stage" }, bar, h("div", { class: "pm-body" }, r.preview, r.code, r.log));

  const side = h("div", { class: "pm-side" },
    h("div", { class: "pm-head" }, r.title, h("a", { class: "bx-small bx-link", href: "#/polimata" }, "← projetos")),
    h("div", { class: "bx-hstack" }, r.mode, h("span", { class: "bx-small bx-muted" }, PM.sid)),
    r.team, r.chat, r.typing, form);
  return h("div", { class: "pm-wrap" }, h("div", { class: "pm-ws" }, side, stage));
}

// ------------------------------------------------------------------ desenho
function pmRenderAll() {
  const r = PM.refs;
  r.chat.replaceChildren(...PM.data.messages.map(pmMsg));
  r.log.replaceChildren(...PM.data.events.filter((e) => e.type !== "file_chunk").map(pmEv).filter(Boolean).reverse());
  const last = {};
  for (const e of PM.data.events) if (e.type === "agent") last[e.role] = e;
  for (const m of PM.data.team) pmAgent(last[m.id] || { role: m.id, state: "idle" });
  pmVersions();
  pmTabs();
  pmBusy();
  pmPublished();
  r.chat.scrollTop = r.chat.scrollHeight;
}

function pmMsg(m) {
  const kids = [h("div", { class: "pm-msg__who" }, PM_WHO[m.role] || m.role, m.version ? h("span", { class: "bx-tag bx-tag--ok" }, `v${m.version}`) : null), m.text];
  return h("div", { class: `pm-msg pm-msg--${m.role}${m.ok === false ? " pm-msg--bad" : ""}` }, ...kids);
}

function pmEv(e) {
  let who = PM_WHO[e.role || e.by] || "Polímata", text;
  switch (e.type) {
    case "agent": if (e.state === "idle") return null; text = `${e.state === "working" ? "▸" : e.state === "error" ? "✕" : "✓"} ${e.action || e.state}`; break;
    case "plan": who = "Arquiteto"; text = "Plano: " + e.steps.join(" · "); break;
    case "file_start": text = `começou a escrever ${e.path}`; break;
    case "file_done": text = `terminou ${e.path} (${(e.bytes / 1000).toFixed(1)} KB)`; break;
    case "check": who = "QA"; text = `${e.ok ? "✓" : "✕"} ${e.name} · ${e.detail}`; break;
    case "version": text = `versão ${e.version.n} salva · provas ${e.version.checks || "—"}`; break;
    case "published": text = e.published ? `publicou a versão ${e.published.version}` : "tirou do ar"; break;
    case "message": who = PM_WHO[e.message.role]; text = e.message.text; break;
    case "turn_started": text = "pedido recebido"; break;
    case "turn_done": text = `pedido concluído em ${e.seconds}s`; break;
    default: return null;
  }
  return h("div", { class: "pm-ev" }, h("span", { class: "pm-ev__t" }, pmTime(e.ts)), h("span", { class: "pm-ev__who" }, who), h("span", {}, text));
}

function pmAgent(e) {
  const card = PM.refs[`agent_${e.role}`];
  if (!card) return;
  card.className = `pm-agent pm-agent--${e.state}`;
  const m = PM.data.team.find((x) => x.id === e.role);
  card.querySelector(".pm-agent__act").textContent = e.state === "idle" ? m.does : (e.action || e.state);
}

function pmBusy() {
  const r = PM.refs;
  r.typing.hidden = !PM.data.running;
  r.send.disabled = !!PM.data.running;
  r.publish.disabled = !!PM.data.running || !PM.data.versions.length;
  r.revert.disabled = !!PM.data.running;
}

function pmTabs() {
  const r = PM.refs;
  r.tabs.querySelectorAll(".pm-tab").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === PM.tab)));
  for (const [id, pane] of [["preview", r.preview], ["code", r.code], ["log", r.log]]) pane.classList.toggle("pm-pane--on", id === PM.tab);
  r.device.hidden = PM.tab !== "preview";
  if (PM.tab === "preview") pmPreview();
  if (PM.tab === "code") pmCode();
}

function pmCurrent() { return PM.version ?? (PM.data.versions.length ? PM.data.versions[PM.data.versions.length - 1].n : null); }

function pmVersions() {
  const r = PM.refs, vs = PM.data.versions;
  r.versions.hidden = !vs.length;
  r.versions.replaceChildren(...[...vs].reverse().map((v) => h("option", { value: v.n }, `v${v.n} · ${v.prompt.slice(0, 40)}`)));
  if (vs.length) r.versions.value = String(pmCurrent());
  const latest = vs.length ? vs[vs.length - 1].n : null;
  r.revert.hidden = PM.version === null || PM.version === latest;
}

function pmPreview() {
  const r = PM.refs, n = pmCurrent();
  r.preview.classList.toggle("pm-preview--mobile", PM.device === "mobile");
  r.device.textContent = PM.device === "mobile" ? "Desktop" : "Celular";
  r.empty.hidden = n !== null;
  r.frame.hidden = n === null;
  r.open.hidden = n === null;
  if (n === null) return;
  const url = `/os/studio/${PM.sid}/preview/${PM.data.preview_token}/${n}/`;
  r.open.href = url;
  if (r.frame.dataset.src !== url) { r.frame.dataset.src = url; r.frame.src = url; }
}

function pmCode() {
  const r = PM.refs, names = Object.keys(PM.buffers).sort((a, b) => (a === "index.html" ? -1 : b === "index.html" ? 1 : a.localeCompare(b)));
  if (!names.includes(PM.file) && names.length) PM.file = names[0];
  r.files.replaceChildren(...names.map((n) => h("button", {
    class: `pm-file${PM.writing === n ? " pm-file--writing" : ""}`, type: "button", role: "tab", "aria-selected": String(n === PM.file),
    onclick: () => { PM.file = n; pmCode(); } }, h("span", { class: "bx-dot" }), n)));
  r.src.textContent = PM.buffers[PM.file] ?? "Nenhum arquivo ainda.";
  if (PM.writing === PM.file) r.src.scrollTop = r.src.scrollHeight;
}

function pmPublished() {
  const r = PM.refs, pub = PM.data.published;
  r.pubLink.hidden = !pub;
  if (pub) { r.pubLink.href = `/os/pub/${pub.token}/`; r.pubLink.textContent = `no ar: v${pub.version}`; }
  r.publish.textContent = pub ? "Publicar de novo" : "Publicar";
}

async function pmLoadVersion() {
  PM.buffers = await api(`/os/studio/${PM.sid}/files?version=${pmCurrent()}`);
  pmVersions();
  pmTabs();
}

async function pmRevert() {
  try { await post(`/os/studio/${PM.sid}/revert`, { version: PM.version }); PM.version = null; }
  catch (err) { toast(err.message, true); }
}

async function pmPublish() {
  try {
    const pub = await post(`/os/studio/${PM.sid}/publish`, { version: pmCurrent() });
    PM.data.published = pub;
    pmPublished();
    toast(`Versão ${pub.version} no ar.`);
  } catch (err) { toast(err.message, true); }
}

// ------------------------------------------------------------------ ao vivo
function pmConnect() {
  const sid = PM.sid;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/os/studio/${sid}/stream?key=${encodeURIComponent(KEY)}`);
  PM.ws = ws;
  ws.onmessage = (m) => { if (PM.sid === sid) pmEvent(JSON.parse(m.data)); };
  ws.onclose = () => setTimeout(async () => {
    if (PM.sid !== sid || PM.ws !== ws) return;
    PM.data = await api(`/os/studio/${sid}`); // recupera o que passou enquanto caiu
    pmRenderAll();
    pmConnect();
  }, 2000);
}

function pmEvent(e) {
  const r = PM.refs;
  if (e.type !== "file_chunk") {
    PM.data.events.push(e);
    const row = pmEv(e);
    if (row) r.log.prepend(row);
  }
  switch (e.type) {
    case "turn_started":
      PM.data.running = true; PM.version = null; pmBusy();
      break;
    case "agent":
      pmAgent(e);
      break;
    case "message":
      PM.data.messages.push(e.message);
      r.chat.append(pmMsg(e.message));
      r.chat.scrollTop = r.chat.scrollHeight;
      break;
    case "plan": {
      const card = h("div", { class: "pm-msg pm-msg--polimata" }, h("div", { class: "pm-msg__who" }, "Arquiteto · plano"),
        h("ol", { class: "pm-plan" }, e.steps.map((s) => h("li", {}, s))));
      r.chat.append(card);
      r.chat.scrollTop = r.chat.scrollHeight;
      break;
    }
    case "file_start":
      PM.writing = e.path; PM.buffers[e.path] = ""; PM.file = e.path;
      r.liveFile.textContent = `${PM_WHO[e.by] || "Dev"} escrevendo ${e.path}`;
      r.livePre.textContent = "";
      r.live.classList.add("pm-live--on");
      if (PM.tab === "code") pmCode();
      break;
    case "file_chunk":
      PM.buffers[e.path] = (PM.buffers[e.path] || "") + e.text;
      if (PM.tab === "code" && PM.file === e.path) { r.src.textContent = PM.buffers[e.path]; r.src.scrollTop = r.src.scrollHeight; }
      r.livePre.textContent = PM.buffers[e.path].split("\n").slice(-10).join("\n");
      break;
    case "file_done":
      PM.writing = null;
      if (PM.tab === "code") pmCode();
      break;
    case "version":
      PM.data.versions.push(e.version);
      PM.version = null;
      r.live.classList.remove("pm-live--on");
      pmLoadVersion();
      break;
    case "published":
      PM.data.published = e.published; pmPublished();
      break;
    case "turn_done":
      PM.data.running = false; PM.writing = null;
      r.live.classList.remove("pm-live--on");
      pmBusy();
      break;
    default:
  }
}

// ------------------------------------------------------------------ rotas
ROUTES.unshift([/^#\/polimata\/(st_[a-f0-9]+)$/, "polimataProject", "#/polimata"], [/^#\/polimata$/, "polimata", "#/polimata"]);
window.addEventListener("hashchange", () => { if (!location.hash.startsWith("#/polimata/")) pmClose(); });
