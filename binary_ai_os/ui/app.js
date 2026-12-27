"use strict";
// Binary AI OS — console de operação. Só componentes do design system (bx-*).
// Todo texto vindo da API entra por textContent (função h), nunca por innerHTML.

// ------------------------------------------------------------------ util
const $ = (s) => document.querySelector(s);
function h(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) n.append(k.nodeType ? k : String(k));
  return n;
}
const fmt = (n, d = 0) => Number(n || 0).toLocaleString("pt-BR", { maximumFractionDigits: d, minimumFractionDigits: d });
const when = (iso) => (iso ? new Date(iso).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "");
const short = (sha) => (sha ? `${sha.slice(0, 10)}…` : "");

const STEPS = [
  { n: 1, label: "Ideia", sub: "você descreve", stages: ["IDEA", "SPEC"] },
  { n: 2, label: "App base", sub: "escolhe a referência", stages: ["BLUEPRINT"] },
  { n: 3, label: "Montagem", sub: "modelos, dados e telas", stages: ["PLAN", "BUILD"] },
  { n: 4, label: "Provas", sub: "qualidade e segurança", stages: ["EVALS", "APPROVAL"] },
  { n: 5, label: "No ar", sub: "publicado e monitorado", stages: ["LIVE", "MONITOR"] },
];
const TERMINAL = ["FAILED", "ROLLED_BACK", "KILLED"];
const STAGE_PT = {
  IDEA: "ideia", SPEC: "spec", BLUEPRINT: "app base", PLAN: "plano", BUILD: "montagem", EVALS: "provas",
  APPROVAL: "aguardando aprovação", LIVE: "no ar · canário", MONITOR: "no ar", FAILED: "falhou",
  ROLLED_BACK: "revertido", KILLED: "interrompido",
};
const stepOf = (stage) => (STEPS.find((s) => s.stages.includes(stage)) || {}).n;
const lastStep = (p) => {
  if (!TERMINAL.includes(p.stage)) return stepOf(p.stage);
  const prev = [...p.history].reverse().find((t) => !TERMINAL.includes(t.from_stage));
  return prev ? stepOf(prev.from_stage) : 1;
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
function icon(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("aria-hidden", "true");
  s.innerHTML = ICONS[name] || ICONS.stack; // conjunto estático, sem dados externos
  return s;
}

// ------------------------------------------------------------------ ícones Lucide (lucide.js) + shell
function lu(name) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("aria-hidden", "true");
  s.innerHTML = (window.LU && LU[name]) || (window.LU && LU.boxes) || ""; // dicionário estático, sem dados externos
  return s;
}
// [hash, nome da view, ícone Lucide, rótulo]
const NAV = [
  ["#/", "overview", "layout-dashboard", "Visão geral"],
  ["#/polimata", "polimata", "sparkles", "Polímata"],
  ["#/agente", "agent", "bot", "Agente"],
  ["#/pipelines", "pipelines", "workflow", "Pipelines"],
  ["#/aprovacoes", "approvals", "shield-check", "Aprovações"],
  ["#/time", "team", "users", "Time"],
  ["#/apps", "apps", "blocks", "Apps"],
  ["#/modelos", "models", "cpu", "Modelos"],
  ["#/dados", "data", "database", "Fontes de dados"],
  ["#/mcp", "mcp", "network", "Conectar no Claude"],
  ["#/acoes", "acoes", "circle-check", "Ações"],
  ["#/motor", "engine", "layers", "Motor"],
  ["#/auditoria", "audit", "file-text", "Auditoria"],
];
const MOBILE = NAV.slice(0, 4);
const ROLE_PT = { operator: "Operador", admin: "Admin", viewer: "Leitura" };

function toggleSheet(open) {
  const s = $("#sheet");
  const on = typeof open === "boolean" ? open : !s.classList.contains("pmx-sheet--open");
  s.classList.toggle("pmx-sheet--open", on);
  s.setAttribute("aria-hidden", on ? "false" : "true");
}
function setStatus(on) {
  document.body.dataset.auth = on ? "in" : "out";
  const dot = $("#conn"); if (dot) dot.className = "bx-dot" + (on ? " bx-dot--on" : "");
  const role = ROLE_PT[S.meRole] || (on ? "Conectado" : "Desconectado");
  const lbl = $("#pm-status-label"); if (lbl) lbl.textContent = role;
  const an = $("#pm-avatar-name"); if (an) an.textContent = on ? role : "Convidado";
  const ab = $("#pm-avatar-badge"); if (ab) ab.textContent = on ? (role.slice(0, 2).toUpperCase()) : "··";
}
function buildShell() {
  const rail = $("#rail");
  rail.append(h("img", { class: "pmx-rail__heart", src: "/ui/media/polymath/heart.png", alt: "Binary XZ",
    title: "Binary XZ · Polymath", role: "button", tabindex: "0", onclick: () => (location.hash = "#/") }));
  for (const [hash, name, ic, label] of NAV) {
    const b = h("button", { class: "pmx-ico", type: "button", "data-hash": hash, "data-label": label,
      "aria-label": label, onclick: () => (location.hash = hash) }, lu(ic));
    if (name === "approvals") b.append(h("span", { class: "pmx-ico__count", id: "rail-aprov", hidden: true }));
    rail.append(b);
  }
  rail.append(h("div", { class: "pmx-rail__grow" }),
    h("a", { class: "pmx-ico", "data-label": "Abliterated", href: "/abliterated", "aria-label": "Abliterated" }, lu("globe")));

  const head = $("#head");
  const key = h("input", { id: "apikey", class: "bx-input bx-input--pill", type: "password",
    placeholder: "chave de operador", autocomplete: "off" });
  head.append(
    h("span", { class: "pmx-brand" }, h("b", {}, "BINARY XZ"), " / POLYMATH"),
    h("div", { class: "pmx-head__grow" }),
    h("button", { class: "pmx-search", type: "button", "aria-label": "Buscar áreas", onclick: () => toggleSheet() },
      lu("search"), h("span", {}, "Buscar áreas"), h("kbd", {}, "⌘K")),
    h("form", { id: "keyform", class: "bx-hstack", autocomplete: "off", style: "gap:8px" }, key),
    h("span", { class: "pmx-pill", id: "pm-status" }, h("span", { class: "bx-dot", id: "conn" }),
      h("b", { id: "pm-status-label" }, "Desconectado")),
    h("button", { id: "open-idea", class: "bx-btn bx-btn--sm", type: "button" }, "Criar IA"),
    h("span", { class: "pmx-avatar" }, h("span", { class: "pmx-avatar__badge", id: "pm-avatar-badge" }, "··"),
      h("span", { class: "pmx-avatar__name", id: "pm-avatar-name" }, "Convidado")));

  const mob = $("#mobile");
  for (const [hash, name, ic, label] of MOBILE) {
    mob.append(h("button", { class: "pmx-mtab", type: "button", "data-hash": hash,
      onclick: () => (location.hash = hash) }, lu(ic), h("span", {}, label)));
  }
  mob.append(h("button", { class: "pmx-mtab", type: "button", "aria-label": "Mais áreas",
    onclick: () => toggleSheet() }, lu("menu"), h("span", {}, "Mais")));

  const grid = h("div", { class: "pmx-sheet__grid" },
    NAV.map(([hash, , ic, label]) => h("button", { class: "pmx-sheet__item", type: "button",
      onclick: () => { location.hash = hash; toggleSheet(false); } }, lu(ic), h("span", {}, label))));
  grid.append(h("a", { class: "pmx-sheet__item", href: "/abliterated" }, lu("globe"), h("span", {}, "Abliterated")));
  $("#sheet").append(h("div", { class: "pmx-sheet__panel" }, h("div", { class: "bx-eyebrow" }, "Todas as áreas"), grid));
  $("#sheet").addEventListener("click", (e) => { if (e.target === $("#sheet")) toggleSheet(false); });
  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); toggleSheet(); }
  });
  if (!document.body.dataset.auth) document.body.dataset.auth = "out";
}

