"use strict";
// Binary AI OS — painel. Sem dependências externas; todo texto do usuário vai por textContent.

const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};

const STEPS = [
  { n: 1, label: "Ideia", sub: "você descreve", stages: ["IDEA", "SPEC"],
    p: "O CAIO transforma a ideia em spec.md com critério de aceite mensurável e pergunta o que falta." },
  { n: 2, label: "App base", sub: "escolhe a referência", stages: ["BLUEPRINT"],
    p: "Um dos 12 apps de referência é escolhido por modalidade, hardware e licença, e copiado para um workspace isolado." },
  { n: 3, label: "Montagem", sub: "modelos, dados e telas", stages: ["PLAN", "BUILD"],
    p: "plan.md e tasks.md guiam os papéis: dados, recipe do especialista na Forja e telas com os tokens de design." },
  { n: 4, label: "Provas", sub: "qualidade e segurança", stages: ["EVALS", "APPROVAL"],
    p: "Testes, eval da tarefa, segurança e custo. Só segue com tudo verde e aprovação humana." },
  { n: 5, label: "No ar", sub: "publicado e monitorado", stages: ["LIVE", "MONITOR"],
    p: "Deploy canário, promoção por métricas e rollback automático." },
];
const stepOf = (stage) => (STEPS.find((s) => s.stages.includes(stage)) || {}).n;
const STAGE_PT = {
  IDEA: "ideia", SPEC: "spec", BLUEPRINT: "app base", PLAN: "plano", BUILD: "montagem", EVALS: "provas",
  APPROVAL: "aguardando aprovação", LIVE: "no ar (canário)", MONITOR: "no ar", FAILED: "falhou",
  ROLLED_BACK: "revertido", KILLED: "interrompido",
};

const ICONS = {
  play: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9l5 3-5 3z"/>',
  wave: '<path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4"/>',
  bars: '<path d="M5 19V13M10 19V9M15 19V11M20 19V6M3 19h18"/>',
  graph: '<circle cx="6" cy="6" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="12" cy="18" r="2"/><path d="M7.5 7.5l3.5 8.5M16.5 7.5l-3.5 8.5"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M4 18l6-5 4 3 3-2 3 3"/>',
  tag: '<path d="M3 12V4h8l10 10-8 8z"/><circle cx="7.5" cy="8" r="1.3"/>',
  doc: '<path d="M6 3h9l4 4v14H6z"/><path d="M9 11h7M9 15h7M9 7h4"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  route: '<circle cx="5" cy="12" r="2"/><path d="M7 12h5M12 12l6-6M12 12l6 6M12 12h7"/>',
  eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  stack: '<rect x="4" y="4" width="16" height="5" rx="1"/><rect x="4" y="11" width="16" height="5" rx="1"/><path d="M7 20h10"/>',
  llm: '<rect x="3" y="6" width="18" height="12" rx="3"/><path d="M7 10v4h2M11 10v4h2M15 14v-4l1.5 2 1.5-2v4"/>',
};

let KEY = sessionStorage.getItem("baios_key") || "";
let STATE = { pipelines: [], selected: null };
let ws = null;

function toast(msg, err) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (err ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.className = "toast"), 4200);
}

async function api(path, opts = {}) {
  const headers = Object.assign({ "x-api-key": KEY }, opts.headers || {});
  const r = await fetch(path, Object.assign({}, opts, { headers }));
  if (!r.ok) {
    let detail = r.statusText;
    try {
      const j = await r.json();
      detail = j.detail && j.detail.problems ? j.detail.problems.join("; ") : JSON.stringify(j.detail || j);
    } catch (_) { /* corpo não-JSON */ }
    const e = new Error(detail);
    e.status = r.status;
    throw e;
  }
  return r.json();
}
const post = (path, body) =>
  api(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body || {}) });

// ------------------------------------------------------------------ render
function renderRoles(roles) {
  const box = $("#roles");
  box.replaceChildren();
  const max = Math.max(...roles.map((r) => r.budget.tokens));
  roles.forEach((r, i) => {
    const d = el("div", "role" + (i % 2 ? " soft" : ""));
    const name = el("div", "name", r.label);
    name.append(el("span", "", `${(r.budget.tokens / 1000).toLocaleString("pt-BR")} mil tokens`));
    const bar = el("div", "bar");
    const fill = el("i");
    bar.append(fill);
    d.append(name, bar, el("div", "mission", r.mission));
    box.append(d);
    requestAnimationFrame(() => (fill.style.width = `${(100 * r.budget.tokens) / max}%`));
  });
}