// ------------------------------------------------------------------ estado / api
let KEY = sessionStorage.getItem("baios_key") || "";
const S = { meRole: null, pipelines: [], approvals: [], roles: [], blueprints: [], factory: null, engine: null,
  deployments: [], openArtifact: {}, filter: "todos", openApp: null, openSkills: {} };

async function api(path, opts = {}) {
  const r = await fetch(path, { ...opts, headers: { "x-api-key": KEY, ...(opts.headers || {}) } });
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const j = await r.json();
      msg = j.detail && j.detail.problems ? j.detail.problems.join("; ") : j.detail && j.detail.message ? j.detail.message
        : typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch (_) { /* corpo não-JSON */ }
    const e = new Error(msg);
    e.status = r.status;
    throw e;
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}
const post = (path, body) => api(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body || {}) });

function toast(msg, err) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "bx-toast bx-toast--show" + (err ? " bx-toast--err" : "");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => (t.className = "bx-toast"), 4500);
}

async function load() {
  if (!KEY) return false;
  const [pls, aps, roles, bps, fac, eng, deps, mcp] = await Promise.all([
    api("/os/pipelines"), api("/os/approvals"), api("/os/roles"), api("/os/blueprints"),
    api("/os/factory"), api("/os/engine"), api("/os/deployments"), api("/os/mcp"),
  ]);
  Object.assign(S, { pipelines: pls, approvals: aps, roles, blueprints: bps, factory: fac, engine: eng, deployments: deps, mcp });
  setStatus(true);
  const c = $("#rail-aprov");
  if (c) { c.hidden = !aps.length; c.textContent = aps.length; }
  return true;
}

// ------------------------------------------------------------------ peças reutilizáveis
function pagehead(title, prose, actions) {
  return h("div", { class: "bx-pagehead" },
    h("h1", { class: "bx-h1" }, ...title.split("\n").flatMap((l, i) => (i ? [h("br"), l] : [l]))),
    h("div", { class: "bx-stack-v", style: "justify-self:end" },
      prose ? h("p", { class: "bx-prose", style: "margin:6px 0 0" }, prose) : null,
      actions ? h("div", { class: "bx-actions" }, actions) : null));
}
function section(cls, ...kids) { return h("section", { class: cls }, h("div", { class: "bx-wrap" }, ...kids)); }
function bar(label, value, max, note, opts = {}) {
  const pct = max > 0 ? Math.min(100, (100 * value) / max) : 0;
  const over = max > 0 && value > max;
  const fill = h("div", { class: "bx-bar__fill" });
  requestAnimationFrame(() => (fill.style.width = `${over ? 100 : pct}%`));
  return h("div", { class: `bx-bar${opts.soft ? " bx-bar--soft" : ""}${over ? " bx-bar--over" : ""}` },
    h("div", { class: "bx-bar__head" }, label, opts.right ? h("span", {}, opts.right) : null),
    h("div", { class: "bx-bar__track" }, fill),
    note ? h("div", { class: "bx-bar__note" }, note) : null);
}
function stateTag(p) {
  const cls = TERMINAL.includes(p.stage) ? "bx-tag--bad" : p.stage === "APPROVAL" || p.paused ? "bx-tag--wait" : "bx-tag--ok";
  const running = S.factory && S.factory.running.includes(p.id);
  return h("span", { class: `bx-tag ${cls}` }, p.paused ? "pausado" : running ? `${STAGE_PT[p.stage]} · executando` : STAGE_PT[p.stage]);
}
function miniSteps(p) {
  const cur = lastStep(p);
  const bad = TERMINAL.includes(p.stage);
  return h("div", { class: "bx-mini-steps", "aria-label": `etapa ${cur} de 5` },
    STEPS.map((s) => h("i", { class: p.stage === "MONITOR" || s.n < cur ? "done" : s.n === cur ? (bad ? "bad" : "now") : "" })));
}
function stepper(p, light) {
  const cur = p ? lastStep(p) : 0;
  const bad = p && TERMINAL.includes(p.stage);
  return h("div", { class: `bx-stepper${light ? " bx-stepper--light" : ""}` }, STEPS.map((s) => {
    let c = "";
    if (p) c = p.stage === "MONITOR" || s.n < cur ? " bx-step--done" : s.n === cur ? (bad ? " bx-step--bad" : " bx-step--now") : "";
    return h("div", { class: `bx-step${c}` }, h("b", {}, s.label), h("small", {}, s.sub));
  }));
}
function pipelineItem(p) {
  const go = () => (location.hash = `#/pipelines/${p.id}`);
  return h("div", { class: "bx-item bx-item--click", tabindex: "0", onclick: go, onkeydown: (e) => e.key === "Enter" && go() },
    h("div", {}, h("div", { class: "bx-item__title" }, p.title),
      h("div", { class: "bx-item__sub" }, `${p.id} · ${p.idea.modality} · ${p.blueprint || "sem app base"}`)),
    miniSteps(p), stateTag(p), p.stage === "MONITOR"
      ? h("a", { class: "bx-btn bx-btn--sm", href: `#/ia/${p.id}`, onclick: (e) => e.stopPropagation() }, "Abrir IA")
      : h("span", { class: "bx-small bx-muted" }, `${fmt(p.usage.wall_clock_s, 1)} s`));
}
function actionBtn(label, cls, fn, opts = {}) {
  const b = h("button", { class: `bx-btn bx-btn--sm ${cls || ""}`, type: "button" }, label);
  b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      await fn();
      if (opts.local) { b.disabled = false; return; } // resultado fica na própria tela, sem recarregar
      toast(`${label}: ok`); await refresh();
    } catch (e) { toast(`${label}: ${e.message}`, true); b.disabled = false; }
  });
  return b;
}
function pipelineActions(p) {
  const out = [];
  const pend = (p.approvals || []).filter((a) => a.status === "pending");
  const running = S.factory.running.includes(p.id);
  const approved = (p.approvals || []).some((a) => a.kind === "deploy_live" && a.status === "approved");
  pend.forEach((a) => {
    const what = a.kind === "deploy_live" ? "deploy" : "orçamento";
    out.push(actionBtn(`Aprovar ${what}`, "", () => post(`/os/pipelines/${p.id}/approve`, { approval_id: a.id })));
    out.push(actionBtn(`Rejeitar ${what}`, "bx-btn--ghost", () => post(`/os/pipelines/${p.id}/reject`, { approval_id: a.id, reason: "rejeitado no console" })));
  });
  const canRun = !TERMINAL.includes(p.stage) && p.stage !== "MONITOR" && !p.paused && !running && (p.stage !== "APPROVAL" || approved);
  if (canRun) out.push(actionBtn(p.stage === "APPROVAL" ? "Publicar canário" : "Executar etapas", "", () => post(`/os/pipelines/${p.id}/run`, {})));
  if (p.stage === "APPROVAL" && approved && !running && S.meRole === "admin")
    out.push(actionBtn("Publicar com falha injetada", "bx-btn--ghost", () => post(`/os/pipelines/${p.id}/run`, { inject_fault: true })));
  if (["LIVE", "MONITOR"].includes(p.stage))
    out.push(actionBtn("Rollback", "bx-btn--ghost", () => post(`/os/pipelines/${p.id}/rollback`, { reason: "rollback manual no console" })));
  if (!TERMINAL.includes(p.stage))
    out.push(actionBtn("Interromper", "bx-btn--danger", () => post(`/os/pipelines/${p.id}/kill`, { reason: "kill no console" })));
  return out;
}
function nextSay(p) {
  if (S.factory.running.includes(p.id)) return `Executando: ${STAGE_PT[p.stage]}. Cada etapa fecha com evidência assinada.`;
  if (p.paused) return `Pausado: ${p.paused_reason}.`;
  if (p.stage === "APPROVAL") return (p.approvals || []).some((a) => a.kind === "deploy_live" && a.status === "approved")
    ? "Deploy aprovado. Publique o canário." : "Provas verdes. Falta sua aprovação para ir ao ar.";
  if (p.stage === "MONITOR") return "No ar e monitorado.";
  if (TERMINAL.includes(p.stage)) return p.failure_reason || STAGE_PT[p.stage];
  return "Pronto para executar a próxima etapa.";
}
function stateCard(p, inDetail) {
  const dep = S.deployments.find((d) => d.pipeline_id === p.id);
  return h("div", { class: "bx-card-deep" },
    h("div", {},
      h("h3", { class: "bx-h3" }, inDetail ? `Estado: ${STAGE_PT[p.stage]}` : p.title),
      h("div", { class: "bx-hash bx-mt-4" }, `${p.id} · ${p.blueprint || "sem app base"} · criado ${when(p.created_at)}`),
      stepper(p)),
    h("div", { class: "bx-card-deep__side" },
      h("div", {}, dep ? h("span", {}, "Canário local: ", h("span", { class: "bx-hash" }, dep.url), dep.alive ? "" : " (parado)") : "Nenhum deploy ativo."),
      h("div", {}, h("div", { class: "bx-card-deep__say" }, nextSay(p)), h("div", { class: "bx-actions bx-mt-4" }, pipelineActions(p)))));
}

// ------------------------------------------------------------------ views
const VIEWS = {};

function pmxStat(ic, label, val, bad) {
  return h("div", { class: "pmx-stat" }, h("div", { class: "pmx-stat__ico" }, lu(ic)),
    h("div", { class: "pmx-stat__label" }, label),
    h("div", { class: `pmx-stat__value${bad ? " pmx-stat__value--bad" : ""}` }, String(val)));
}
function pmxStack(i, on) {
  return h("div", { class: `bx-stack bx-stack--${i}${on ? " bx-stack--active" : " bx-stack--idle"}` },
    h("div", { class: "bx-plate bx-plate--1" }), h("div", { class: "bx-plate bx-plate--2" }),
    h("div", { class: "bx-plate bx-plate--3" }), h("div", { class: "bx-plate bx-plate--base" }));
}
function sessRow(p) {
  const bad = TERMINAL.includes(p.stage);
  const go = () => (location.hash = `#/pipelines/${p.id}`);
  return h("div", { class: "pmx-sess", tabindex: "0", style: "cursor:pointer", onclick: go, onkeydown: (e) => e.key === "Enter" && go() },
    h("span", { class: "pmx-sess__ico" }, lu(bad ? "circle-alert" : ["LIVE", "MONITOR"].includes(p.stage) ? "rocket" : "workflow")),
    h("div", { class: "pmx-sess__main" }, h("div", { class: "pmx-sess__title" }, p.title || p.id),
      h("div", { class: "pmx-sess__sub" }, `${STAGE_PT[p.stage] || p.stage} · ${p.blueprint || "sem app base"}`)),
    stateTag(p));
}
VIEWS.overview = () => {
  const active = S.pipelines.filter((p) => !TERMINAL.includes(p.stage));
  const live = S.pipelines.filter((p) => ["LIVE", "MONITOR"].includes(p.stage));
  const running = active.filter((p) => S.factory.running.includes(p.id));
  const counts = STEPS.map((s) => active.filter((p) => stepOf(p.stage) === s.n).length);
  const max = Math.max(1, ...counts);
  const eng = S.engine || {};
  const stageCard = h("div", { class: "pmx-card" },
    h("div", { class: "pmx-card__head" }, h("h3", {}, "Pipelines por etapa"),
      h("a", { class: "bx-link bx-small", href: "#/pipelines" }, "Ver todos")),
    STEPS.map((s, i) => h("div", { class: "pmx-stage" },
      h("span", { class: "pmx-stage__n" }, String(s.n).padStart(2, "0")),
      h("div", {}, h("div", { class: "bx-small", style: "margin-bottom:7px" }, s.label),
        h("div", { class: "pmx-stage__bar" }, h("div", { class: "pmx-stage__fill", style: `width:${Math.round(counts[i] / max * 100)}%` }))),
      h("span", { class: "pmx-stage__val" }, String(counts[i])))));
  const motorCard = h("div", { class: "pmx-card" },
    h("div", { class: "pmx-card__head" }, h("h3", {}, "Motor da Forja"),
      h("a", { class: "bx-link bx-small", href: "#/motor" }, "Explorar")),
    h("div", { class: "pmx-motor" },
      pmxStack(1, eng.connected || running.length), pmxStack(2, eng.connected), pmxStack(3, eng.connected && live.length),
      h("div", { class: "pmx-motor__cap pmx-motor__cap--1" }, "Dados e treino"),
      h("div", { class: "pmx-motor__cap pmx-motor__cap--2" }, "Provas e segurança"),
      h("div", { class: "pmx-motor__cap pmx-motor__cap--3" }, "Teste e produção")),
    h("div", { class: "bx-hstack", style: "justify-content:space-between;margin-top:8px" },
      h("span", { class: "bx-small bx-muted" }, "Decisões que exigem revisão"),
      h("span", { class: "bx-tag bx-tag--deep" }, `${S.approvals.length} pendentes`)),
    h("a", { class: "bx-btn bx-btn--ghost bx-btn--sm bx-mt-4", href: "#/aprovacoes" }, "Ver aprovações"));
  return h("div", { class: "bx-wrap", style: "padding-top:22px;padding-bottom:40px" },
    h("div", { class: "pmx-hero" },
      h("div", {}, h("div", { class: "bx-eyebrow" }, "Inteligência operacional"),
        h("h1", {}, "Um time de IA. Um só sistema", h("span", { class: "dot" }, ".")),
        h("p", {}, "Crie uma IA, acompanhe as etapas e revise o que pode ir ao ar.")),
      h("button", { class: "bx-btn bx-btn--sm", type: "button", onclick: () => (location.hash = "#/polimata") }, "Criar IA")),
    h("div", { class: "pmx-stats" },
      pmxStat("workflow", "Pipelines", S.pipelines.length),
      pmxStat("activity", "Em andamento", active.length),
      pmxStat("shield-check", "Aprovações pendentes", S.approvals.length, S.approvals.length > 0),
      pmxStat("rocket", "Apps no ar", live.length)),
    h("div", { class: "pmx-cards2 bx-mt-5" }, stageCard, motorCard),
    h("div", { class: "pmx-card bx-mt-5" },
      h("div", { class: "pmx-card__head" }, h("h3", {}, "Sessões recentes"),
        h("a", { class: "bx-link bx-small", href: "#/pipelines" }, "Ver todas")),
      S.pipelines.length ? S.pipelines.slice(0, 6).map(sessRow)
        : h("div", { class: "bx-empty" }, "Nenhuma sessão ainda. Clique em Criar IA para começar.")));
};