function renderApps(bps) {
  const box = $("#apps");
  box.replaceChildren();
  let allowed = 0, isolated = 0, unverified = 0;
  bps.forEach((b) => {
    const a = el("div", "app");
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.innerHTML = ICONS[b.icon] || ICONS.stack; // ícones estáticos e confiáveis
    a.append(svg, el("div", "t", b.label), el("div", "d", b.description));
    const meta = el("div", "meta");
    meta.append(el("span", "tagl" + (b.hardware === "cpu" ? "" : " dark-tag"), b.hardware.toUpperCase()));
    meta.append(el("span", "tagl", `Fase ${b.phase}`));
    b.modalities.forEach((m) => meta.append(el("span", "tagl", m)));
    if (b.risk_flags.includes("consentimento_obrigatorio")) meta.append(el("span", "tagl warn", "consentimento"));
    a.append(meta);
    box.append(a);
    b.components.forEach((c) => {
      if (c.isolated_service) isolated++; else allowed++;
      if (c.verification !== "verified") unverified++;
    });
  });
  const mini = $("#lic-mini");
  mini.replaceChildren();
  [["Permitidas", allowed, ""], ["Serviço isolado", isolated, ""], ["A verificar", unverified, " dark-box"]].forEach(([k, v, c]) => {
    const b = el("div", "box" + c, k);
    b.append(el("b", "", String(v)));
    mini.append(b);
  });
}

function renderNumbers() {
  const box = $("#numbers");
  box.replaceChildren();
  STEPS.forEach((s) => {
    const n = STATE.pipelines.filter((p) => stepOf(p.stage) === s.n && !["FAILED", "ROLLED_BACK", "KILLED"].includes(p.stage)).length;
    const d = el("div");
    d.append(el("div", "n", String(s.n).padStart(2, "0")), el("h4", "", s.label), el("p", "", s.p));
    if (KEY) d.append(el("div", "live-count", n ? `${n} em andamento` : "—"));
    box.append(d);
  });
}

function stateClass(p) {
  if (["FAILED", "ROLLED_BACK", "KILLED"].includes(p.stage)) return "state bad";
  if (p.stage === "APPROVAL" || p.paused) return "state wait";
  return "state";
}

function renderPipelines() {
  const box = $("#plist");
  box.replaceChildren();
  if (!STATE.pipelines.length) {
    box.append(el("div", "empty", KEY ? "Nenhum pipeline ainda." : "Conecte com sua chave de API."));
  }
  STATE.pipelines.slice(0, 12).forEach((p) => {
    const it = el("div", "pitem" + (STATE.selected === p.id ? " sel" : ""));
    it.tabIndex = 0;
    it.append(el("div", "t", p.title));
    it.append(el("div", stateClass(p), p.paused ? "pausado" : STAGE_PT[p.stage]));
    it.append(el("div", "s", `${p.id} · ${p.idea.modality} · ${p.blueprint || "sem app base"}`));
    const pick = () => { STATE.selected = p.id; renderCurrent(); renderPipelines(); location.hash = "aplicacoes"; };
    it.addEventListener("click", pick);
    it.addEventListener("keydown", (e) => e.key === "Enter" && pick());
    box.append(it);
  });
  const live = STATE.pipelines.filter((p) => ["LIVE", "MONITOR"].includes(p.stage)).length;
  $("#stat-live").textContent = KEY ? String(live) : "—";
  $("#stat-sub").textContent = KEY ? `${STATE.pipelines.length} pipelines no total` : "Conecte com sua chave para ver dados reais.";
}

function renderCurrent() {
  const p = STATE.pipelines.find((x) => x.id === STATE.selected) || STATE.pipelines[0];
  const steps = $("#cur-steps");
  steps.replaceChildren();
  const cur = p ? stepOf(p.stage) : 0;
  STEPS.forEach((s) => {
    const cls = !p ? "" : p.stage === "MONITOR" || s.n < cur ? " done" : s.n === cur ? " now" : "";
    const d = el("div", "st" + cls);
    d.append(el("b", "", s.label), el("small", "", s.sub));
    steps.append(d);
  });
  const actions = $("#cur-actions");
  actions.replaceChildren();
  if (!p) {
    $("#cur-title").textContent = "Pipeline de construção";
    return;
  }
  $("#cur-title").textContent = p.title;
  $("#cur-desc").textContent = `${p.id} · estado ${p.stage}${p.paused ? " (pausado: " + p.paused_reason + ")" : ""}${p.failure_reason ? " · " + p.failure_reason : ""}`;
  const u = p.usage, b = p.budget;
  $("#cur-say").textContent = `Custo: US$ ${u.usd.toFixed(2)} de ${b.usd.toFixed(0)} · ${u.tokens.toLocaleString("pt-BR")} tokens · ${u.gpu_hours.toFixed(1)} GPU-h`;
  const pending = (p.approvals || []).filter((a) => a.status === "pending");
  const btn = (label, cls, fn) => {
    const x = el("button", "pill small " + cls, label);
    x.type = "button";
    x.addEventListener("click", async () => {
      x.disabled = true;
      try { await fn(); toast(`${label}: ok`); await refresh(); } catch (e) { toast(`${label}: ${e.message}`, true); x.disabled = false; }
    });
    actions.append(x);
  };
  pending.forEach((a) => {
    const what = a.kind === "deploy_live" ? "deploy" : "orçamento";
    btn(`Aprovar ${what}`, "", () => post(`/os/pipelines/${p.id}/approve`, { approval_id: a.id }));
    btn(`Rejeitar ${what}`, "ghost on-dark", () => post(`/os/pipelines/${p.id}/reject`, { approval_id: a.id, reason: "rejeitado no painel" }));
  });
  if (["LIVE", "MONITOR"].includes(p.stage))
    btn("Rollback", "ghost on-dark", () => post(`/os/pipelines/${p.id}/rollback`, { reason: "rollback manual pelo painel" }));
  if (!["FAILED", "ROLLED_BACK", "KILLED"].includes(p.stage))
    btn("Interromper", "ghost on-dark", () => post(`/os/pipelines/${p.id}/kill`, { reason: "kill pelo painel" }));
}