VIEWS.pipelines = () => {
  const filters = {
    todos: () => true,
    andamento: (p) => !TERMINAL.includes(p.stage) && !["APPROVAL", "LIVE", "MONITOR"].includes(p.stage),
    aguardando: (p) => p.stage === "APPROVAL" || p.paused,
    "no ar": (p) => ["LIVE", "MONITOR"].includes(p.stage),
    encerrados: (p) => TERMINAL.includes(p.stage),
  };
  const list = S.pipelines.filter(filters[S.filter]);
  return section("bx-cream bx-section--tight",
    pagehead("Pipelines", "Cada linha é uma ideia a caminho de virar app. Clique para ver evidências, custo e ações.",
      [h("button", { class: "bx-btn", type: "button", onclick: () => (location.hash = "#/polimata") }, "Criar IA")]),
    h("div", { class: "bx-tags" }, Object.keys(filters).map((k) =>
      h("button", { class: `bx-tag${S.filter === k ? " bx-tag--deep" : ""}`, type: "button", style: "border:0;cursor:pointer",
        onclick: () => { S.filter = k; render(); } }, `${k} (${S.pipelines.filter(filters[k]).length})`))),
    h("div", { class: "bx-list bx-mt-5" }, list.map(pipelineItem), list.length ? null : h("div", { class: "bx-empty" }, "Nada aqui.")));
};

async function toggleArtifact(sha, box) {
  if (S.openArtifact[sha]) { delete S.openArtifact[sha]; box.replaceChildren(); return; }
  try {
    const txt = await api(`/os/artifacts/${sha}`);
    S.openArtifact[sha] = true;
    box.replaceChildren(h("pre", { class: "bx-pre bx-mt-4" }, typeof txt === "string" ? txt : JSON.stringify(txt, null, 2)));
  } catch (e) { toast(e.message, true); }
}

function heartbeatCard(pid, hbs) {
  const pol = hbs.politica;
  const chk = h("input", { type: "checkbox", class: "bx-check" }); chk.checked = !!pol.replicacao;
  const num = h("input", { type: "number", min: "0", max: "10", class: "bx-input", style: "max-width:110px", value: String(pol.max_replicas) });
  const salvar = h("button", { class: "bx-btn", type: "button" }, "Salvar política");
  salvar.onclick = async () => {
    try {
      await api(`/os/pipelines/${pid}/heartbeat`, { method: "PUT", headers: { "content-type": "application/json" },
        body: JSON.stringify({ replicacao: chk.checked, max_replicas: Math.max(0, parseInt(num.value || "0", 10)) }) });
      toast("Política de heartbeat salva."); render();
    } catch (e) { toast(e.message, true); }
  };
  const replicar = h("button", { class: "bx-btn bx-btn--ghost", type: "button" }, "Replicar agora");
  replicar.onclick = async () => {
    try { const n = await post(`/os/pipelines/${pid}/heartbeat/replicate`, { rodar: false });
      toast(`Réplica criada: ${n.title}`); location.hash = "#/pipelines"; }
    catch (e) { toast(e.message, true); }
  };
  const encerrar = h("button", { class: "bx-btn bx-btn--danger", type: "button" }, "Encerrar agora");
  encerrar.onclick = async () => {
    if (!confirm("Encerrar esta IA agora? (auto-encerramento manual)")) return;
    try { await post(`/os/pipelines/${pid}/heartbeat/terminate`, { reason: "encerramento manual pelo operador" });
      toast("IA encerrada."); render(); }
    catch (e) { toast(e.message, true); }
  };
  return section("bx-sage bx-section--tight",
    h("div", { class: "bx-eyebrow" }, "Heartbeat — autonomia controlada"),
    h("p", { class: "bx-small bx-muted bx-mt-4" }, "O agente pode se auto-encerrar e se auto-replicar dentro dos tetos. Nada foge do seu controle: tudo é auditado e respeita o kill switch global."),
    h("div", { class: "bx-panel bx-mt-4" },
      h("div", { class: "bx-panel__main" },
        h("label", { class: "bx-hstack", style: "gap:8px;cursor:pointer" }, chk, h("span", {}, "Permitir auto-replicação")),
        h("label", { class: "bx-stack-v bx-mt-4" }, h("span", { class: "bx-label" }, "Máximo de réplicas desta IA"), num),
        h("div", { class: "bx-actions bx-mt-5" }, salvar, replicar, encerrar)),
      h("div", { class: "bx-panel__aside" },
        h("div", { class: "bx-small bx-muted" }, "Réplicas"),
        h("div", { class: "bx-metric__value" }, `${pol.replicas.length}/${pol.max_replicas}`),
        h("div", { class: "bx-metric__caption" }, `desta IA · ${hbs.replicas_globais} no total (teto global)`),
        h("div", { class: "bx-grow" }),
        h("div", { class: `bx-small ${hbs.pode_replicar ? "" : "bx-muted"}` }, hbs.pode_replicar ? "✓ Pode replicar agora" : `Bloqueado: ${hbs.motivo}`))));
}

VIEWS.pipeline = async (pid) => {
  const p = await api(`/os/pipelines/${pid}`);
  const ev = await api(`/os/evidence/${pid}`);
  let hbs = null;
  try { hbs = await api(`/os/pipelines/${pid}/heartbeat`); } catch (_) { /* heartbeat indisponível: não quebra a tela */ }
  const u = p.usage, b = p.budget;
  const dims = [["Tokens", u.tokens, b.tokens, fmt], ["US$", u.usd, b.usd, (v) => fmt(v, 2)],
    ["GPU-h", u.gpu_hours, b.gpu_hours, (v) => fmt(v, 2)], ["Tempo (s)", u.wall_clock_s, b.wall_clock_s, (v) => fmt(v, 1)]];
  const evidenceRows = ev.map((e) => {
    const reports = [...e.test_reports, ...e.eval_reports];
    const box = h("div");
    return h("div", { class: "bx-row" },
      h("div", {},
        h("h3", { class: "bx-h3" }, `${STAGE_PT[e.stage]} → ${STAGE_PT[e.target]}`),
        h("div", { class: "bx-hash bx-mt-4" }, `${e.signer} · ${when(e.created_at)}`),
        h("div", { class: "bx-hash" }, `assinatura ${short(e.signature)}`),
        e.notes ? h("div", { class: "bx-small bx-muted bx-mt-4" }, e.notes) : null),
      h("div", {},
        h("div", { class: "bx-tags" }, reports.map((r) => h("span", { class: `bx-tag ${r.passed ? "bx-tag--ok" : "bx-tag--bad"}`, title: JSON.stringify(r.metrics) },
          `${r.passed ? "✓" : "✗"} ${r.name}${r.metrics && r.metrics.accuracy !== undefined ? ` ${fmt(r.metrics.accuracy * 100)}%` : ""}${r.metrics && r.metrics.passed !== undefined ? ` ${r.metrics.passed} ok` : ""}`))),
        h("div", { class: "bx-stack-v bx-mt-4" }, e.artifacts.map((a) =>
          h("div", { class: "bx-hstack" }, h("button", { class: "bx-link", type: "button", onclick: () => toggleArtifact(a.sha256, box) }, a.name),
            h("span", { class: "bx-hash" }, `${a.kind} · ${short(a.sha256)} · ${fmt(a.size)} B`)))),
        box));
  });
  return [
    section("bx-cream bx-section--tight",
      h("div", { class: "bx-hstack" }, h("a", { class: "bx-link bx-small", href: "#/pipelines" }, "← Pipelines"),
        h("a", { class: "bx-link bx-small", href: `#/polimata/${p.id}` }, "Abrir no Polímata (ao vivo) →")),
      p.stage === "MONITOR" ? h("a", { class: "ia-banner", href: `#/ia/${p.id}` },
        h("b", {}, "Esta IA está no ar."), h("span", {}, "Abrir a página da IA: entregáveis, endpoints, documentação, canais, conversa e melhorias →")) : null,
      pagehead(p.title, `Ideia em ${p.idea.modality}${p.idea.text ? `: “${p.idea.text}”` : ""}`),
      stateCard(p, true)),
    section("bx-sage bx-section--tight",
      h("div", { class: "bx-panel" },
        h("div", { class: "bx-panel__main" },
          h("div", { class: "bx-label" }, "Orçamento"), h("div", { class: "bx-small bx-muted" }, "Uso contra o limite. Estourou, pausa e pede aprovação."),
          dims.map(([l, v, m, f], i) => bar(l, v, m, `${f(v)} de ${f(m)}`, { soft: i % 2 === 1, right: m ? `${fmt((100 * v) / m)}%` : "" }))),
        h("div", { class: "bx-panel__aside" },
          h("div", { class: "bx-small bx-muted" }, "Evidências assinadas"),
          h("div", { class: "bx-metric__value" }, String(ev.length)),
          h("div", { class: "bx-metric__caption" }, "pacotes aceitos pelo portão do Polimata"),
          h("div", { class: "bx-grow" }),
          h("ul", { class: "bx-timeline" }, p.history.map((t) =>
            h("li", { class: TERMINAL.includes(t.to_stage) ? "bad" : "" }, `${STAGE_PT[t.from_stage]} → ${STAGE_PT[t.to_stage]}`,
              h("small", {}, `${t.actor} · ${when(t.ts)}${t.reason ? ` · ${t.reason}` : ""}`))))))),
    hbs ? heartbeatCard(p.id, hbs) : null,
    section("bx-cream bx-section--tight",
      h("div", { class: "bx-eyebrow" }, "Evidências"),
      h("div", { class: "bx-rows bx-mt-4" }, evidenceRows, ev.length ? null : h("div", { class: "bx-empty" }, "Nenhuma evidência ainda."))),
  ];
};

VIEWS.approvals = () => section("bx-cream bx-section--tight",
  pagehead("Aprovações", "Ações irreversíveis esperam por você: ir ao ar e estender orçamento. Quem pede não aprova."),
  h("div", { class: "bx-list" }, S.approvals.map((a) =>
    h("div", { class: "bx-item" },
      h("div", {}, h("div", { class: "bx-item__title" }, a.kind === "deploy_live" ? "Ir ao ar" : "Estender orçamento"),
        h("div", { class: "bx-item__sub" }, `${a.pipeline_title || a.pipeline_id} · pedido por ${a.requested_by} · ${when(a.created_at)}`)),
      h("a", { class: "bx-link bx-small", href: `#/pipelines/${a.pipeline_id}` }, "ver evidências"),
      actionBtn("Aprovar", "", () => post(`/os/pipelines/${a.pipeline_id}/approve`, { approval_id: a.id })),
      actionBtn("Rejeitar", "bx-btn--ghost", () => post(`/os/pipelines/${a.pipeline_id}/reject`, { approval_id: a.id, reason: "rejeitado no console" })))),
  S.approvals.length ? null : h("div", { class: "bx-empty" }, "Nada esperando decisão.")));

const ACCESS_PT = { read: "lê", write: "escreve", untrusted_input: "lê conteúdo externo", spend: "gasta", deploy: "publica", admin: "admin" };
const ACCESS_TAG = { write: "bx-tag--wait", untrusted_input: "bx-tag--bad", spend: "bx-tag--wait", deploy: "bx-tag--deep" };
function mcpBlock(r) {
  const row = (S.mcp && S.mcp.roles.find((x) => x.role === r.id)) || { tools: {}, servers: [] };
  if (!row.servers.length) return null;
  return h("div", { class: "bx-mt-4" },
    h("div", { class: "bx-small bx-muted" }, `MCP · ${row.servers.length} servidores`),
    h("div", { class: "bx-tags bx-mt-3" }, row.servers.map((sid) => {
      const acc = [...new Set(Object.entries(row.tools).filter(([k]) => k.startsWith(`${sid}.`)).map(([, a]) => a))];
      const worst = ["deploy", "untrusted_input", "spend", "write", "read"].find((a) => acc.includes(a)) || "read";
      return h("span", { class: `bx-tag ${ACCESS_TAG[worst] || ""}`, title: Object.keys(row.tools).filter((k) => k.startsWith(`${sid}.`)).join(", ") },
        `${sid} · ${acc.map((a) => ACCESS_PT[a]).join(", ")}`);
    })));
}