function renderEngine(engine) {
  const active = new Set();
  STATE.pipelines.forEach((p) => {
    const n = stepOf(p.stage);
    if (n === 3) active.add("data_training");
    if (n === 4) active.add("evals_safety");
    if (n === 5) active.add("live_production");
  });
  document.querySelectorAll(".stack").forEach((s) => {
    const id = s.dataset.layer;
    s.classList.toggle("active", active.has(id));
    const st = engine && engine.layers && engine.layers[id];
    s.querySelector(".tag i").textContent = st ? (st.connected ? "●" : "stub") : "";
  });
  if (engine)
    $("#strip").textContent = engine.connected
      ? "O motor (Forja) está conectado."
      : `O motor (Forja) ainda não está conectado: treino e eval rodam em modo stub, e nenhum resultado é simulado. Jobs registrados: ${engine.jobs}.`;
}

// ------------------------------------------------------------------ dados
async function refresh() {
  if (!KEY) { renderNumbers(); renderPipelines(); renderCurrent(); return; }
  try {
    const [roles, bps, pls, engine] = await Promise.all([
      api("/os/roles"), api("/os/blueprints"), api("/os/pipelines"), api("/os/engine"),
    ]);
    $("#conn").className = "dot on";
    $("#conn").title = "conectado";
    STATE.pipelines = pls;
    renderRoles(roles);
    renderApps(bps);
    renderPipelines();
    renderCurrent();
    renderNumbers();
    renderEngine(engine);
    try {
      const a = await api("/os/audit/verify");
      $("#audit-big").textContent = a.entries.toLocaleString("pt-BR");
      $("#audit-sub").textContent = a.ok ? "entradas encadeadas por hash · cadeia íntegra" : `cadeia ADULTERADA na entrada ${a.first_bad_seq}`;
    } catch (_) {
      $("#audit-big").textContent = "8";
      $("#audit-sub").textContent = "papéis registrados (audit log visível só para admin)";
    }
    connectStream();
  } catch (e) {
    $("#conn").className = "dot";
    toast(e.status === 401 ? "Chave de API inválida." : `Erro: ${e.message}`, true);
  }
}

function connectStream() {
  if (ws && ws.readyState <= 1) return;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/os/stream/*?key=${encodeURIComponent(KEY)}`);
  let t;
  ws.onmessage = () => { clearTimeout(t); t = setTimeout(refresh, 150); };
  ws.onclose = () => setTimeout(() => KEY && connectStream(), 3000);
}

// ------------------------------------------------------------------ eventos
$("#apikey").value = KEY;
$("#keyform").addEventListener("submit", (e) => {
  e.preventDefault();
  KEY = $("#apikey").value.trim();
  sessionStorage.setItem("baios_key", KEY);
  refresh();
});
$("#apikey").addEventListener("change", () => $("#keyform").requestSubmit());

$("#idea-file").addEventListener("change", (e) => {
  const f = e.target.files[0];
  $("#file-label").textContent = f ? f.name : "+ anexar mídia";
});

$("#ideaform").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!KEY) return toast("Informe a chave de API no topo.", true);
  const fd = new FormData();
  fd.append("text", $("#idea-text").value);
  const f = $("#idea-file").files[0];
  if (f) fd.append("file", f);
  try {
    const r = await api("/os/ideas", { method: "POST", body: fd });
    STATE.selected = r.idea_id;
    $("#idea-text").value = "";
    $("#idea-file").value = "";
    $("#file-label").textContent = "+ anexar mídia";
    toast(`Ideia recebida: ${r.idea_id}`);
    await refresh();
  } catch (err) {
    toast(err.message, true);
  }
});

renderNumbers();
renderCurrent();
refresh();