VIEWS.team = () => {
  const max = Math.max(...S.roles.map((r) => r.budget.tokens));
  return section("bx-cream bx-section--tight",
    pagehead("Faz o trabalho de", "Oito papéis com skills versionadas, ferramentas permitidas, orçamento fixo e eval congelado. Quatro já executam etapas com chave própria."),
    h("div", { class: "bx-rows" }, S.roles.map((r, i) => {
      const box = h("div");
      return h("div", { class: "bx-row" },
        h("div", {},
          h("h3", { class: "bx-h3" }, r.label),
          h("div", { class: "bx-tags bx-mt-4" },
            h("span", { class: `bx-tag ${r.executor ? "bx-tag--deep" : ""}` }, r.status),
            r.working_on.length ? h("span", { class: "bx-tag bx-tag--ok" }, `trabalhando em ${r.working_on.length}`) : null,
            r.can_deploy ? h("span", { class: "bx-tag bx-tag--wait" }, "pode publicar") : null),
          bar("Orçamento de tokens", r.budget.tokens, max, `${fmt(r.budget.tokens)} tokens · ${fmt(r.budget.gpu_hours, 1)} GPU-h · US$ ${fmt(r.budget.usd)}`, { soft: i % 2 === 1 })),
        h("div", {},
          h("p", { class: "bx-prose", style: "margin:0" }, r.mission),
          h("div", { class: "bx-tags bx-mt-4" }, r.tools.map((t) => h("span", { class: "bx-tag" }, t))),
          mcpBlock(r),
          h("div", { class: "bx-mt-4" }, h("button", { class: "bx-link bx-small", type: "button", onclick: async () => {
            if (box.childNodes.length) return box.replaceChildren();
            const s = await api(`/os/roles/${r.id}/skills`);
            box.replaceChildren(h("pre", { class: "bx-pre bx-mt-4" }, s.skills));
          } }, `skills v${r.skills_version}`)), box));
    })));
};

VIEWS.apps = () => {
  const ready = new Set(S.factory.buildable);
  return section("bx-cream bx-section--tight",
    pagehead("AI apps que ele constrói", `Doze apps de referência. ${ready.size} já têm template montável ponta a ponta; os demais entram nas próximas fases.`),
    h("div", { class: "bx-grid bx-grid--3" }, S.blueprints.map((b) => {
      const open = S.openApp === b.id;
      return h("div", { class: "bx-tile bx-tile--click", tabindex: "0", onclick: () => { S.openApp = open ? null : b.id; render(); },
        onkeydown: (e) => e.key === "Enter" && (S.openApp = open ? null : b.id, render()) },
        icon(b.icon), h("div", { class: "bx-tile__title" }, b.label), h("div", { class: "bx-tile__body" }, b.description),
        h("div", { class: "bx-tags" },
          ready.has(b.id) ? h("span", { class: "bx-tag bx-tag--ok" }, "template pronto") : h("span", { class: "bx-tag" }, `Fase ${b.phase}`),
          h("span", { class: `bx-tag ${b.hardware === "cpu" ? "" : "bx-tag--deep"}` }, b.hardware.toUpperCase()),
          b.modalities.map((m) => h("span", { class: "bx-tag" }, m)),
          b.risk_flags.includes("consentimento_obrigatorio") ? h("span", { class: "bx-tag bx-tag--wait" }, "consentimento") : null),
        open ? h("div", { class: "bx-tile__body bx-mt-4" },
          h("div", { class: "bx-small" }, `Especialista: ${b.specialist}`),
          h("div", { class: "bx-list bx-mt-4" }, b.components.map((c) => h("div", { class: "bx-item", style: "grid-template-columns:1fr auto" },
            h("div", {}, h("div", { class: "bx-item__title bx-small" }, c.name), h("div", { class: "bx-item__sub" }, `código ${c.code_license}${c.weights_license ? ` · pesos ${c.weights_license}` : ""}${c.isolated_service ? " · serviço isolado" : ""}`)),
            h("span", { class: `bx-tag ${c.verification === "verified" ? "bx-tag--ok" : "bx-tag--wait"}` }, c.verification === "verified" ? "verificada" : "a verificar"))))) : null);
    })));
};

VIEWS.engine = () => {
  const act = new Set();
  S.pipelines.forEach((p) => {
    if (TERMINAL.includes(p.stage)) return;
    const n = stepOf(p.stage);
    if (n === 3) act.add(1);
    if (n === 4) act.add(2);
    if (n === 5) act.add(3);
  });
  const layer = (i, label, id) => {
    const st = S.engine.layers[id];
    return h("div", { class: `bx-stack bx-stack--${i}${act.has(i) ? " bx-stack--active" : st.connected ? "" : " bx-stack--idle"}` },
      h("div", { class: "bx-stack__tag" }, label, h("i", {}, act.has(i) ? "ativo" : st.status)),
      h("div", { class: "bx-plate bx-plate--1" }), h("div", { class: "bx-plate bx-plate--2" }), h("div", { class: "bx-plate bx-plate--3" }), h("div", { class: "bx-plate bx-plate--base" }));
  };
  const f = S.factory;
  return [
    section("bx-deep bx-section",
      h("span", { class: "bx-badge" }, "MULTIMODAL"),
      h("div", { class: "bx-pagehead" }, h("h1", { class: "bx-h1" }, "O motor"),
        h("p", { class: "bx-prose", style: "justify-self:end" }, "Dados + Ensinar, Provas + Segurança, Teste + Produção. A camada acende quando há pipeline na etapa correspondente.")),
      h("div", { class: "bx-engine" }, h("div", { class: "bx-engine__rail" }),
        layer(1, "Dados + Ensinar", "data_training"), layer(2, "Provas + Segurança", "evals_safety"), layer(3, "Teste + Produção", "live_production")),
      h("div", { class: "bx-hstack bx-mt-7", style: "justify-content:space-between" },
        h("div", { class: "bx-hstack" }, h("span", { class: "bx-eyebrow" }, "Entrada"), ["Aa texto", "imagem", "áudio", "vídeo"].map((x) => h("span", { class: "bx-chip" }, x))),
        h("div", { class: "bx-hstack" }, h("span", { class: "bx-eyebrow" }, "→ Especialista pronto"), ["API", "Ferramentas", "Canais", "Agentes"].map((x) => h("span", { class: "bx-chip" }, x)))),
      h("div", { class: "bx-numbers bx-mt-8" }, STEPS.map((s) => h("div", {},
        h("div", { class: "bx-numbers__n" }, String(s.n).padStart(2, "0")), h("h4", {}, s.label),
        h("p", {}, `${S.pipelines.filter((p) => !TERMINAL.includes(p.stage) && stepOf(p.stage) === s.n).length} em andamento · ${s.sub}`))))),
    section("bx-sage bx-section--tight",
      h("div", { class: "bx-panel" },
        h("div", { class: "bx-panel__main" },
          h("div", { class: "bx-label" }, "Fábrica"),
          h("div", { class: "bx-rows bx-mt-4" },
            h("div", { class: "bx-row" }, h("div", {}, "Sandbox"), h("div", { class: "bx-prose" }, f.network_isolation ? "Sem rede (namespace isolado), ambiente limpo, limites de memória e tempo." : "Isolamento indisponível: a fábrica se recusa a executar.")),
            h("div", { class: "bx-row" }, h("div", {}, "Cérebro dos agentes"), h("div", { class: "bx-prose" }, f.brain || "Não configurado. Spec e plano saem dos templates do app base, e o artefato diz isso.")),
            h("div", { class: "bx-row" }, h("div", {}, "Forja"), h("div", { class: "bx-prose" }, S.engine.connected ? "Conectada." : `Stub: ${S.engine.jobs} jobs registrados, nenhum treino executado.`)))),
        h("div", { class: "bx-panel__aside" },
          h("div", { class: "bx-small bx-muted" }, "Chaves dos agentes"),
          Object.entries(f.agents).map(([r, k]) => h("div", {}, h("div", { class: "bx-small" }, `agent:${r}`), h("div", { class: "bx-hash" }, short(k)))),
          h("div", { class: "bx-grow" }),
          h("div", { class: "bx-metric__caption" }, `${f.running.length} pipeline(s) em execução agora`)))),
  ];
};

const WHERE = { api: "API (pago por token)", self_hosted: "Ollama próprio" };
VIEWS.models = async () => {
  const cat = await api("/os/models");
  const eps = Object.fromEntries(cat.endpoints.map((e) => [e.id, e]));
  const fit = (m) => (m.flux_fit === null ? "via API" : m.flux_fit ? "cabe no Flux (CPU)" : "não cabe no Flux");
  const sel = new Set(cat.models.filter((m) => m.flux_fit).slice(0, 2).map((m) => m.id));
  const out = h("div", { class: "bx-mt-5" });
  const card = (m) => h("div", { class: "bx-item bx-item--model" },
    m.flux_fit ? h("input", { type: "checkbox", checked: sel.has(m.id), "aria-label": `incluir ${m.label} no Flux`,
      onchange: (e) => (e.target.checked ? sel.add(m.id) : sel.delete(m.id)) }) : h("span", {}),
    h("div", {},
      h("div", { class: "bx-item__title" }, m.label, " ", m.abliterated ? h("span", { class: "bx-tag bx-tag--wait" }, "obliterado") : null),
      h("div", { class: "bx-item__sub" }, [m.vendor, m.params, m.weights_gb ? `${fmt(m.weights_gb, 1)} GB` : null, `licença ${m.license} (${m.license_status})`].filter(Boolean).join(" · ")),
      h("div", { class: "bx-item__sub bx-hash" }, `${eps[m.endpoint].label}: ${m.model}`),
      m.notes ? h("div", { class: "bx-item__sub" }, m.notes) : null),
    h("div", { class: "bx-small" }, fit(m), h("div", { class: "bx-muted" }, m.roles.length ? `usa: ${m.roles.join(", ")}` : "sem papel")),
    h("span", { class: `bx-tag ${m.configured ? "bx-tag--ok" : ""}` }, m.configured ? "ligado" : "sem credencial"));
  const ref = h("input", { class: "bx-input", placeholder: "hf:org/repo-GGUF:Q4_K_M · ollama:llama3.2:3b · hf-router:org/repo", "aria-label": "referência de modelo" });
  const refOut = h("div", { class: "bx-small bx-mt-3" });
  return [
    section("bx-cream bx-section--tight",
      pagehead("Modelos", "O cérebro de cada papel. A ordem é o fallback: o primeiro com credencial responde. Chaves ficam no ambiente do servidor, nunca aqui."),
      h("div", { class: "bx-panel" },
        h("div", { class: "bx-panel__main" },
          h("div", { class: "bx-label" }, "Catálogo"),
          h("div", { class: "bx-list bx-mt-4" }, cat.models.map(card))),
        h("div", { class: "bx-panel__aside" },
          h("div", { class: "bx-small bx-muted" }, "Provedores"),
          cat.endpoints.map((e) => h("div", {}, h("div", { class: "bx-small" }, e.label),
            h("div", { class: "bx-item__sub" }, `${WHERE[e.where]} · ${e.configured ? "configurado" : `defina ${[e.enabled_env, e.key_env].filter(Boolean).join(" + ")}`}`))),
          h("div", { class: "bx-small bx-muted bx-mt-5" }, "Rotas por papel"),
          Object.entries(cat.routing).map(([r, c]) => h("div", { class: "bx-item__sub" }, `${r}: ${c.join(" → ")}`))))),
    section("bx-sage bx-section--tight",
      h("div", { class: "bx-panel" },
        h("div", { class: "bx-panel__main" },
          h("div", { class: "bx-label" }, "Qualquer modelo do Hugging Face ou do Ollama"),
          h("p", { class: "bx-prose bx-mt-3" }, "Referências dinâmicas entram sem revisão fixada e com licença não conferida. Nomes com abliterated/uncensored/heretic são marcados como obliterados."),
          h("div", { class: "bx-hstack bx-mt-4" }, ref, actionBtn("Conferir", "bx-btn--ghost", async () => {
            const m = await post("/os/models/resolve", { ref: ref.value.trim() });
            refOut.replaceChildren(`${m.model} · ${eps[m.endpoint].label} · ${m.abliterated ? "obliterado · " : ""}${m.problems.length ? m.problems.join("; ") : "sem problemas de política"}`);
          }, { local: true })), refOut),
        h("div", { class: "bx-panel__aside" },
          h("div", { class: "bx-small bx-muted" }, "Hospedar no Flux (CPU)"),
          h("p", { class: "bx-small" }, `Até ${fmt(cat.flux_limits.ram_mb / 1000)} GB de RAM e ${cat.flux_limits.cpu} vCPU por componente. Kimi K3 e Ergo não cabem: ficam via API.`),
          actionBtn("Gerar spec e estimativa", "", async () => {
            const r = await post("/os/models/flux-spec", { models: [...sel] });
            out.replaceChildren(
              h("div", { class: "bx-metric__value", style: "white-space:nowrap;font-size:56px" }, `US$ ${fmt(r.estimate.usd_per_month, 2)}`),
              h("div", { class: "bx-metric__caption" }, `por mês · ${r.estimate.instances} instância · ${r.estimate.source}`),
              h("pre", { class: "bx-pre bx-mt-4" }, JSON.stringify(r.spec, null, 2)),
              h("div", { class: "bx-small bx-mt-3" }, r.note));
          }, { local: true }),
          out))),
  ];
};

VIEWS.audit = async () => {
  let v, entries;
  try {
    [v, entries] = await Promise.all([api("/os/audit/verify"), api("/os/audit?limit=200")]);
  } catch (e) {
    return section("bx-cream bx-section--tight", pagehead("Auditoria", "Disponível só para o papel admin."), h("div", { class: "bx-empty" }, e.message));
  }
  return section("bx-cream bx-section--tight",
    pagehead("Auditoria", "Toda ação de pessoa ou agente entra num log encadeado por hash. Alterar ou apagar uma entrada quebra a cadeia."),
    h("div", { class: "bx-panel" },
      h("div", { class: "bx-panel__main" },
        h("div", { class: "bx-label" }, "Últimas entradas"),
        h("div", { class: "bx-list bx-mt-4" }, entries.map((e) => h("div", { class: "bx-item", style: "grid-template-columns:auto 1fr 1fr auto" },
          h("span", { class: "bx-hash" }, `#${e.seq}`),
          h("div", {}, h("div", { class: "bx-item__title bx-small" }, e.action), h("div", { class: "bx-item__sub" }, `${e.actor} → ${e.target}`)),
          h("span", { class: "bx-hash", title: JSON.stringify(e.payload) }, short(e.hash)),
          h("span", { class: "bx-small bx-muted" }, when(e.ts)))))),
      h("div", { class: "bx-panel__aside" },
        h("div", { class: "bx-small bx-muted" }, "Cadeia"),
        h("div", { class: "bx-metric__value" }, fmt(v.entries)),
        h("div", { class: "bx-metric__caption" }, v.ok ? "entradas · cadeia íntegra" : `ADULTERADA na entrada ${v.first_bad_seq}`),
        h("div", { class: "bx-grow" }),
        S.meRole === "admin" ? actionBtn("Kill switch global", "bx-btn--danger", async () => {
          if (!confirm("Interromper TODOS os pipelines e bloquear novos?")) throw new Error("cancelado");
          return post("/os/kill", { reason: "kill switch global pelo console" });
        }) : null)));
};

// ------------------------------------------------------------------ roteador
const ROUTES = [
  [/^#?\/?$/, "overview", "#/"], [/^#\/pipelines\/(pl_[a-f0-9]+)$/, "pipeline", "#/pipelines"], [/^#\/pipelines$/, "pipelines", "#/pipelines"],
  [/^#\/aprovacoes$/, "approvals", "#/aprovacoes"], [/^#\/time$/, "team", "#/time"], [/^#\/apps$/, "apps", "#/apps"], [/^#\/modelos$/, "models", "#/modelos"],
  [/^#\/motor$/, "engine", "#/motor"], [/^#\/auditoria$/, "audit", "#/auditoria"],
];
let renderSeq = 0;
async function render() {
  const seq = ++renderSeq;
  const view = $("#view");
  const hash = location.hash || "#/";
  const [re, name, navHref] = ROUTES.find(([r]) => r.test(hash)) || ROUTES[0];
  document.querySelectorAll(".pmx-ico[data-hash], .pmx-mtab[data-hash]").forEach((el) => {
    if (el.getAttribute("data-hash") === navHref) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
  if (!KEY || !S.factory) {
    view.replaceChildren(...landing());
    return;
  }
  try {
    const m = hash.match(re);
    const out = await VIEWS[name](m && m[1]);
    if (seq !== renderSeq) return;
    view.replaceChildren(...[out].flat());
  } catch (e) {
    view.replaceChildren(section("bx-cream bx-section", h("h1", { class: "bx-h1" }, "Algo deu errado"), h("p", { class: "bx-prose" }, e.message)));
  }
}

async function refresh() {
  try {
    if (await load()) await render();
  } catch (e) {
    setStatus(false);
    toast(e.status === 401 ? "Chave de API inválida." : `Erro: ${e.message}`, true);
    S.factory = null;
    render();
  }
}

// ------------------------------------------------------------------ tempo real
let ws = null, wsTimer = null, pollTimer = null;
function connectStream() {
  if (!KEY || (ws && ws.readyState <= 1)) return;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/os/stream/*?key=${encodeURIComponent(KEY)}`);
  ws.onmessage = (m) => {
    if (m.data.includes('"event": "live"') || m.data.includes('"event":"live"')) return; // diário ao vivo: só o Polímata usa
    clearTimeout(wsTimer); wsTimer = setTimeout(refresh, 250);
  };
  ws.onclose = () => setTimeout(connectStream, 3000);
}
function poll() {
  clearInterval(pollTimer);
  pollTimer = setInterval(() => { if (KEY && S.factory && S.factory.running.length) refresh(); }, 2500);
}

// ------------------------------------------------------------------ monta o shell (trilho, header, nav inferior)
buildShell();

// ------------------------------------------------------------------ nova ideia
function openIdea() {
  $("#drawer").classList.add("bx-drawer--open");
  $("#drawer").setAttribute("aria-hidden", "false");
  $("#scrim").classList.add("bx-scrim--open");
  setTimeout(() => $("#idea-text").focus(), 50);
}
function closeIdea() {
  $("#drawer").classList.remove("bx-drawer--open");
  $("#drawer").setAttribute("aria-hidden", "true");
  $("#scrim").classList.remove("bx-scrim--open");
}
// "Nova ideia" abre o Polímata: a ideia vira uma sessão ao vivo do pipeline.
$("#open-idea").addEventListener("click", () => { location.hash = "#/polimata"; });
$("#close-idea").addEventListener("click", closeIdea);
$("#scrim").addEventListener("click", closeIdea);
document.addEventListener("keydown", (e) => e.key === "Escape" && closeIdea());
$("#idea-file").addEventListener("change", (e) => { const f = e.target.files[0]; $("#file-label").textContent = f ? f.name : "+ anexar mídia"; });
$("#ideaform").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!KEY) return toast("Informe a chave de API no topo.", true);
  const fd = new FormData();
  fd.append("text", $("#idea-text").value);
  const f = $("#idea-file").files[0];
  if (f) fd.append("file", f);
  try {
    const r = await api("/os/ideas", { method: "POST", body: fd });
    if ($("#idea-run").checked) await post(`/os/pipelines/${r.idea_id}/run`, {});
    $("#ideaform").reset();
    $("#file-label").textContent = "+ anexar mídia";
    closeIdea();
    toast(`Ideia recebida: ${r.idea_id}`);
    location.hash = `#/pipelines/${r.idea_id}`;
    await refresh();
  } catch (err) { toast(err.message, true); }
});

// ------------------------------------------------------------------ chave / papel
async function whoami() {
  try { S.meRole = (await api("/os/whoami")).role; } catch (_) { S.meRole = null; }
}
$("#apikey").value = KEY;
$("#keyform").addEventListener("submit", async (e) => {
  e.preventDefault();
  KEY = $("#apikey").value.trim();
  sessionStorage.setItem("baios_key", KEY);
  await whoami();
  if (wantsLogin()) location.hash = "#/";  // saiu da rota de escape
  await refresh();
  connectStream();
});
$("#apikey").addEventListener("change", () => $("#keyform").requestSubmit());
window.addEventListener("hashchange", () => { S.openArtifact = {}; render(); window.scrollTo(0, 0); });

// Sem chave salva: mostra a landing do Polímata (com "Entrar com chave de API").
// As rotas #/entrar, #/login e #/console continuam levando direto ao campo de chave.
function wantsLogin() {
  const h = (location.hash || "").replace(/^#\/?/, "");
  return h === "entrar" || h === "login" || h === "console";
}

(async () => {
  if (KEY) {
    await whoami();
    if (!S.meRole) toast("Sua chave de API não é mais válida. Confira a chave no topo.", true);
    await refresh();
    connectStream();
  } else {
    render();  // sem chave: mostra a landing do Polímata (hero + "Entrar com chave de API"), sem expulsar para fora
    return;
  }
  poll();
})();
