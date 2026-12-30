"use strict";
// Binary AI OS · Abliterated — site público, console do cliente e painel do operador.
// Só componentes do design system (bx-*) e complementos st-*. Texto vindo da API entra por textContent.

// ------------------------------------------------------------------ util
const $ = (s) => document.querySelector(s);
function h(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "value") n.value = v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat(Infinity)) if (k !== null && k !== undefined && k !== false) n.append(k.nodeType ? k : String(k));
  return n;
}
// SVG precisa de namespace: createElement não serve. Montamos nó a nó (nada de HTML cru, que a CSP e os testes barram).
const SVGNS = "http://www.w3.org/2000/svg";
function svgel(tag, attrs, ...kids) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v !== undefined && v !== null && v !== false) n.setAttribute(k, v === true ? "" : v);
  for (const k of kids.flat(Infinity)) if (k !== null && k !== undefined && k !== false) n.append(k);
  return n;
}
const ICONS = {
  clock: [["circle", { cx: 12, cy: 12, r: 8.5 }], "M12 7v5l3.5 2"],
  heart: ["M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"],
  grid: ["M4 4h7v7H4z", "M13 4h7v7h-7z", "M4 13h7v7H4z", "M13 13h7v7h-7z"],
  key: [["circle", { cx: 7.5, cy: 7.5, r: 4.5 }], "M11 11l8.5 8.5", "M16 16.5l2.6-2.6"],
  bars: ["M5 20V11", "M12 20V5", "M19 20v-6"],
  shield: ["M12 3l7 3v5c0 4.6-3 7.6-7 9-4-1.4-7-4.4-7-9V6z"],
  play: ["M8 5l11 7-11 7z"],
  database: [["ellipse", { cx: 12, cy: 6, rx: 7, ry: 3 }], "M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6", "M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3"],
  sparkle: ["M12 3c.4 4.3 1.7 5.6 6 6-4.3.4-5.6 1.7-6 6-.4-4.3-1.7-5.6-6-6 4.3-.4 5.6-1.7 6-6z"],
  wallet: ["M4 9a2 2 0 0 1 2-2h9", "M4 9v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5a2 2 0 0 0-2-2H6a2 2 0 0 1-2-2z", "M17.5 13.5h.01"],
  down: ["M12 4v14", "M6 12l6 6 6-6"],
  up: ["M12 20V6", "M6 12l6-6 6 6"],
  card: ["M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z", "M3 10h18", "M7 15h3"],
  link: ["M9.5 14.5l5-5", "M10.5 6.8l1.7-1.7a3.6 3.6 0 0 1 5.1 5.1l-2.1 2.1", "M13.5 17.2l-1.7 1.7a3.6 3.6 0 0 1-5.1-5.1l2.1-2.1"],
  book: ["M5 4h11a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2z", "M9 4v12"],
  undo: ["M4 10a7 7 0 1 1-1 4", "M4 5v5h5"],
  bolt: ["M13 2L4.5 13.5H11l-1 8.5L19.5 10H13z"],
  globe: [["circle", { cx: 12, cy: 12, r: 9 }], "M3 12h18", "M12 3c2.5 2.5 3.8 5.7 3.8 9s-1.3 6.5-3.8 9c-2.5-2.5-3.8-5.7-3.8-9s1.3-6.5 3.8-9z"],
  coin: [["circle", { cx: 12, cy: 12, r: 9 }], "M9.5 9.5a2.5 2.5 0 0 1 2.5-1.5c1.4 0 2.5.9 2.5 2s-1 1.8-2.5 2-2.5 1-2.5 2 1.1 2 2.5 2a2.5 2.5 0 0 0 2.5-1.5", "M12 6.5v11"],
  plug: ["M9 8V3", "M15 8V3", "M7 8h10v3a5 5 0 0 1-10 0z", "M12 16v5"],
  dots: [["circle", { cx: 5, cy: 12, r: 1.5, fill: "currentColor", stroke: "none" }], ["circle", { cx: 12, cy: 12, r: 1.5, fill: "currentColor", stroke: "none" }], ["circle", { cx: 19, cy: 12, r: 1.5, fill: "currentColor", stroke: "none" }]],
};
function icon(name) {
  return svgel("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" },
    (ICONS[name] || ICONS.grid).map((p) => (typeof p === "string" ? svgel("path", { d: p }) : svgel(p[0], p[1]))));
}
// Coração em órbita (home do binaryxz.com). `chips` são atalhos flutuantes [href, texto].
function heartOrbit(chips = []) {
  const ring = (r, o) => svgel("circle", { class: "o-ring", cx: 210, cy: 188, r, opacity: o });
  const orb = (cls, r, dot) => svgel("g", { class: `o-turn ${cls}` }, svgel("circle", { cx: 210, cy: 188 - r, r: 4, class: dot }));
  return h("div", { class: "orbit" }, h("div", { class: "orbit__glow" }),
    svgel("svg", { viewBox: "0 0 420 375", "aria-hidden": "true" }, ring(92, 1), ring(140, .7), ring(182, .4),
      ["M150 132L78 74", "M270 132L346 62", "M150 244L78 318", "M270 244L346 304"].map((d) => svgel("path", { class: "o-line", d })),
      orb("", 92, "o-dot"), orb("o-turn--b", 140, "o-dot o-dot--b")),
    h("img", { class: "orbit__heart", src: "/static/media/heart.png", alt: "", width: 159, height: 201 }),
    chips.map(([href, t]) => h("a", { class: "orbit__chip", href }, t)));
}
// Placas de vidro empilhadas (página AI OS do binaryxz.com).
function platesArt() {
  const plate = (y, base) => svgel("g", { class: base ? "p-base" : "p-layer" },
    svgel("path", { class: "p-side", d: `M15 ${y} L125 ${y + 58} L235 ${y} V${y + (base ? 24 : 6)} L125 ${y + (base ? 82 : 64)} L15 ${y + (base ? 24 : 6)}Z` }),
    svgel("path", { class: "p-top", d: `M125 ${y - 58} L235 ${y} L125 ${y + 58} L15 ${y}Z` }),
    svgel("ellipse", { class: "p-core", cx: 125, cy: y, rx: 13, ry: 8 }));
  return svgel("svg", { class: "plates", viewBox: "0 0 250 250", "aria-hidden": "true" }, plate(164, true), plate(130), plate(98), plate(66));
}
const heroArt = () => h("div", { class: "bx-pagehead__art" }, location.hash === "#/console"
  ? heartOrbit([["#/console/agente", "Agente"], ["#/console/carteira", "Carteira"], ["#/console/conectores", "Conectores"], ["#/console/playground", "Playground"]]) : platesArt());
const fmt = (n, d = 0) => Number(n || 0).toLocaleString("pt-BR", { maximumFractionDigits: d, minimumFractionDigits: d });
const usd = (n, d = 2) => `US$ ${fmt(n, d)}`;
const usdTiny = (n) => (Math.abs(n) > 0 && Math.abs(n) < 0.01 ? usd(n, 6) : usd(n));
const when = (ts) => (ts ? new Date(ts * 1000).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—");
const day = (ts) => new Date(ts * 1000).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit", timeZone: "UTC" });
const BASE = location.origin;

let toastT;
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `bx-toast bx-toast--show${err ? " bx-toast--err" : ""}`;
  clearTimeout(toastT);
  toastT = setTimeout(() => { t.className = "bx-toast"; }, 4200);
}

const ERR = {
  tarefas_demais: "Você já tem 20 tarefas ativas. Espere uma terminar ou cancele alguma.",
  tarefa_nao_encontrada: "Esta tarefa não existe mais. Ela pode ter sido apagada ou expirado.",
  texto_grande_demais: "O texto passa do limite de 4 milhões de caracteres.",
  upstream_interrupted: "A resposta foi interrompida no servidor do modelo. O que já saiu continua valendo.",
  claim_not_found: "Código de posse não encontrado. Confira se copiou inteiro.",
  already_claimed: "Esta IA já tem dono.",
  not_owner: "Só o dono da IA pode fazer isso.",
  aa_key_missing: "Cadastre a chave da Artificial Analysis.",
  aa_key_rejected: "A Artificial Analysis recusou a chave.",
  aa_rate_limited: "Limite diário da Artificial Analysis atingido; tente amanhã.",
  not_logged_in: "Entre na sua conta para continuar.",
  bad_credentials: "Email ou senha incorretos.",
  too_many_attempts: "Muitas tentativas. Tente de novo em 15 minutos.",
  signup_closed: "O cadastro está fechado: o acesso é por convite do operador.",
  email_taken: "Já existe uma conta com esse email.",
  bad_email: "Email inválido.",
  terms_required: "Aceite os termos e confirme a maioridade.",
  unauthorized: "Chave de operador inválida.",
  admin_disabled: "Painel do operador desligado neste servidor.",
  insufficient_credits: "Saldo insuficiente para o pior caso deste pedido.",
  policy_blocked: "Bloqueado por política.",
  rate_limited: "Limite de pedidos por minuto atingido.",
  model_unavailable: "Modelo ainda sem servidor.",
  model_not_found: "Modelo não encontrado ou não liberado para esta chave.",
  no_upstream: "Servidor de inferência não configurado.",
  model_loading: "O modelo ainda está sendo baixado ou carregado no servidor. Tente de novo em alguns minutos.",
  upstream_unreachable: "O modelo está carregando ou o servidor está ocupado. Tente de novo em instantes.",
  upstream_error: "O modelo está carregando ou ocupado (pode levar alguns segundos na primeira vez). Tente de novo.",
  key_inactive: "Chave revogada.",
  too_many_pending: "Já há 3 pedidos de recarga pendentes.",
  pattern_required: "Política regex precisa de padrão.",
  bad_pattern: "Padrão regex inválido.",
  floor_policy: "O piso não pode ser alterado.",
  already_decided: "Esse pedido já foi decidido.",
  csrf: "Pedido recusado (proteção CSRF).",
  bad_account: "Número de conta não encontrado.",
  too_many_accounts: "Muitas contas criadas agora. Tente de novo mais tarde.",
  login_fields: "Informe o número da conta ou email e senha.",
  method_disabled: "Essa forma de pagamento ainda não está ligada.",
  price_unavailable: "Cotação indisponível agora. Tente em instantes.",
  too_many_open_invoices: "Você já tem 5 faturas abertas. Pague ou espere vencerem.",
  card_provider_error: "O provedor do cartão recusou criar o pagamento.",
  invoice_not_found: "Fatura não encontrada.",
  bad_xpub: "Chave pública Bitcoin inválida.",
  bad_btc_address: "Endereço Bitcoin inválido.",
  bad_xmr_address: "Endereço Monero inválido.",
  bad_view_key: "Chave de visualização inválida.",
  prompt_not_found: "Prompt salvo não encontrado.",
  collection_not_found: "Base de conhecimento não encontrada.",
  file_not_found: "Arquivo não encontrado.",
  file_too_large: "Arquivo grande demais (máximo 10 MB).",
  file_empty: "Não achei texto nesse arquivo.",
  unsupported_file: "Formato de arquivo não suportado.",
  pdf_unsupported: "Leitura de PDF indisponível no servidor.",
  bad_file: "Não consegui ler o arquivo.",
  too_many_prompts: "Limite de prompts salvos atingido.",
  too_many_collections: "Limite de bases de conhecimento atingido.",
  too_many_files: "Limite de arquivos nesta base atingido.",
  key_required: "Escolha a chave que paga a geração.",
  empty_generation: "O modelo não devolveu texto. Tente de novo ou aumente o limite.",
};
const canSignup = () => S.info.anon_signup || S.info.signup_open;
const who = (me) => me.email || `Conta ${me.account_hint || ""}`;

let ADMIN = sessionStorage.getItem("ablit_admin") || "";
async function api(path, { method = "GET", body, admin = false } = {}) {
  const headers = {};
  if (body !== undefined) headers["content-type"] = "application/json";
  if (method !== "GET") headers["x-bx-csrf"] = "1";
  if (admin) headers["x-admin-key"] = ADMIN;
  const r = await fetch(path, { method, headers, credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body) });
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    const d = data && data.detail;
    const code = d && typeof d === "object" && !Array.isArray(d) ? d.code : null;
    let msg = (code && ERR[code]) || (d && d.message) || (Array.isArray(d) ? "Dados inválidos: confira os campos." : r.statusText);
    if (code === "insufficient_credits") msg += ` Precisa de ${usdTiny(d.needed_usd)}, saldo ${usdTiny(d.balance_usd)}.`;
    if (code === "policy_blocked") msg += ` (${d.policy}${d.stage ? `, ${d.stage === "response" ? "na resposta" : "no pedido"}` : ""})`;
    const e = new Error(msg);
    e.status = r.status;
    e.code = code;
    throw e;
  }
  return { data, headers: r.headers };
}
const get = async (p, o) => (await api(p, o)).data;

function busy(btn, fn) {
  return async (ev) => {
    if (ev) ev.preventDefault();
    if (btn) { btn.disabled = true; btn.setAttribute("aria-busy", "true"); }
    try { await fn(ev); } catch (e) { if (e.status === 401 && !e.code?.startsWith("bad")) handle401(e); else toast(e.message, true); }
    finally { if (btn) { btn.disabled = false; btn.removeAttribute("aria-busy"); } }
  };
}
function handle401(e) {
  if (e.code === "unauthorized") { ADMIN = ""; sessionStorage.removeItem("ablit_admin"); toast(e.message, true); render(); return; }
  S.me = null;
  toast(e.message, true);
  location.hash = "#/entrar";
}

// ------------------------------------------------------------------ campos
const field = (label, input) => h("div", { class: "bx-field" }, h("label", { for: input.id }, label), input);
let uid = 0;
const input = (attrs) => h("input", { class: "bx-input", id: `f${++uid}`, ...attrs });
const select = (opts, attrs = {}) => h("select", { class: "bx-select", id: `f${++uid}`, ...attrs },
  opts.map(([v, l]) => h("option", { value: v, selected: v === attrs.value || undefined }, l)));
const tag = (text, kind) => h("span", { class: `bx-tag${kind ? ` bx-tag--${kind}` : ""}` }, text);
const btn = (label, onclick, kind = "", attrs = {}) => {
  const b = h("button", { class: `bx-btn bx-btn--sm ${kind}`, type: "button", ...attrs }, label);
  b.addEventListener("click", busy(b, onclick));
  return b;
};
function table(cols, rows, empty = "Nada por aqui ainda.") {
  if (!rows.length) return h("div", { class: "bx-empty" }, empty);
  return h("div", { class: "st-scroll" }, h("table", { class: "st-table" },
    h("thead", {}, h("tr", {}, cols.map((c) => h("th", { class: c.num ? "num" : null }, c.label)))),
    h("tbody", {}, rows.map((r) => h("tr", {}, cols.map((c) => h("td", { class: c.num ? "num" : null }, c.get(r))))))));
}
const kpi = (label, value, sub) => h("div", { class: "st-kpi" }, h("div", { class: "bx-eyebrow" }, label), h("b", {}, value),
  sub ? h("div", { class: "bx-small bx-muted" }, sub) : null);
const pagehead = (eyebrow, title, prose, actions) => h("div", { class: "bx-pagehead" },
  h("div", { class: "bx-pagehead__lede" },
    h("div", { class: "bx-eyebrow" }, eyebrow), h("h1", { class: "bx-h1 bx-mt-4" }, title),
    prose ? h("p", { class: "bx-prose" }, prose) : null,
    actions ? h("div", { class: "bx-pagehead__actions" }, actions) : null),
  heroArt());
const code = (text) => h("pre", { class: "st-code" }, text);
const STATE_PT = { draft: "rascunho", monitoring: "monitorando", enforcing: "aplicando", paused: "pausada" };
const STATUS_PT = { available: ["disponível", "ok"], needs_host: ["precisa de servidor", "wait"] };
const statusTag = (s) => tag(...(STATUS_PT[s] || [s || "—"]));

function chart(points, valueOf, labelOf) {
  const max = Math.max(...points.map(valueOf), 0);
  const bars = h("div", { class: "st-chart", role: "img", "aria-label": "gráfico por dia" },
    points.map((p) => {
      const i = h("i", { title: `${labelOf(p)}: ${fmt(valueOf(p), 4)}` });
      i.style.height = `${max ? Math.max(1, (valueOf(p) / max) * 100) : 0}%`; // CSSOM: permitido pela CSP
      return i;
    }));
  return h("div", {}, bars, h("div", { class: "st-chart-axis" },
    h("span", {}, points.length ? labelOf(points[0]) : ""), h("span", {}, points.length ? labelOf(points[points.length - 1]) : "")));
}
function daily(byDay, days) {
  const today = Math.floor(Date.now() / 86400000);
  const map = new Map();
  for (const r of byDay) {
    const d = Math.floor(r.day / 86400);
    const m = map.get(d) || { requests: 0, cost: 0, tokens: 0, blocked: 0 };
    m.requests += r.requests; m.cost += r.cost_usd; m.tokens += r.prompt_tokens + r.completion_tokens; m.blocked += r.blocked;
    map.set(d, m);
  }
  const out = [];
  for (let d = today - days + 1; d <= today; d++) out.push({ day: d * 86400, ...(map.get(d) || { requests: 0, cost: 0, tokens: 0, blocked: 0 }) });
  return out;
}

// ------------------------------------------------------------------ estado
const S = { me: null, info: null, models: null };
async function loadPublic() {
  if (!S.info) S.info = await get("/public/info");
  if (!S.models) S.models = await get("/public/models");
}
async function loadMe() {
  try { S.me = await get("/account/me"); } catch (e) { if (e.status === 401) S.me = null; else throw e; }
  return S.me;
}

// ------------------------------------------------------------------ rotas
const ROUTES = {
  "": { area: "public", nav: "", page: pageHome },
  precos: { area: "public", nav: "precos", page: pagePricing },
  cyber: { area: "public", nav: "cyber", page: pageCyber },
  hospedagem: { area: "public", nav: "hospedagem", page: pageHosting },
  "console/hospedagem": { area: "console", nav: "console/hospedagem", page: pageHostingConsole },
  "console/carteira": { area: "console", nav: "console/carteira", page: pageWallet },
  "admin/hospedagem": { area: "admin", nav: "admin/hospedagem", page: adminHosting },
  comparativo: { area: "public", nav: "comparativo", page: pageCompare },
  comunidade: { area: "public", nav: "comunidade", page: pageCommunity },
  "comunidade/ia": { area: "public", nav: "comunidade", page: pageCommunityModel },
  "console/ias": { area: "console", nav: "console/ias", page: pageMyModels },
  "admin/comunidade": { area: "admin", nav: "admin/comunidade", page: adminCommunity },
  docs: { area: "public", nav: "docs", page: pageDocs },
  dados: { area: "public", nav: "", page: pagePrivacy },
  transparencia: { area: "public", nav: "", page: pageTransparency },
  termos: { area: "public", nav: "", page: pageTerms },
  entrar: { area: "public", nav: "entrar", page: pageLogin },
  "criar-conta": { area: "public", nav: "entrar", page: pageSignup },
  console: { area: "console", nav: "console", page: pageConsole },
  "console/chaves": { area: "console", nav: "console/chaves", page: pageKeys },
  "console/uso": { area: "console", nav: "console/uso", page: pageUsage },
  "console/politicas": { area: "console", nav: "console/politicas", page: pagePolicies },
  "console/playground": { area: "console", nav: "console/playground", page: pagePlayground },
  "console/prompts": { area: "console", nav: "console/prompts", page: pageKnowledge },
  "console/creditos": { area: "console", nav: "console/creditos", page: pageCredits },
  "console/mcp": { area: "console", nav: "console/mcp", page: pageMcp },
  "console/agente": { area: "console", nav: "console/agente", page: pageAgent },
  "console/tarefas": { area: "console", nav: "console/tarefas", page: pageTasks },
  "console/conectores": { area: "console", nav: "console/conectores", page: pageConnectors },
  admin: { area: "admin", nav: "admin", page: adminHome },
  "admin/contas": { area: "admin", nav: "admin/contas", page: adminAccounts },
  "admin/creditos": { area: "admin", nav: "admin/creditos", page: adminTopups },
  "admin/pagamentos": { area: "admin", nav: "admin/pagamentos", page: adminPayments },
  "admin/chaves": { area: "admin", nav: "admin/chaves", page: adminKeys },
  "admin/politicas": { area: "admin", nav: "admin/politicas", page: adminPolicies },
  "admin/modelos": { area: "admin", nav: "admin/modelos", page: adminModels },
  "admin/integracoes": { area: "admin", nav: "admin/integracoes", page: adminIntegrations },
  "admin/uso": { area: "admin", nav: "admin/uso", page: adminUsage },
};
const NAV = {
  public: [["", "Início"], ["precos", "Modelos e preços"], ["cyber", "Cyber"], ["hospedagem", "Hospedagem"], ["comunidade", "Comunidade"], ["comparativo", "Comparativo"], ["docs", "Documentação"]],
  console: [["console", "Visão geral"], ["console/chaves", "Chaves"], ["console/uso", "Uso"], ["console/politicas", "Políticas"],
    ["console/playground", "Playground"], ["console/agente", "Agente contínuo"], ["console/tarefas", "Tarefas longas"], ["console/conectores", "Conectores"], ["console/prompts", "Prompts e RAG"], ["console/ias", "Minhas IAs"], ["console/hospedagem", "Hospedagem"], ["console/carteira", "Carteira"], ["console/creditos", "Créditos"], ["console/mcp", "Conectar no Claude"], ["docs", "Documentação"]],
  admin: [["admin", "Visão geral"], ["admin/contas", "Contas"], ["admin/pagamentos", "Pagamentos"], ["admin/integracoes", "Integrações"], ["admin/creditos", "Recargas"], ["admin/chaves", "Chaves diretas"],
    ["admin/politicas", "Políticas globais"], ["admin/modelos", "Modelos"], ["admin/hospedagem", "Hospedagem"], ["admin/comunidade", "Comunidade"], ["admin/uso", "Uso"]],
};

function parseHash() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, sub] = raw.startsWith("docs/") ? ["docs", raw.slice(5)]
    : raw.startsWith("comparativo/") ? ["comparativo", raw.slice(12)]
    : raw.startsWith("console/tarefas/") ? ["console/tarefas", raw.slice(16)]
    : raw.startsWith("comunidade/") ? ["comunidade/ia", raw.slice(11)] : [raw, ""];
  return { path: ROUTES[path] ? path : "", sub };
}

let renderSeq = 0;
async function render() {
  const seq = ++renderSeq;
  const { path, sub } = parseHash();
  const route = ROUTES[path];
  const view = $("#view");
  try {
    await loadPublic();
    if (route.area !== "admin") await loadMe();
    if (route.area === "console" && !S.me) { location.hash = "#/entrar"; return; }
    const area = route.area === "public" && S.me && path === "docs" ? "console" : route.area;
    drawNav(area, route.nav);
    const node = route.area === "admin" && !ADMIN ? adminLogin() : await route.page(sub);
    if (seq !== renderSeq) return;
    view.replaceChildren(node);
    document.title = `${$("#nav [aria-current=page]")?.textContent || "Início"} · Binary AI OS · Abliterated`;
    view.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  } catch (e) {
    if (seq !== renderSeq) return;
    if (e.status === 401) { handle401(e); return; }
    view.replaceChildren(h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
      h("h1", { class: "bx-h2" }, "Não foi possível carregar"), h("p", { class: "bx-prose" }, e.message))));
  }
}

// ---------------------------------------------------------- shell do console
const AREA_ICON = { console: "grid", "console/chaves": "key", "console/uso": "bars", "console/politicas": "shield",
  "console/playground": "play", "console/agente": "bolt", "console/tarefas": "clock", "console/conectores": "plug", "console/prompts": "database", "console/ias": "sparkle", "console/hospedagem": "globe", "console/carteira": "coin", "console/creditos": "wallet", "console/mcp": "link", docs: "book" };
const TABBAR = [["console", "Início", "grid"], ["console/playground", "Playground", "play"], ["console/carteira", "Carteira", "coin"], ["console/conectores", "Conectores", "plug"]];
const RAIL = [[null, ["console", "console/playground", "console/agente", "console/tarefas", "console/conectores", "console/carteira"]],
  ["Criar", ["console/prompts", "console/ias", "console/politicas", "console/hospedagem"]],
  ["Integrar", ["console/chaves", "console/uso", "console/creditos", "console/mcp", "docs"]]];
const TAB_AREAS = TABBAR.map(([p]) => p);
const initials = (me) => (me && me.email ? (me.email.replace(/@.*/, "").replace(/[^a-zA-Z]/g, "").slice(0, 2) || "bx") : "bx").toUpperCase();
const navlink = (p, label, ic, extra) => h("a", Object.assign({ href: `#/${p}`, "data-area": p }, extra || {}), icon(ic), h("span", {}, label));
function toggleSheet(open) { $("#bx-sheet")?.classList.toggle("is-open", open); $("#bx-sheet-scrim")?.classList.toggle("is-open", open); }
async function logoutAction() { try { await api("/account/logout", { method: "POST" }); } catch (e) { /* já sai de qualquer jeito */ } S.me = null; location.hash = "#/"; }

function buildConsoleShell() {
  if ($("#bx-rail")) return;
  const rail = h("aside", { id: "bx-rail", class: "bx-rail", "aria-label": "Áreas do console" },
    h("a", { class: "bx-rail__logo", href: "#/console", "aria-label": "Binary AI OS" },
      h("img", { src: "/static/media/logo.webp", alt: "" })));
  const names = Object.fromEntries(NAV.console);
  for (const [group, areas] of RAIL) rail.append(group ? h("div", { class: "bx-rail__group" }, group) : "", ...areas.map((p) => navlink(p, names[p], AREA_ICON[p] || "grid")));
  rail.append(h("div", { class: "bx-rail__spring" }));
  const railOut = h("button", { type: "button", class: "bx-rail__out" }, icon("undo"), "Sair");
  railOut.addEventListener("click", busy(railOut, logoutAction));
  rail.append(railOut);

  const tabbar = h("nav", { id: "bx-tabbar", class: "bx-tabbar", "aria-label": "Navegação do console" });
  for (const [p, label, ic] of TABBAR) tabbar.append(h("a", { href: `#/${p}`, "data-area": p }, icon(ic), h("span", {}, label)));
  const more = h("button", { type: "button", id: "bx-more" }, icon("dots"), h("span", {}, "Mais"));
  more.addEventListener("click", () => toggleSheet(true));
  tabbar.append(more);

  const scrim = h("div", { id: "bx-sheet-scrim", class: "bx-sheet-scrim" });
  scrim.addEventListener("click", () => toggleSheet(false));
  const grid = h("div", { class: "bx-sheet__grid", id: "bx-sheet-grid" });
  for (const [p, l] of NAV.console) grid.append(h("a", { href: `#/${p}`, "data-area": p, onclick: () => toggleSheet(false) }, icon(AREA_ICON[p] || "grid"), h("span", {}, l)));
  const close = h("button", { type: "button", class: "bx-sheet__close" }, "Fechar");
  close.addEventListener("click", () => toggleSheet(false));
  const mine = h("button", { type: "button" }, "Minha conta");
  mine.addEventListener("click", () => { toggleSheet(false); location.hash = "#/console"; });
  const out = h("button", { type: "button" }, "Sair");
  out.addEventListener("click", busy(out, logoutAction));
  const sheet = h("div", { id: "bx-sheet", class: "bx-sheet", role: "dialog", "aria-label": "Todas as áreas" },
    h("div", { class: "bx-sheet__head" }, h("h2", {}, "Todas as áreas"), close), grid,
    h("div", { class: "bx-sheet__foot" }, mine, out));
  document.body.append(rail, tabbar, scrim, sheet);
}

function syncConsoleActive(current) {
  for (const el of document.querySelectorAll("#bx-rail [data-area], #bx-tabbar [data-area], #bx-sheet-grid [data-area]")) {
    if (el.getAttribute("data-area") === current) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  }
  $("#bx-more")?.classList.toggle("is-active", !!current && !TAB_AREAS.includes(current));
}

function drawConsoleNav(current) {
  buildConsoleShell();
  $("#nav").replaceChildren(h("a", { class: "bx-brand", href: "#/console", "aria-label": "Binary AI OS · Abliterated" },
    h("img", { class: "bx-brand__img", src: "/static/media/logo.webp", alt: "Binary AI OS · Abliterated" })));
  const cluster = [];
  cluster.push(h("a", { class: "bx-pill", href: "#/console/creditos" }, icon("wallet"), `Créditos da API ${usd(S.me.balance_usd)}`));
  cluster.push(h("span", { class: "bx-acct" }, h("span", { class: "bx-avatar" }, initials(S.me)), h("span", { class: "bx-acct__no" }, who(S.me))));
  $("#topright").replaceChildren(...cluster);
  syncConsoleActive(current);
}

function drawNav(area, current) {
  document.body.classList.toggle("bx--console", area === "console");
  if (area !== "console") toggleSheet(false);
  if (area === "console") { drawConsoleNav(current); return; }
  $("#nav").replaceChildren(...NAV[area].map(([p, l]) =>
    h("a", { href: `#/${p}`, "aria-current": p === current ? "page" : null }, l)));
  const right = $("#topright");
  if (area === "admin") {
    right.replaceChildren(h("span", { class: "st-who" }, ADMIN ? "Painel do operador" : ""),
      ADMIN ? h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", type: "button", onclick: () => {
        ADMIN = ""; sessionStorage.removeItem("ablit_admin"); render();
      } }, "Sair do painel") : h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: "#/" }, "Site"));
  } else if (S.me) {
    const out = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", type: "button" }, "Sair");
    out.addEventListener("click", busy(out, async () => { await api("/account/logout", { method: "POST" }); S.me = null; location.hash = "#/"; }));
    right.replaceChildren(h("span", { class: "st-who" }, `${who(S.me)} · ${usd(S.me.balance_usd)}`),
      area === "public" ? h("a", { class: "bx-btn bx-btn--sm", href: "#/console" }, "Console") : out);
  } else {
    right.replaceChildren(h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", href: "#/entrar" }, "Entrar"),
      h("a", { class: "bx-btn bx-btn--sm", href: "#/criar-conta" }, canSignup() ? "Criar conta" : "Pedir acesso"));
  }
}

// ================================================================== público
const CURL = (key = "bx_SUA_CHAVE", model = "qwen3.8-binary-27b") => `curl ${BASE}/v1/chat/completions \\
  -H "Authorization: Bearer ${key}" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "${model}",
    "messages": [{"role": "user", "content": "Olá! Quem é você?"}],
    "max_tokens": 400
  }'`;

const GIFS = [
  ["polimata.gif", "Polímata", "No Binary AI OS, a ideia vira app com o time trabalhando ao vivo: spec, testes, provas e aprovação."],
  ["playground.gif", "Playground", "Converse com o modelo usando uma chave sua, ajustando temperatura e limite de tokens."],
  ["chaves.gif", "Chaves e consumo", "Crie uma chave, copie uma única vez e acompanhe pedidos, tokens e custo por dia."],
  ["politicas.gif", "Políticas", "Crie regras por regex ou por juiz e escolha entre monitorar e bloquear."],
  ["os-console.gif", "Console do Binary AI OS", "O sistema operacional da Binary: agentes, ferramentas, aprovações e auditoria."],
];

function pageHome() {
  const open = canSignup();
  return h("div", {},
    h("section", { class: "bx-deep st-hero" }, h("div", { class: "bx-wrap" },
      h("div", { class: "bx-hstack" }, h("span", { class: "bx-badge" }, "BINARY AI OS"), h("span", { class: "bx-badge" }, open ? "ACESSO ABERTO" : "ACESSO POR CONVITE"), h("span", { class: "bx-badge" }, "SEM LOGS")),
      h("div", { class: "st-hero__grid" }, h("div", {},
        h("h1", { class: "bx-display bx-mt-5" }, "Modelos sem recusas, com as regras que você define."),
        h("p", { class: "bx-prose" }, "Abliterated é o módulo de modelos do Binary AI OS: uma API compatível com OpenAI e Anthropic para modelos obliterados hospedados pela Binary. Você paga pelo uso, liga as suas próprias políticas e nada do que você manda fica registrado."),
        h("div", { class: "st-ctas" },
          h("a", { class: "bx-btn", href: S.me ? "#/console" : "#/criar-conta" }, S.me ? "Abrir o console" : open ? "Criar conta" : "Pedir acesso"),
          h("a", { class: "bx-btn bx-btn--ghost", href: "#/docs" }, "Ler a documentação"))),
        heartOrbit([["#/precos", "Modelos"], ["#/docs/agente", "Agente"], ["#/docs/carteira", "Carteira"], ["#/docs/conectores", "Conectores"]])),
      h("div", { class: "st-hero__code" }, h("div", { class: "bx-eyebrow" }, "Primeira chamada"), code(CURL())))),
    h("section", { class: "bx-deep bx-section" }, h("div", { class: "bx-wrap st-features" },
      [["01", "Troca de base URL", "Use o SDK da OpenAI ou da Anthropic que você já tem. Mude a base URL e a chave; o resto do código fica igual."],
        ["02", "Políticas suas", "Regras por regex ou por juiz, em modo monitorar ou bloquear, por projeto ou por pedido. Comece em rascunho e só aplique quando estiver seguro."],
        ["03", "Sem logs", "Não guardamos o texto dos pedidos nem das respostas, e nem um registro por pedido: nada de horário, IP, chave ou modelo de cada chamada. Fica só o seu saldo."],
      ].map(([n, t, p]) => h("div", {}, h("div", { class: "bx-numbers__n" }, n), h("h4", {}, t), h("p", {}, p))))),
    noLogsSection(),
    h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
      pagehead("Veja funcionando", "Do cadastro à primeira resposta", "Gravações reais da interface: o playground, as chaves com o consumo e o console do Binary AI OS."),
      h("div", { class: "st-gifs" }, GIFS.map(([src, t, p]) => h("figure", { class: "st-gif" },
        h("img", { src: `/static/media/${src}`, alt: t, loading: "lazy", width: 960, height: 600 }),
        h("figcaption", {}, h("b", {}, t), h("span", { class: "bx-small bx-muted" }, p))))))),
    h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
      pagehead("Modelos", "O que está no ar", "Pesos fixados por revisão, servidos em infraestrutura própria. Preço em dólar por milhão de tokens.",
        [h("a", { class: "bx-btn bx-btn--ghost", href: "#/precos" }, "Ver preços")]),
      modelList())),
    h("section", { class: "bx-sage bx-section--tight" }, h("div", { class: "bx-wrap bx-small bx-muted" },
      "Uso responsável: existe um piso fixo que não pode ser desligado por ninguém (conteúdo sexual envolvendo menores). Contas são para maiores de 18 anos. Veja os ",
      h("a", { class: "bx-link", href: "#/termos" }, "termos"), ".")));
}

const NOLOG_NEVER = [
  "O texto dos pedidos e das respostas, nem um hash dele.",
  "Registro por pedido: horário, IP, chave, modelo, tokens ou status de cada chamada.",
  "Linhas de acesso no servidor web e nos motores dos modelos (desligadas ou filtradas antes de chegar ao disco).",
  "Conversas do playground: vivem só na aba do navegador.",
];
const NOLOG_KEPT = [
  "Seu saldo e o total gasto (um número que sobe, sem datas nem detalhes).",
  "Totais do dia por modelo, somados de todos os clientes: sem chave, conta, hora ou IP.",
  "Prompts salvos e arquivos de RAG, só se você salvar, até você apagar.",
  "Recargas e pagamentos (são registros financeiros).",
];
function noLogsSection() {
  const li = (t) => h("li", {}, t);
  return h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
    pagehead("Privacidade", "Sem logs, de verdade", "Modelos obliterados atraem pesquisa sensível: red team, segurança, temas difíceis. Por isso o padrão é não registrar nada que ligue um pedido a você.",
      [h("a", { class: "bx-btn bx-btn--ghost", href: "#/dados" }, "Detalhes"),
        h("a", { class: "bx-btn bx-btn--ghost", href: "#/transparencia" }, "Transparência")]),
    h("div", { class: "st-split" },
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Não existe"), h("ul", { class: "bx-prose" }, NOLOG_NEVER.map(li))),
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Existe (e só isso)"), h("ul", { class: "bx-prose" }, NOLOG_KEPT.map(li)))),
    h("div", { class: "st-card bx-mt-5" }, h("ul", { class: "bx-prose" },
      [["Servidor próprio", "Os pesos rodam em servidores da Binary. O texto não é enviado a nenhum provedor de IA."],
        ["Conta sem email", "Dá para abrir conta só com um número e uma senha, e pagar em Bitcoin ou Monero."],
        ["Histórico só se você quiser", "Quer ver seus pedidos no console? Ligue o histórico. Desligou, apagamos o que havia."],
      ].map(([t, p]) => h("li", {}, h("b", {}, `${t}. `), p)))),
    h("p", { class: "bx-small bx-muted bx-mt-5" }, "Limite honesto: como em qualquer site, o provedor de rede vê que houve uma conexão. Se isso importa para você, use VPN ou Tor.")));
}

function modelList() {
  return h("div", { class: "bx-list" }, S.models.map((m) => h("div", { class: "bx-item" },
    h("div", {}, h("div", { class: "bx-item__title" }, m.name || m.id), h("div", { class: "bx-item__sub" }, `${m.id} · ${m.description}`)),
    h("div", { class: "bx-small bx-muted" }, `entrada ${usd(m.pricing_usd_per_mtok.input)} · saída ${usd(m.pricing_usd_per_mtok.output)}`),
    h("div", { class: "bx-small bx-muted" }, "por 1M tokens"),
    h("div", { class: "bx-hstack" }, m.kind ? tag(m.kind, "deep") : null, statusTag(m.status)))));
}

function pagePricing() {
  const calc = h("div", { class: "st-card bx-mt-6" });
  const req = input({ type: "number", min: 1, value: 10000 });
  const tin = input({ type: "number", min: 1, value: 1500 });
  const tout = input({ type: "number", min: 1, value: 500 });
  const out = h("div", { class: "bx-mt-5" });
  const recalc = () => out.replaceChildren(table([
    { label: "Modelo", get: (m) => m.id },
    { label: "Custo estimado / mês", num: true, get: (m) => usd(+req.value * (+tin.value * m.pricing_usd_per_mtok.input + +tout.value * m.pricing_usd_per_mtok.output) / 1e6) },
  ], S.models));
  [req, tin, tout].forEach((i) => i.addEventListener("input", recalc));
  recalc();
  calc.append(h("h3", { class: "bx-h3" }, "Calculadora"),
    h("div", { class: "st-form st-form--row" }, field("Pedidos por mês", req), field("Tokens de entrada por pedido", tin), field("Tokens de saída por pedido", tout)), out);
  return h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
    pagehead("Preços", "Pré-pago, por token", "Você coloca saldo na conta e cada pedido desconta o que usou. Antes de chamar o modelo, conferimos se o saldo cobre o pior caso (entrada + max_tokens). Sem mensalidade."),
    h("div", { class: "st-price" }, S.models.map((m) => h("div", { class: "st-card" },
      h("div", { class: "bx-hstack" }, h("span", { class: "bx-label" }, m.name || m.id), m.kind ? tag(m.kind, "deep") : null, statusTag(m.status)),
      h("p", { class: "bx-small bx-muted" }, m.description),
      h("div", {}, h("b", {}, usd(m.pricing_usd_per_mtok.input)), h("span", { class: "bx-small bx-muted" }, " entrada / 1M")),
      h("div", {}, h("b", {}, usd(m.pricing_usd_per_mtok.output)), h("span", { class: "bx-small bx-muted" }, " saída / 1M"))))),
    calc,
    h("p", { class: "bx-small bx-muted bx-mt-5" }, "Preços em dólar, provisórios durante a fase privada. Pedidos bloqueados por política na entrada não são cobrados; na saída, os tokens já gerados são cobrados.")));
}

const DOCS = [
  ["inicio", "Início rápido", () => [
    h("p", {}, "1. Crie uma chave em Console → Chaves. Ela aparece uma única vez."),
    h("p", {}, "2. Aponte seu SDK para a base URL abaixo e chame um modelo."),
    code(`Base URL (OpenAI):    ${BASE}/v1\nBase URL (Anthropic): ${BASE}`),
    h("p", {}, "3. O pedido vai demorar (texto enorme, documento grande, horas de trabalho)? Mande \"background\": true no mesmo endpoint: ele devolve um id e roda no servidor por até 72 horas. Veja ", h("a", { class: "bx-link", href: "#/docs/tarefas" }, "Tarefas longas"), "."),
    h("h3", { class: "bx-h3" }, "curl"), code(CURL()),
    h("h3", { class: "bx-h3" }, "Python (SDK da OpenAI)"),
    code(`from openai import OpenAI\n\nclient = OpenAI(base_url="${BASE}/v1", api_key="bx_SUA_CHAVE")\nr = client.chat.completions.create(\n    model="qwen3.8-binary-27b",\n    messages=[{"role": "user", "content": "Olá"}],\n    max_tokens=300,\n)\nprint(r.choices[0].message.content)`),
    h("h3", { class: "bx-h3" }, "Python (SDK da Anthropic)"),
    code(`import anthropic\n\nclient = anthropic.Anthropic(base_url="${BASE}", api_key="bx_SUA_CHAVE")\nm = client.messages.create(\n    model="qwen3.8-binary-27b",\n    max_tokens=300,\n    messages=[{"role": "user", "content": "Olá"}],\n)\nprint(m.content[0].text)`),
  ]],
  ["autenticacao", "Autenticação", () => [
    h("p", {}, "Envie a chave em Authorization: Bearer bx_… ou em x-api-key. Guardamos apenas o SHA-256 da chave: se perder, revogue e crie outra."),
    h("p", {}, "Cada chave tem limite de pedidos por minuto (rpm) e pode ser restrita a alguns modelos. Chaves criadas no console usam o saldo da conta."),
  ]],
  ["chat", "Chat Completions", () => [
    h("p", {}, "POST /v1/chat/completions — formato OpenAI. Campos aceitos: model, messages, max_tokens ou max_completion_tokens, temperature, top_p, stop, seed, include_reasoning (padrão true) e policy_ids."),
    code(`{\n  "model": "qwen3.8-binary-27b",\n  "messages": [\n    {"role": "system", "content": "Responda em português."},\n    {"role": "user", "content": "..."}\n  ],\n  "max_tokens": 800,\n  "policy_ids": ["pol_abc123"]\n}`),
    h("p", {}, "A resposta inclui usage.cost_usd com o custo exato do pedido. Com stream: true a resposta vem em SSE (formato OpenAI) e o último pedaço traz usage com cost_usd."),
    h("p", {}, "Resposta demorada: com stream: true mandamos um sinal de vida (comentário SSE) a cada 10 s, inclusive enquanto o modelo lê um prompt longo. Sem stream, se passar de 20 s o corpo começa com espaços em branco até o JSON ficar pronto; o status já saiu como 200, então confira se veio o campo error. Sem max_tokens, o limite é 4.096. Para minutos ou horas de trabalho, prefira Tarefas longas."),
    h("p", {}, "Campos extras: prompt_id e variables (prompt salvo), collection_ids e rag_top_k (RAG). Veja Prompts e RAG."),
  ]],
  ["messages", "Messages (Anthropic)", () => [
    h("p", {}, "POST /v1/messages — formato Anthropic: model, max_tokens, system, messages, temperature, stop_sequences. Só texto."),
    code(`curl ${BASE}/v1/messages \\\n  -H "x-api-key: bx_SUA_CHAVE" -H "Content-Type: application/json" \\\n  -d '{"model":"qwen3.8-binary-27b","max_tokens":400,"messages":[{"role":"user","content":"Olá"}]}'`),
  ]],
  ["prompts-rag", "Prompts e RAG", () => [
    h("p", {}, "Prompt salvo: guarde um prompt de sistema e use pelo id. {{variavel}} é trocada pelo valor em variables. O prompt salvo vem antes do system do pedido."),
    code(`curl ${BASE}/v1/prompts -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\
  -d '{"name":"Suporte","content":"Você é o suporte da {{empresa}}. Seja breve."}'
# → {"id":"pr_…", "variables":["empresa"], …}`),
    h("p", {}, "Gerar com outra IA: descreva o assistente e um modelo escreve o prompt de sistema (cobra do saldo, como um chat). Com prompt_id ele melhora o prompt salvo. save: true já guarda."),
    code(`curl ${BASE}/v1/prompts/generate -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\
  -d '{"description":"advogado trabalhista que atende o RH","save":true,"name":"Advogado"}'`),
    h("p", {}, "RAG com anexos: crie uma base, envie arquivos (txt, md, csv, json, html, código, pdf, docx, pptx, xlsx; até 10 MB cada, em base64 ou como texto) e passe collection_ids no chat. Os trechos mais próximos da última pergunta vão ao modelo como contexto numerado, e a resposta traz rag_sources com as fontes."),
    code(`# 1. base
curl ${BASE}/v1/rag/collections -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" -d '{"name":"Manual"}'
# 2. arquivo
curl ${BASE}/v1/rag/collections/kb_…/files -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\
  -d "{\\"filename\\":\\"manual.pdf\\",\\"content_base64\\":\\"$(base64 -w0 manual.pdf)\\"}"
# 3. chat com o prompt salvo e a base
curl ${BASE}/v1/chat/completions -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\
  -d '{"model":"qwen3.8-binary-27b","prompt_id":"pr_…","variables":{"empresa":"Loja Azul"},"collection_ids":["kb_…"],"messages":[{"role":"user","content":"Qual o prazo de troca?"}]}'`),
    table([{ label: "Rota", get: (r) => h("span", { class: "bx-hash" }, r[0]) }, { label: "Para quê", get: (r) => r[1] }], [
      ["GET/POST /v1/prompts", "listar e criar prompts"], ["GET/PATCH/DELETE /v1/prompts/{id}", "ver, editar, apagar"],
      ["POST /v1/prompts/generate", "outra IA escreve ou melhora o prompt"],
      ["GET/POST /v1/rag/collections", "listar e criar bases"], ["DELETE /v1/rag/collections/{id}", "apagar a base e os arquivos"],
      ["GET/POST /v1/rag/collections/{id}/files", "listar e enviar arquivos"], ["DELETE /v1/rag/collections/{id}/files/{file}", "apagar um arquivo"],
      ["POST /v1/rag/search", "testar a busca: query, collection_ids, top_k"],
    ]),
    h("p", {}, "Prompts e arquivos ficam guardados até você apagar e só a sua conta (e as chaves dela) os vê. Os pedidos e as respostas continuam sem retenção. O piso de menores também vale para o texto dos documentos."),
  ]],
  ["modelos", "Modelos e saldo", () => [
    h("p", {}, "GET /v1/models lista os modelos liberados para a chave, com preço e status. GET /v1/balance devolve o saldo que a chave pode usar."),
    modelList(),
  ]],
  ["agente", "Agente contínuo (metas)", () => [
    h("p", {}, "POST /v1/agente — dê uma meta (objetivo) e o agente trabalha em passos até concluir: pensa, usa ferramentas (conectores, navegador de leitura, carteira, documentos/RAG da conta) e segue sozinho. A resposta vem em SSE (streaming), com keepalive, e você acompanha cada passo ao vivo."),
    h("p", {}, "Campos: objetivo (a meta, obrigatório), model, max_passos (1–20, padrão 6), max_tokens por passo (padrão 2048), e os interruptores usar_conectores, usar_navegador, usar_carteira, usar_documentos (todos padrão true; o agente só usa a capacidade se a conta tiver essa feature ligada — veja Recursos da conta)."),
    code(`curl ${BASE}/v1/agente -N -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\
  -d '{"objetivo":"Pesquise o preço do BTC hoje e resuma em 3 linhas","max_passos":6,"usar_navegador":true}'
# SSE: cada "data:" é um passo do agente`),
    h("p", {}, "Cada evento SSE:"),
    table([{ label: "Campo", get: (r) => h("span", { class: "bx-hash" }, r[0]) }, { label: "O que é", get: (r) => r[1] }], [
      ["passo", "número do passo (1, 2, 3…)"],
      ["texto", "o que o agente pensou/escreveu nesse passo"],
      ["chamada", "ferramenta que ele decidiu usar, com args (quando usa uma)"],
      ["ferramenta / args / resultado", "evento do retorno da ferramenta que ele chamou"],
      ["custo_usd", "custo desse passo (desconta do saldo)"],
      ["concluido", "true quando o agente deu a meta por cumprida"],
      ["ultimo", "true no último evento (concluído ou atingiu max_passos)"],
    ]),
    h("p", {}, "Precisa de mais de 20 passos ou não quer manter a conexão aberta? Mande \"background\": true (até 5.000 passos, 72 horas). Veja Tarefas longas."),
    h("p", {}, "A carteira no agente é só proposta: ele lista carteiras e PROPÕE envios/compras; quem aprova é você. No console, key_id escolhe a chave que paga o agente."),
  ]],
  ["tarefas", "Tarefas longas (até 72 h)", () => [
    h("p", {}, "Use para resposta muito longa, documento grande ou agente que trabalha por horas. POST /v1/tarefas devolve um id na hora (202) e o trabalho segue no servidor: conexão que cai, limite de tempo do seu cliente e reinício do servidor não perdem nada."),
    code(`# 1. criar
curl ${BASE}/v1/tarefas -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" -H "Idempotency-Key: livro-1" \\
  -d '{"model":"qwen3.6-binary-35b-a3b","mensagem":"Escreva um manual completo sobre hortas urbanas","max_tokens":60000,"max_horas":72,"max_usd":3}'
# 2. consultar quando quiser (ou uma vez por minuto)
curl ${BASE}/v1/tarefas/tar_… -H "Authorization: Bearer bx_SUA_CHAVE"
# 3. ou acompanhar ao vivo (se cair, mande Last-Event-ID com o último id recebido)
curl -N ${BASE}/v1/tarefas/tar_…/eventos -H "Authorization: Bearer bx_SUA_CHAVE"`),
    h("h3", { class: "bx-h3" }, "Nos endpoints que você já usa"),
    h("p", {}, "Mande \"background\": true em /v1/chat/completions, /v1/messages ou /v1/agente. O formato do pedido não muda e a resposta é a tarefa (202), com id e url. Aceitam também max_horas, max_usd, guardar_horas, avisar e Idempotency-Key."),
    code(`# SDK da OpenAI
r = client.chat.completions.with_raw_response.create(
    model="qwen3.6-binary-35b-a3b",
    messages=[{"role": "user", "content": "Escreva um livro sobre hortas"}],
    max_tokens=60000,
    extra_body={"background": True, "max_horas": 72, "max_usd": 3},
)
tarefa = r.http_response.json()   # {"id": "tar_…", "status": "fila", "url": "/v1/tarefas/tar_…"}`),
    h("h3", { class: "bx-h3" }, "Campos"),
    table([{ label: "Campo", get: (r) => h("span", { class: "bx-hash" }, r[0]) }, { label: "O que é", get: (r) => r[1] }], [
      ["tipo", "resposta (padrão) ou agente (trabalha em passos com as ferramentas da conta)"],
      ["mensagem / sistema / messages", "o pedido: um texto simples ou a lista no formato OpenAI. Até 4 milhões de caracteres"],
      ["max_horas", "prazo, de poucos minutos a 72 (padrão 24)"],
      ["max_usd", "limite de gasto (padrão 5). Ao chegar nele a tarefa pausa e você decide se retoma"],
      ["max_tokens", "tamanho da resposta inteira, até 1.000.000 (padrão 32.000)"],
      ["max_passos", "só no agente, até 5.000 (padrão 200)"],
      ["guardar_horas", "por quanto tempo o resultado fica depois de terminar, de 1 a 168 (padrão 24)"],
      ["avisar", "true manda aviso no WhatsApp ou e-mail configurado na conta"],
      ["prompt_id, collection_ids, policy_ids, temperature, usar_*", "iguais aos das outras rotas"],
    ]),
    table([{ label: "Rota", get: (r) => h("span", { class: "bx-hash" }, r[0]) }, { label: "Para quê", get: (r) => r[1] }], [
      ["POST /v1/tarefas", "criar. Com Idempotency-Key, repetir o envio não cria outra"],
      ["GET /v1/tarefas", "listar as 100 últimas"],
      ["GET /v1/tarefas/{id}", "status, progresso, custo_usd e resultado (o que já foi escrito)"],
      ["GET /v1/tarefas/{id}/eventos", "acompanhar em SSE, com retomada"],
      ["POST /v1/tarefas/{id}/cancelar", "parar e ficar com o que já saiu"],
      ["POST /v1/tarefas/{id}/retomar", "continuar uma tarefa pausada ou que falhou; aceita max_usd novo"],
      ["DELETE /v1/tarefas/{id}", "apagar tudo do servidor"],
    ]),
    h("p", {}, "status: fila, rodando, pausada, concluida, falhou, cancelada ou prazo_esgotado. Se o modelo cair ou estiver ocupado, a tarefa espera e tenta de novo sozinha até o prazo."),
    h("p", {}, "Texto maior que a memória do modelo é lido em partes, com anotações, e a resposta sai dessas anotações: ótimo para resumir e procurar, menos fiel para copiar trechos inteiros. Respostas longas são escritas em trechos emendados, e cada trecho relê parte do anterior, o que conta como tokens de entrada."),
    h("p", {}, "Privacidade: esta é a única rota que guarda texto, porque precisa dele para continuar. O pedido é apagado quando a tarefa conclui, é cancelada ou vence; o resultado, em guardar_horas ou no DELETE. Tarefa pausada expira em 7 dias."),
  ]],
  ["heartbeat", "Heartbeat (Binary AI OS)", () => [
    h("p", {}, "O heartbeat é do Binary AI OS (Polímata), não desta API: ele deixa um agente encerrar a si mesmo ou criar uma cópia para seguir o objetivo. Usa a chave do OS (viewer para ler, operator para mudar), não a chave bx_. A cópia nasce desligada, tem teto por pipeline e nada passa por cima da aprovação humana."),
    table([{ label: "Rota", get: (r) => h("span", { class: "bx-hash" }, r[0]) }, { label: "Para quê", get: (r) => r[1] }], [
      ["GET /os/pipelines/{pid}/heartbeat", "ver a política, as cópias e as batidas"],
      ["PUT /os/pipelines/{pid}/heartbeat", "ligar ou desligar a cópia: replicacao, max_replicas"],
      ["POST /os/pipelines/{pid}/heartbeat/terminate", "encerrar a execução: reason"],
      ["POST /os/pipelines/{pid}/heartbeat/replicate", "criar uma cópia: rodar (true já inicia)"],
    ]),
  ]],
  ["carteira", "Carteira e cartão", () => [
    h("p", {}, "O saldo é o das suas carteiras, lido na blockchain, mais o dos seus cartões. Os créditos da API são outra coisa e ficam em Créditos. A chave privada é sua e nunca fica no servidor."),
    table([{ label: "Rota", get: (r) => h("span", { class: "bx-hash" }, r[0]) }, { label: "Para quê", get: (r) => r[1] }], [
      ["GET /v1/wallet/addresses", "endereços de depósito por moeda (BTC, ETH, XMR) — gere o QR a partir deles"],
      ["GET /v1/wallet/balance", "total_usd, saldo por carteira (BTC, ETH, USDC, USDT) e partial: o que não deu para ler. Monero não expõe saldo"],
      ["GET /v1/cards", "cartões salvos e gerados: nome, bandeira, últimos 4 dígitos, validade e status"],
      ["POST /v1/wallet/send", "PROPÕE um envio: coin, to, amount, note. Fica pendente até você aprovar; o teto do cartão não vale aqui"],
      ["GET /v1/wallet/limit", "ver o limite: enabled, usd_cap, period (month/total), usado e restante"],
      ["PUT /v1/wallet/limit", "definir o limite: enabled, usd_cap, period"],
      ["POST /v1/card/charge", "PROPÕE uma compra: amount, currency, merchant, note. Fica pendente até você aprovar; acima do teto, recusa com 409 limit_exceeded"],
    ]),
    code(`# definir teto de US$ 200 por mês
curl -X PUT ${BASE}/v1/wallet/limit -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\
  -d '{"enabled":true,"usd_cap":200,"period":"month"}'`),
    h("p", {}, "Gerar cartão virtual usa o Stripe Issuing da sua conta e só acontece pelo seu clique no console: a API e o agente não emitem cartão. Sem limite ligado, não há teto, mas todo gasto continua esperando a sua aprovação."),
  ]],
  ["conectores", "Conectores", () => [
    h("p", {}, "Conectores dão ferramentas ao agente. Você liga no console, em Conectores: escolhe o app do Composio ou o servidor MCP, autoriza numa janela e volta. O /v1/agente usa o que estiver ligado na conta; para desligar num pedido, mande usar_conectores: false."),
    h("p", {}, "Servidor MCP próprio: use Conectar por endereço com a URL (Streamable HTTP). Se ele aceitar login por OAuth, a janela abre sozinha; se não, cole o token."),
  ]],
  ["recursos", "Recursos da conta (liga/desliga)", () => [
    h("p", {}, "Cada conta liga ou desliga as capacidades do agente. Tudo vem ligado por padrão. O agente só usa a capacidade que estiver ligada — e você ainda pode desligá-la por pedido com os interruptores usar_* no /v1/agente."),
    table([{ label: "Rota", get: (r) => h("span", { class: "bx-hash" }, r[0]) }, { label: "Para quê", get: (r) => r[1] }], [
      ["GET /v1/features", "estado atual: carteira, documentos, conectores, navegador (true/false)"],
      ["PUT /v1/features", "ligar/desligar: mande só as que mudam, ex. {\"carteira\": false}"],
    ]),
    code(`curl -X PUT ${BASE}/v1/features -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\
  -d '{"navegador": false, "carteira": true}'`),
  ]],
  ["kits", "Kits (presets)", () => [
    h("p", {}, "Kits são atalhos prontos (prompt + configuração) para começar rápido. GET /v1/presets lista; POST /v1/presets/{slug}/install instala na conta."),
    code(`curl ${BASE}/v1/presets -H "Authorization: Bearer bx_SUA_CHAVE"
curl -X POST ${BASE}/v1/presets/pentester/install -H "Authorization: Bearer bx_SUA_CHAVE"`),
  ]],
  ["politicas", "Políticas", () => [
    h("p", {}, "Uma política é uma pergunta sobre o texto (\"isto pede dados pessoais de terceiros?\") respondida por regex ou por um juiz. Avalia o pedido, a resposta ou ambos."),
    table([{ label: "Campo", get: (r) => r[0] }, { label: "Valores", get: (r) => r[1] }], [
      ["mode", "monitor (marca no header x-binary-policy-flags) · block (devolve 403)"],
      ["state", "draft (não roda) · monitoring (só marca) · enforcing (aplica o modo) · paused"],
      ["applies_to", "all · selected (projetos listados) · on_request (só se vier em policy_ids)"],
      ["evaluates", "request · response · both"],
    ]),
    h("p", {}, "O piso de menores é fixo, sempre aplicado e não pode ser editado nem removido, nem pelo operador."),
  ]],
  ["erros", "Erros", () => [
    table([{ label: "HTTP", get: (r) => r[0] }, { label: "code", get: (r) => h("span", { class: "bx-hash" }, r[1]) }, { label: "O que fazer", get: (r) => r[2] }], [
      ["401", "unauthorized", "Chave ausente, errada ou revogada."],
      ["402", "insufficient_credits", "Recarregue ou reduza max_tokens. O corpo traz needed_usd e balance_usd."],
      ["403", "policy_blocked", "Uma política em block barrou o pedido ou a resposta."],
      ["404", "model_not_found", "Modelo inexistente ou não liberado para a chave."],
      ["429", "rate_limited", "Passou do rpm da chave. Espere alguns segundos."],
      ["503", "model_loading", "O modelo ainda está sendo baixado ou carregado; a mensagem diz quanto falta. Tente de novo em alguns minutos."],
      ["502", "upstream_error", "O servidor de inferência falhou. Pode tentar de novo."],
      ["no fluxo", "upstream_interrupted", "A resposta caiu no meio. O que já saiu vale e foi cobrado; peça para continuar ou use uma tarefa."],
      ["504", "upstream_timeout", "O modelo passou 1 hora sem responder. Use uma tarefa longa."],
      ["503", "model_unavailable", "O modelo ainda não tem servidor."],
    ]),
  ]],
];
function pageDocs(sub) {
  const cur = DOCS.find(([id]) => id === sub) || DOCS[0];
  return h("div", { class: "bx-wrap st-side" },
    h("nav", { "aria-label": "Seções da documentação" }, h("div", { class: "bx-eyebrow" }, "Documentação"),
      DOCS.map(([id, t]) => h("a", { href: `#/docs/${id}`, "aria-current": id === cur[0] ? "page" : null }, t))),
    h("article", { class: "bx-prose bx-prose--wide" }, h("h1", { class: "bx-h2" }, cur[1]), h("div", { class: "bx-mt-5 bx-stack-v" }, cur[2]())));
}

function pagePrivacy() {
  return h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
    pagehead("Dados", "O que guardamos e o que não guardamos"),
    h("div", { class: "st-split" },
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Guardamos"), h("p", { class: "bx-prose" },
        "Da conta: email (ou só o número da conta), hash da senha (scrypt), saldo, total gasto e versão dos termos aceita. Do serviço: totais do dia por modelo somados de todos os clientes (pedidos, tokens, custo), sem chave, conta, hora ou IP. Recargas e pagamentos. O que você mesmo salva: prompts de sistema e arquivos das bases de conhecimento (RAG), até você apagar. Se você ligar o histórico de uso no console, guardamos o seu registro por pedido (sem texto) até você desligar. Tarefas longas: para poder continuar por horas, o texto fica no servidor enquanto a tarefa existe. O pedido some quando ela conclui; o resultado, no prazo que você escolher ou quando apagar. Tudo isto, menos o texto das tarefas longas, entra numa cópia de segurança criptografada, de hora em hora, num repositório privado no GitHub; o que você apaga some das cópias em até 15 dias.")),
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Não guardamos"), h("p", { class: "bx-prose" },
        "Logs. O texto dos pedidos e das respostas, nem um hash dele (a exceção são as tarefas longas que você criar). Registro por pedido (horário, IP, chave, modelo, tokens, status). Nada do playground: a conversa vive só na aba do navegador. Chaves de API ficam só como SHA-256."))),
    h("p", { class: "bx-small bx-muted bx-mt-6" }, "Os logs de acesso do servidor web são desligados e as linhas por pedido dos motores dos modelos são filtradas antes de chegar ao disco. O banco apaga zerando o que foi apagado. Os pesos rodam em servidores da Binary; o texto não é enviado a terceiros. O provedor de rede vê que houve uma conexão, como em qualquer site.")));
}

async function pageTransparency() {
  const t = await get("/public/transparency");
  const li = (x) => h("li", {}, x);
  const srcLink = (f) => h("li", {}, h("a", { class: "bx-link", href: f.url, target: "_blank", rel: "noopener" }, f.path), " — ", f.what);
  return h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
    pagehead("Transparência", "Sem logs, e sem promessa que não dá para provar",
      "Modelos obliterados atraem pesquisa sensível. A garantia aqui não é um selo: é o código público e o mínimo que guardamos por desenho.",
      [h("a", { class: "bx-btn bx-btn--ghost", href: t.repo_url, target: "_blank", rel: "noopener" }, "Ver o código")]),
    h("div", { class: "st-card" }, h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, "Sobre TEE"), tag("sem atestação de hardware", "wait")),
      h("p", { class: "bx-prose" }, t.tee_note)),
    h("div", { class: "st-split bx-mt-5" },
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Não guardamos"), h("ul", { class: "bx-prose" }, t.not_retained.map(li))),
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Guardamos (e só isso)"), h("ul", { class: "bx-prose" }, t.retained.map(li)))),
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "O que a rede ainda vê"),
      h("p", { class: "bx-prose" }, t.operator_can_see)),
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Confira você mesmo"),
      h("p", { class: "bx-prose" }, "O repositório é público. O caminho sem-logs está nestes arquivos:"),
      h("ul", { class: "bx-prose" }, t.source_files.map(srcLink)),
      t.commit ? h("p", { class: "bx-small bx-muted" }, "Versão no ar: ", code(t.commit)) : null)));
}

const HOST_ST = { pending: ["aguardando o operador", "wait"], provisioning: ["subindo a instância", "wait"],
  live: ["no ar", "ok"], declined: ["recusado", "bad"] };
const gbRam = (mb) => `${Math.round(mb / 1024)} GB`;

// Silhuetas de continentes bem simplificadas (lng,lat) só pra leitura do mapa — é um mapa esquemático.
const CONTINENTS = [
  [[-168,65],[-150,70],[-95,70],[-60,60],[-55,50],[-75,45],[-80,25],[-98,18],[-105,23],[-118,33],[-125,48],[-140,60]],
  [[-81,8],[-60,10],[-35,-5],[-40,-23],[-55,-35],[-68,-52],[-75,-45],[-72,-18],[-81,8]],
  [[-10,36],[-10,44],[0,50],[-5,58],[5,62],[28,60],[40,48],[28,40],[20,38],[10,37]],
  [[-17,14],[10,37],[32,32],[43,12],[51,12],[40,-5],[40,-25],[20,-35],[15,-30],[8,4]],
  [[28,40],[40,48],[60,55],[90,55],[130,60],[142,45],[122,40],[120,22],[105,10],[92,20],[77,8],[70,25],[55,25],[43,12],[32,32]],
  [[113,-22],[130,-12],[142,-11],[153,-28],[146,-38],[135,-35],[115,-34]],
];
const wmX = (lng) => lng + 180;
const wmY = (lat) => 90 - lat;
const TIER_ROLE = { fora14: "ok", nove14: "warn", cinco: "bad" };

function worldMap(pins, { height = 280 } = {}) {
  const land = CONTINENTS.map((poly) =>
    svgel("path", { class: "wm-land", d: poly.map((p, i) => `${i ? "L" : "M"}${wmX(p[0]).toFixed(1)} ${wmY(p[1]).toFixed(1)}`).join(" ") + " Z" }));
  const dots = [];
  pins.forEach((p) => {
    const x = wmX(p.lng), y = wmY(p.lat);
    dots.push(svgel("circle", { class: `wm-pin wm-pin--${p.role || "deep"}`, cx: x, cy: y, r: p.r || 3.2 },
      svgel("title", {}, p.title || p.label || "")));
    if (p.count) dots.push(svgel("text", { class: "wm-count", x, y: y + 1.6, "text-anchor": "middle" }, String(p.count)));
    if (p.label) dots.push(svgel("text", { class: "wm-label", x: x + 4.5, y: y + 1.5 }, p.label));
  });
  return svgel("svg", { class: "wm", viewBox: "0 0 360 180", height: String(height),
    preserveAspectRatio: "xMidYMid meet", role: "img" },
    svgel("rect", { class: "wm-ocean", x: 0, y: 0, width: 360, height: 180 }), land, dots);
}

const tierLegend = (tiers) => h("div", { class: "bx-hstack wm-legend" },
  tiers.map((t) => h("span", { class: "bx-hstack wm-leg" },
    h("i", { class: `wm-swatch wm-swatch--${TIER_ROLE[t.code] || "deep"}` }), h("span", { class: "bx-small" }, t.label))));

function hostingPlanCard(p, instances = 1) {
  const q = p.quote;
  const total = instances > 1 ? (q.total_usd_month * instances) : q.total_usd_month;
  return h("div", { class: "st-card bx-stack-v" },
    h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, p.name), tag(p.id, "deep")),
    h("div", { class: "st-account" }, `${usd(q.total_usd_month)}/mês`, instances > 1 ? h("span", { class: "bx-small bx-muted" }, ` × ${instances} = ${usd(total)}/mês`) : null),
    h("p", { class: "bx-small bx-muted" }, `Base Flux ${usd(q.base_usd_month)} + margem ${q.margin_pct}% (${usd(q.margin_usd_month)}) por instância`),
    h("p", { class: "bx-prose" }, p.note),
    h("div", { class: "bx-small bx-muted" }, `${p.cpu} vCPU · ${gbRam(p.ram_mb)} RAM · ${p.hdd_gb} GB SSD`));
}

function hostingPrivacyMap(d) {
  const pins = d.jurisdictions.map((j) => ({ lng: j.lng, lat: j.lat, role: TIER_ROLE[j.tier] || "deep",
    label: j.code, title: `${j.name} — ${(d.tiers.find((t) => t.code === j.tier) || {}).label || ""}` }));
  return h("div", { class: "st-card bx-stack-v" },
    h("h3", { class: "bx-h3" }, "Onde é mais privado"),
    h("p", { class: "bx-small bx-muted" }, "Cada país é colorido pela participação em acordos de inteligência. Verde = fora dos 14 Eyes (mais privado); vermelho = núcleo 5 Eyes."),
    worldMap(pins, { height: 300 }),
    tierLegend(d.tiers),
    h("div", { class: "bx-stack-v bx-mt-4" }, d.tiers.map((t) => h("p", { class: "bx-small bx-muted" },
      h("b", {}, `${t.label}: `), t.note))));
}

async function pageHosting() {
  const d = await get("/public/hosting");
  const jcard = (j) => h("div", { class: "st-card" },
    h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, j.name), j.recommended ? tag("mais privada", "ok") : null),
    h("p", { class: "bx-prose" }, j.note));
  return wrap(
    pagehead("Hospedagem", "O seu modelo, na jurisdição que você escolher",
      "Suba um modelo obliterado numa instância dedicada no Run-on-Flux, na região que fizer sentido pra você. Preço mensal estimado, já com a nossa margem. A instância é sua e a marca é a sua (white-label).",
      [S.me ? h("a", { class: "bx-btn", href: "#/console/hospedagem" }, "Pedir instância")
        : h("a", { class: "bx-btn", href: "#/criar-conta" }, "Criar conta para pedir")]),
    h("div", { class: "bx-mt-5" }, hostingPrivacyMap(d)),
    h("h3", { class: "bx-h3 bx-mt-6" }, "Jurisdições"),
    h("div", { class: "st-grid3 bx-mt-4" }, d.jurisdictions.map(jcard)),
    h("p", { class: "bx-small bx-muted bx-mt-4" }, d.geo_note),
    h("h3", { class: "bx-h3 bx-mt-6" }, "Planos"),
    h("p", { class: "bx-small bx-muted bx-mt-2" }, d.multi_note),
    h("div", { class: "st-split bx-mt-4" }, d.plans.map((p) => hostingPlanCard(p))),
    h("p", { class: "bx-small bx-muted bx-mt-5" }, `${d.disclaimer} ${d.gpu_note}`));
}

async function pageHostingConsole() {
  const [d, mine] = await Promise.all([get("/public/hosting"), get("/account/hosting/requests")]);
  const jur = select(d.jurisdictions.map((j) => [j.code, `${j.name}${j.recommended ? " · mais privada" : ""}`]));
  const plan = select(d.plans.map((p) => [p.id, `${p.name} — ${usd(p.quote.total_usd_month)}/mês`]));
  const insts = select(Array.from({ length: d.max_instances }, (_, i) => [String(i + 1), `${i + 1} instância${i ? "s" : ""}`]));
  const model = input({ placeholder: "Nome do seu modelo (opcional)", maxlength: 120 });
  const notes = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 3, placeholder: "Detalhes: tamanho do modelo, de onde vêm os pesos, requisitos (opcional)" });
  const planBox = h("div", { class: "st-card bx-stack-v" });
  const drawPlan = () => planBox.replaceChildren(hostingPlanCard(d.plans.find((p) => p.id === plan.value) || d.plans[0], +insts.value));
  drawPlan();
  plan.addEventListener("change", drawPlan);
  insts.addEventListener("change", drawPlan);
  const go = h("button", { class: "bx-btn", type: "submit" }, "Pedir instância");
  const jName = (code) => (d.jurisdictions.find((j) => j.code === code) || {}).name || code;
  const listBox = h("div", { class: "bx-stack-v" });
  const mapBox = h("div", {});
  const drawMap = (rows) => {
    const act = rows.filter((r) => r.status === "live" || r.status === "provisioning");
    mapBox.replaceChildren(act.length
      ? h("div", { class: "st-card bx-stack-v" }, h("h3", { class: "bx-h3" }, "Suas instâncias ativas"),
          worldMap(act.map((r) => ({ lng: r.lng, lat: r.lat, role: TIER_ROLE[r.tier] || "deep",
            count: r.instances, title: `${r.jurisdiction_name}: ${r.instances} instância(s)` })), { height: 280 }),
          h("p", { class: "bx-small bx-muted" }, `${act.reduce((s, r) => s + (r.instances || 1), 0)} instância(s) no ar, em ${new Set(act.map((r) => r.jurisdiction)).size} jurisdição(ões).`))
      : h("div", { class: "st-card" }, h("p", { class: "bx-small bx-muted" }, "Quando o operador subir as suas instâncias, elas aparecem aqui no mapa.")));
  };
  const drawList = (rows) => { drawMap(rows); listBox.replaceChildren(table([
    { label: "Jurisdição", get: (r) => jName(r.jurisdiction) },
    { label: "Plano", get: (r) => r.plan_id },
    { label: "Instâncias", num: true, get: (r) => String(r.instances || 1) },
    { label: "Estimativa", num: true, get: (r) => usd(r.quote_usd) },
    { label: "Estado", get: (r) => tag(...(HOST_ST[r.status] || [r.status])) },
  ], rows, "Nenhum pedido ainda.")); };
  drawList(mine);
  const form = h("form", { class: "st-form" }, field("Jurisdição", jur), field("Plano", plan),
    field("Quantas instâncias (descentralização)", insts),
    field("Nome do modelo", model), field("Observações", notes), h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    await api("/account/hosting/requests", { method: "POST",
      body: { jurisdiction: jur.value, plan_id: plan.value, instances: +insts.value,
        model_name: model.value.trim() || null, notes: notes.value.trim() || null } });
    toast("Pedido registrado. O operador vai cotar e subir a instância; nada é cobrado automaticamente.");
    model.value = ""; notes.value = "";
    drawList(await get("/account/hosting/requests"));
  }));
  return wrap(
    pagehead("Hospedagem", "Pedir instância dedicada",
      "Escolha a jurisdição, o plano e quantas instâncias quer (descentralização). O pedido vai pro operador: ele cota, sobe as instâncias no Run-on-Flux e te avisa. Nada é cobrado automaticamente."),
    h("div", { class: "st-split" }, h("div", { class: "st-card st-form" }, form), planBox),
    h("div", { class: "bx-mt-5" }, mapBox),
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Seus pedidos"), listBox),
    h("p", { class: "bx-small bx-muted bx-mt-4" }, `${d.geo_note} ${d.disclaimer}`));
}

const ethToWeiHex = (amt) => {
  const [i, f = ""] = String(amt).split(".");
  const wei = BigInt(i || "0") * (10n ** 18n) + BigInt((f + "0".repeat(18)).slice(0, 18) || "0");
  return "0x" + wei.toString(16);
};

// ------------------------------------------------------------------ banco do agente
const COIN_MARK = { BTC: "₿", ETH: "Ξ", XMR: "ɱ" };
const coinMark = (coin) => h("span", { class: `bk-coin bk-coin--${coin}`, "aria-hidden": "true" }, COIN_MARK[coin] || "•");
const iconMark = (name) => h("span", { class: "bk-coin bk-coin--mint", "aria-hidden": "true" }, icon(name));
const CUR = { usd: "US$", eur: "€", gbp: "£" };
const money = (n, cur = "usd") => `${CUR[cur] || cur.toUpperCase()} ${fmt(n, 2)}`;
const qty = (n) => Number(n).toLocaleString("pt-BR", { maximumFractionDigits: 8 });
const shortAddr = (a) => `${a.slice(0, 8)}…${a.slice(-6)}`;
const BRAND_PT = { visa: "VISA", mastercard: "mastercard", elo: "elo", amex: "AMEX", hipercard: "hipercard", outro: "" };
const CARD_COLORS = [["floresta", "Floresta"], ["menta", "Menta"], ["grafite", "Grafite"], ["lima", "Lima"], ["areia", "Areia"]];

// Janela nativa (<dialog>): foco preso, Esc fecha. Devolve a função de fechar.
function dialog(title, ...body) {
  const x = h("button", { type: "button", class: "dlg__x", "aria-label": "Fechar" }, "×");
  const d = h("dialog", { class: "dlg", "aria-label": title }, h("div", { class: "dlg__head" }, h("h2", { class: "bx-h3" }, title), x), body);
  const close = () => d.close();
  // close.hold: pergunta antes de fechar (ex.: chave privada que só aparece uma vez).
  const ask = () => { if (!close.hold || confirm(close.hold)) close(); };
  x.addEventListener("click", ask);
  d.addEventListener("click", (e) => { if (e.target === d) ask(); });
  d.addEventListener("cancel", (e) => { e.preventDefault(); ask(); });
  d.addEventListener("close", () => d.remove());
  window.addEventListener("hashchange", close, { once: true });
  document.body.append(d);
  d.showModal();
  return close;
}
const copyBtn = (v, label = "Copiar") => btn(label, async () => { await navigator.clipboard.writeText(v); toast("Copiado."); }, "bx-btn--ghost");
const segmented = (opts, value, onpick) => {
  const box = h("div", { class: "seg", role: "group" });
  for (const [v, l] of opts) box.append(h("button", { type: "button", "aria-pressed": String(v === value), onclick: (e) => {
    for (const b of box.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
    onpick(v);
  } }, l));
  return box;
};

// Moedas flutuando sobre a onda, como na página Fintech OS da Binary.
function coinsArt() {
  const grad = (id, a, b) => svgel("radialGradient", { id, cx: "35%", cy: "28%", r: "80%" }, svgel("stop", { offset: "0", "stop-color": a }), svgel("stop", { offset: "1", "stop-color": b }));
  const coin = (x, y, r, id, mark) => svgel("g", { class: "c-coin" },
    svgel("circle", { cx: x + r * 0.06, cy: y + r * 0.09, r, fill: "rgba(0,0,0,.38)" }),
    svgel("circle", { cx: x, cy: y, r, fill: `url(#${id})`, stroke: "rgba(255,255,255,.5)", "stroke-width": 1.5 }),
    svgel("circle", { cx: x, cy: y, r: r * 0.8, fill: "none", stroke: "rgba(255,255,255,.3)" }),
    svgel("text", { x, y, "font-size": r }, mark));
  return svgel("svg", { class: "bk-coins", viewBox: "0 0 600 300", "aria-hidden": "true" },
    svgel("defs", {}, grad("cG", "#a9f0ce", "#2c8661"), grad("cO", "#ffc79f", "#d9713a"), grad("cB", "#b3cdec", "#4d74a6"), grad("cS", "#eef4f0", "#8fa39a"), grad("cY", "#f7e2ac", "#c29443"),
      svgel("linearGradient", { id: "cBand", x1: 0, x2: 1 }, svgel("stop", { offset: "0", "stop-color": "#7fe3b8", "stop-opacity": 0 }), svgel("stop", { offset: ".5", "stop-color": "#7fe3b8", "stop-opacity": .3 }), svgel("stop", { offset: "1", "stop-color": "#7fe3b8", "stop-opacity": .05 }))),
    svgel("path", { class: "c-band", d: "M0 238 C120 190 190 280 320 232 S500 150 600 196 V250 C500 206 440 284 320 284 S120 246 0 284Z" }),
    svgel("path", { class: "c-wave", d: "M0 238 C120 190 190 280 320 232 S500 150 600 196" }),
    svgel("path", { class: "c-wave", d: "M0 284 C120 246 190 284 320 284 S500 206 600 250" }),
    coin(150, 196, 30, "cY", "R$"), coin(238, 122, 46, "cG", "$"), coin(330, 214, 36, "cS", "€"), coin(424, 150, 52, "cO", "₿"), coin(530, 92, 42, "cB", "Ξ"));
}

async function connectMetaMask() {
  if (!window.ethereum) throw new Error("Não achei a MetaMask neste navegador. Instale a extensão ou abra este site pelo app da MetaMask.");
  let accs;
  try { accs = await window.ethereum.request({ method: "eth_requestAccounts" }); } catch (e) { throw new Error("Conexão cancelada na MetaMask."); }
  if (!accs || !accs[0]) throw new Error("Nenhuma conta selecionada na MetaMask.");
  return accs[0];
}
async function metamaskSend(to, amount) {
  const from = await connectMetaMask();
  try {
    await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId: "0x1" }] });
    return await window.ethereum.request({ method: "eth_sendTransaction", params: [{ from, to, value: ethToWeiHex(amount) }] });
  } catch (e) { throw new Error("O envio não foi assinado. Nada saiu da carteira."); }
}

function pageWallet() {
  const root = h("div", {});
  let hidden = localStorage.getItem("bx_hide_balance") === "1";
  let data = null, reqs = [];
  const mask = (s) => (hidden ? "••••" : s);
  const load = async () => {
    [data, reqs] = await Promise.all([get("/account/bank"), get("/account/wallet/requests")]);
    draw();
  };
  const act = (label, ic, fn, kind = "") => { const b = btn("", fn, kind); b.classList.remove("bx-btn--sm"); b.append(icon(ic), label); return b; };

  // ---- janelas
  const addWallet = () => {
    const out = h("div", { class: "bx-stack-v" });
    const coin = select([["BTC", "Bitcoin"], ["ETH", "Ethereum"], ["XMR", "Monero"]]);
    const addr = input({ maxlength: 120, autocomplete: "off", required: true });
    const label = input({ maxlength: 80, placeholder: "Ex.: Reserva" });
    const go = h("button", { class: "bx-btn", type: "submit" }, "Adicionar endereço");
    const form = h("form", { class: "st-form" }, h("div", { class: "row2" }, field("Moeda", coin), field("Nome (opcional)", label)), field("Endereço público", addr), go);
    const close = dialog("Adicionar carteira", h("div", { class: "bx-stack-v" },
      h("div", { class: "row2" },
        act("MetaMask", "link", async () => {
          await api("/account/wallets/metamask", { method: "POST", body: { address: await connectMetaMask(), label: "MetaMask" } });
          close(); toast("MetaMask conectada."); load();
        }),
        act("Gerar nova", "sparkle", async () => {
          const { data: w } = await api("/account/wallets/generate", { method: "POST", body: {} });
          load();
          close.hold = "Fechar sem guardar a chave privada? Ela não aparece de novo.";
          form.hidden = true;
          out.replaceChildren(h("div", { class: "note note--warn" }, w.warning),
            h("span", { class: "bx-small" }, "Endereço"), h("div", { class: "bk-addr" }, w.address),
            h("span", { class: "bx-small" }, "Chave privada"), h("div", { class: "bk-addr" }, w.private_key),
            h("div", { class: "bx-hstack" }, copyBtn(w.private_key, "Copiar chave"), btn("Já guardei", () => close())));
        }, "bx-btn--ghost"))), out,
      h("p", { class: "bx-small bx-muted bx-mt-5" }, "Ou acompanhe uma carteira que você já tem, só com o endereço público:"), form);
    form.addEventListener("submit", busy(go, async () => {
      await api("/account/wallets", { method: "POST", body: { coin: coin.value, address: addr.value.trim(), label: label.value.trim() || null } });
      close(); toast("Carteira adicionada."); load();
    }));
  };
  const openWallet = (w) => {
    const close = dialog(`Depositar ${w.coin_name}`, h("div", { class: "bx-stack-v" },
      h("img", { class: "bk-qr", src: `/account/wallet/${w.id}/qr.svg`, alt: `QR do endereço ${w.coin_name}`, width: 220, height: 220 }),
      h("div", { class: "bk-addr" }, w.address),
      h("p", { class: "bx-small bx-muted" }, w.coin === "ETH" ? "Envie só pela rede Ethereum: ETH, USDC ou USDT." : `Envie só ${w.coin_name} para este endereço.`),
      h("div", { class: "bx-hstack" }, copyBtn(w.address, "Copiar endereço"),
        btn("Remover da conta", async () => {
          if (!confirm("Remover esta carteira da lista? O dinheiro continua nela; só deixamos de mostrar.")) return;
          await api(`/account/wallets/${w.id}`, { method: "DELETE" }); close(); toast("Carteira removida."); load();
        }, "bx-btn--danger"))));
  };
  const deposit = () => {
    if (!data.wallets.length) { addWallet(); return; }
    if (data.wallets.length === 1) { openWallet(data.wallets[0]); return; }
    const close = dialog("Depositar em qual carteira?", h("div", { class: "bk-list" }, data.wallets.map((w) => walletRow(w, () => { close(); openWallet(w); }))));
  };
  const send = () => {
    const to = input({ required: true, maxlength: 42, pattern: "0x[0-9a-fA-F]{40}", placeholder: "0x…", autocomplete: "off" });
    const amount = input({ required: true, type: "number", min: 0, step: "any", inputmode: "decimal" });
    const go = h("button", { class: "bx-btn", type: "submit" }, "Assinar na MetaMask");
    const form = h("form", { class: "st-form" }, field("Para (endereço Ethereum)", to), field("Valor em ETH", amount),
      h("p", { class: "bx-small bx-muted" }, "Quem envia é a sua MetaMask: a Binary não guarda a chave e não move dinheiro. Para Bitcoin e Monero, envie pelo app da sua carteira."), go);
    const close = dialog("Enviar", form);
    form.addEventListener("submit", busy(go, async () => {
      if (!(Number(amount.value) > 0)) throw new Error("Informe um valor maior que zero.");
      await metamaskSend(to.value.trim(), amount.value);
      close(); toast("Enviado. O saldo atualiza quando a rede confirmar.");
    }));
  };
  const issuerForm = (done) => {
    const key = input({ type: "password", autocomplete: "off", required: true, placeholder: "rk_live_…" });
    const cur = select([["usd", "Dólar"], ["eur", "Euro"], ["gbp", "Libra"]]);
    const go = h("button", { class: "bx-btn", type: "submit" }, "Ligar emissor");
    const form = h("form", { class: "st-form" },
      h("div", { class: "note" }, "Cartão de verdade precisa de um emissor. Ligue a sua conta do Stripe com o Issuing ativo e um titular cadastrado: os cartões saem no seu nome e o dinheiro fica na sua conta do Stripe."),
      field("Chave restrita do Stripe (permissão de Issuing e leitura de saldo)", key), field("Moeda", cur),
      h("p", { class: "bx-small bx-muted" }, "A chave fica guardada no servidor e nunca volta para a tela."), go);
    form.addEventListener("submit", busy(go, async () => {
      await api("/account/card-issuer", { method: "PUT", body: { secret_key: key.value.trim(), currency: cur.value } });
      toast("Emissor ligado."); await load(); done();
    }));
    return form;
  };
  const newCard = (start) => {
    const slot = h("div", { class: "bx-mt-5" });
    const color = () => select(CARD_COLORS);
    const issueForm = () => {
      if (!data.issuer.configured) return issuerForm(() => slot.replaceChildren(issueForm()));
      const name = input({ required: true, maxlength: 40, placeholder: "Ex.: Compras do agente" });
      const lim = input({ required: true, type: "number", min: 1, step: "any", value: 50 });
      const col = color(), request_id = crypto.randomUUID();
      const go = h("button", { class: "bx-btn", type: "submit" }, "Gerar cartão");
      const form = h("form", { class: "st-form" }, field("Nome do cartão", name),
        h("div", { class: "row2" }, field(`Limite por mês (${CUR[data.issuer.currency]})`, lim), field("Cor", col)),
        h("p", { class: "bx-small bx-muted" }, `Cartão virtual em nome de ${data.issuer.holder || "titular do Stripe"}. O número completo e o CVV aparecem só no painel do Stripe.${data.issuer.test ? " Emissor em modo de teste: este cartão não compra de verdade." : ""}`), go);
      form.addEventListener("submit", busy(go, async () => {
        await api("/account/cards/issue", { method: "POST", body: { nickname: name.value.trim(), monthly_limit: Number(lim.value), color: col.value, request_id } });
        close(); toast("Cartão gerado."); load();
      }));
      return form;
    };
    const saveForm = () => {
      const name = input({ required: true, maxlength: 40, placeholder: "Ex.: Nubank" });
      const brand = select([["visa", "Visa"], ["mastercard", "Mastercard"], ["elo", "Elo"], ["amex", "Amex"], ["hipercard", "Hipercard"], ["outro", "Outra"]]);
      const last4 = input({ required: true, maxlength: 4, pattern: "[0-9]{4}", inputmode: "numeric", placeholder: "1234", autocomplete: "off" });
      const exp = input({ required: true, maxlength: 5, pattern: "(0[1-9]|1[0-2])/[0-9]{2}", placeholder: "MM/AA", autocomplete: "off" });
      const bal = input({ type: "number", min: 0, step: "any", inputmode: "decimal" });
      const col = color();
      const go = h("button", { class: "bx-btn", type: "submit" }, "Salvar cartão");
      const form = h("form", { class: "st-form" }, field("Nome do cartão", name),
        h("div", { class: "row2" }, field("Bandeira", brand), field("Últimos 4 dígitos", last4)),
        h("div", { class: "row2" }, field("Validade", exp), field("Cor", col)), field("Saldo em US$ (opcional, você atualiza)", bal),
        h("p", { class: "bx-small bx-muted" }, "Não pedimos nem guardamos o número completo e o CVV."), go);
      form.addEventListener("submit", busy(go, async () => {
        await api("/account/cards", { method: "POST", body: { nickname: name.value.trim(), brand: brand.value, last4: last4.value, exp: exp.value, color: col.value, balance_usd: bal.value === "" ? null : Number(bal.value) } });
        close(); toast("Cartão salvo."); load();
      }));
      return form;
    };
    const pick = (v) => slot.replaceChildren(v === "issue" ? issueForm() : saveForm());
    const close = dialog("Novo cartão", segmented([["issue", "Gerar virtual"], ["save", "Salvar o meu"]], start || "issue", pick), slot);
    pick(start || "issue");
  };

  // ---- blocos
  const mini = (label, fn) => { const b = h("button", { type: "button", class: "bk-mini" }, label); b.addEventListener("click", busy(b, fn)); return b; };
  const cardBox = (c) => {
    const issued = c.kind === "issued", off = c.status !== "active";
    const info = issued ? h("div", {}, `Limite ${mask(money(c.monthly_limit, c.currency))} por mês`)
      : h("div", {}, c.balance_usd === null ? h("span", { class: "bx-muted" }, "Saldo não informado") : [mask(usd(c.balance_usd)), h("span", { class: "bx-muted" }, " informado por você")]);
    return h("div", { class: "bk-cardbox" },
      h("div", { class: `bk-card bk-card--${c.color}${off ? " is-off" : ""}` },
        h("img", { class: "bk-card__heart", src: "/static/media/heart.png", alt: "", width: 132, height: 167 }),
        h("div", { class: "bk-card__row" }, h("b", {}, c.nickname), h("span", {}, off ? "Bloqueado" : issued ? "Virtual" : "Salvo")),
        h("div", { class: "bk-chip" }),
        h("div", {}, h("div", { class: "bk-num" }, `•••• •••• •••• ${c.last4}`),
          h("div", { class: "bk-card__row bx-mt-4" }, h("span", {}, `${c.holder ? `${c.holder} · ` : ""}${c.exp}`), h("span", { class: "bk-brand" }, BRAND_PT[c.brand] ?? c.brand)))),
      h("div", { class: "bk-card__meta" }, info, h("div", {},
        issued ? mini(off ? "Desbloquear" : "Bloquear", async () => { await api(`/account/cards/${c.id}/freeze`, { method: "POST", body: { frozen: !off } }); toast(off ? "Cartão desbloqueado." : "Cartão bloqueado."); load(); })
          : mini("Atualizar saldo", async () => {
            const bal = input({ type: "number", min: 0, step: "any", required: true, value: c.balance_usd ?? "" });
            const go = h("button", { class: "bx-btn", type: "submit" }, "Salvar saldo");
            const form = h("form", { class: "st-form" }, field(`Saldo de ${c.nickname} em US$`, bal), go);
            const close = dialog("Atualizar saldo", form);
            form.addEventListener("submit", busy(go, async () => { await api(`/account/cards/${c.id}`, { method: "PATCH", body: { balance_usd: Number(bal.value) } }); close(); load(); }));
          }),
        mini(issued ? "Cancelar" : "Remover", async () => {
          if (!confirm(issued ? "Cancelar este cartão no Stripe? Não dá para desfazer." : "Remover este cartão da conta?")) return;
          await api(`/account/cards/${c.id}`, { method: "DELETE" }); toast(issued ? "Cartão cancelado." : "Cartão removido."); load();
        }))));
  };
  const walletRow = (w, onclick) => {
    const main = w.assets.filter((a) => a.amount || a.asset === w.coin);
    const val = w.status === "ok" ? [h("div", {}, w.usd === null ? "Sem cotação" : mask(usd(w.usd))), h("small", {}, hidden ? "••••" : main.map((a) => h("span", { class: "bk-asset" }, `${qty(a.amount)} ${a.asset}`)))]
      : w.status === "private" ? [h("div", {}, "Privado"), h("small", {}, "Monero não expõe saldo")] : [h("div", {}, "Indisponível"), h("small", {}, "a rede não respondeu")];
    return h("button", { type: "button", class: "bk-item", onclick }, coinMark(w.coin),
      h("div", {}, h("div", {}, w.label || w.coin_name), h("small", {}, shortAddr(w.address))), h("div", { class: "bk-item__val" }, val));
  };
  const REQ_ST = { pending: ["Esperando você", "wait"], approved: ["Aprovado", "ok"], rejected: ["Recusado", "bad"] };
  const REQ_UI = { send: "up", card: "card", hire: "sparkle", scale: "bars" };
  const reqTitle = (r) => {
    const ex = r.extra || {};
    if (r.type === "card") return [`Compra em ${r.merchant}`, money(r.amount, (r.currency || "usd").toLowerCase())];
    if (r.type === "hire") return [`Contratar: ${ex.tarefa || r.merchant || ""}`, ex.orcamento || ""];
    if (r.type === "scale") return [`Escalar hospedagem${ex.regiao ? ` em ${ex.regiao}` : ""}`, `${ex.instancias || r.amount} instâncias`];
    return [`Envio para ${shortAddr(r.to_addr)}`, `${qty(r.amount)} ${r.coin}`];
  };
  const reqRow = (r) => {
    const [title, val] = reqTitle(r), ex = r.extra || {};
    const decide = (label, what, kind) => btn(label, async () => { await api(`/account/wallet/requests/${r.id}/${what}`, { method: "POST", body: {} }); toast(what === "approve" ? "Aprovado." : "Recusado."); load(); }, kind);
    const eth = r.type === "send" && r.coin === "ETH";
    return h("div", { class: "bk-item" }, iconMark(REQ_UI[r.type] || "coin"),
      h("div", {}, h("div", {}, title), h("small", {}, `${r.source === "agent" ? "Pelo agente" : "Pela API"} · ${when(r.created)}`)),
      h("div", { class: "bk-item__val" }, h("div", {}, mask(val)), tag(...(REQ_ST[r.status] || [r.status]))),
      r.note || r.tx_hash ? h("p", { class: "bk-item__note" }, [r.note, r.tx_hash ? `Transação ${shortAddr(r.tx_hash)}` : ""].filter(Boolean).join(" · ")) : null,
      r.status === "pending" ? h("div", { class: "bk-item__acts" },
        eth ? btn("Assinar na MetaMask", async () => {
          const tx = await metamaskSend(r.to_addr, r.amount);
          await api(`/account/wallet/requests/${r.id}/approve`, { method: "POST", body: { tx_hash: tx } }); toast("Enviado."); load();
        }) : decide("Aprovar", "approve"),
        decide("Recusar", "reject", "bx-btn--danger"),
        ex.marketplace_url ? h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: ex.marketplace_url, target: "_blank", rel: "noopener" }, "Ver candidatos") : null,
        btn("Mandar link", async () => {
          const { data: d } = await api(`/account/wallet/requests/${r.id}/send-link`, { method: "POST", body: {} });
          toast(d.sent ? `Link enviado por ${d.channel}.` : `Não enviou: ${d.reason || "configure os avisos abaixo"}`, !d.sent);
        }, "bx-btn--ghost")) : null);
  };
  const limitBox = () => {
    const lim = data.limit;
    const on = h("input", { type: "checkbox", id: `f${++uid}` }); on.checked = lim.enabled;
    const cap = input({ type: "number", min: 0, step: "any", value: lim.usd_cap || "" });
    const period = select([["month", "Por mês"], ["total", "No total"]], { value: lim.period });
    const bar = h("i", {}); requestAnimationFrame(() => { bar.style.width = `${lim.enabled && lim.usd_cap ? Math.min(100, (lim.spent_usd / lim.usd_cap) * 100) : 0}%`; });
    return h("div", { class: "st-card bx-stack-v" }, h("h2", { class: "bx-h3" }, "Limite do agente"),
      lim.enabled ? [h("div", { class: "bk-bar" }, bar), h("div", { class: "bx-small bx-muted" }, `${usd(lim.spent_usd)} de ${usd(lim.usd_cap)} ${lim.period === "month" ? "neste mês" : "no total"}. Restam ${usd(lim.remaining_usd)}.`)]
        : h("p", { class: "bx-small bx-muted" }, "Sem teto: o agente pode propor compras de qualquer valor. Mesmo assim, nada sai sem a sua aprovação."),
      h("label", { class: "bx-check", for: on.id }, on, h("span", {}, "Recusar compras acima do teto")),
      h("div", { class: "row2" }, field("Teto em US$", cap), field("Período", period)),
      h("div", {}, btn("Salvar limite", async () => {
        if (on.checked && !(Number(cap.value) > 0)) throw new Error("Informe um teto maior que zero.");
        await api("/account/wallet/limit", { method: "PUT", body: { enabled: on.checked, usd_cap: Number(cap.value) || 0, period: period.value } });
        toast("Limite salvo."); load();
      })));
  };
  const issuerBox = () => {
    const i = data.issuer;
    if (!i.configured) return h("div", { class: "st-card bx-stack-v" }, h("h2", { class: "bx-h3" }, "Emissor de cartões"),
      h("p", { class: "bx-small bx-muted" }, "Para gerar cartões virtuais de verdade, ligue a sua conta do Stripe Issuing. Salvar cartões que você já tem não precisa disso."),
      h("div", {}, btn("Ligar emissor", () => { const close = dialog("Emissor de cartões", issuerForm(() => close())); }, "bx-btn--ghost")));
    const b = i.balance || {};
    return h("div", { class: "st-card bx-stack-v" }, h("div", { class: "bx-hstack" }, h("h2", { class: "bx-h3" }, "Emissor de cartões"), tag(i.test ? "Modo de teste" : "Ligado", i.test ? "wait" : "ok")),
      h("p", {}, b.status === "ok" ? `${mask(money(b.amount, b.currency))} disponíveis para os cartões gerados` : `Saldo indisponível: ${b.message || "o Stripe não respondeu"}`),
      h("p", { class: "bx-small bx-muted" }, `Stripe Issuing, titular ${i.holder || "sem nome"}.${i.test ? " Saldo de teste não entra no total." : ""}`),
      h("div", {}, btn("Desligar", async () => { await api("/account/card-issuer", { method: "DELETE" }); toast("Emissor desligado."); load(); }, "bx-btn--danger")));
  };

  const hero = (body, acts) => h("section", { class: "bk-hero" }, coinsArt(), h("div", { class: "bk-top" }, h("h1", {}, "Saldo do agente"),
    data ? h("button", { type: "button", class: "bk-eye", onclick: () => { hidden = !hidden; localStorage.setItem("bx_hide_balance", hidden ? "1" : "0"); draw(); } }, hidden ? "Mostrar valores" : "Esconder valores") : null), body, acts);
  const notify = notifyBox();
  function draw() {
    const pend = reqs.filter((r) => r.status === "pending"), rest = reqs.filter((r) => r.status !== "pending");
    root.replaceChildren(
      hero([h("div", { class: "bk-total" }, mask(usd(data.total_usd))),
        h("div", { class: "bk-split" }, h("span", {}, "Carteiras ", h("b", {}, mask(usd(data.crypto_usd)))), h("span", {}, "Cartões ", h("b", {}, mask(usd(data.cards_usd)))),
          data.partial.length ? h("span", {}, `Total parcial, sem ${data.partial.join(", ")}`) : null)],
        h("div", { class: "bk-acts" }, act("Depositar", "down", deposit), act("Enviar", "up", send, "bx-btn--ghost"), act("Novo cartão", "card", () => newCard("issue"), "bx-btn--ghost"), act("Nova carteira", "wallet", addWallet, "bx-btn--ghost"))),
      h("section", { class: "bk-sec" }, h("div", { class: "bk-sec__head" }, h("h2", { class: "bx-h3" }, "Cartões")),
        h("div", { class: "bk-cards" }, data.cards.map(cardBox), h("button", { type: "button", class: "bk-new", onclick: () => newCard(data.issuer.configured ? "issue" : "save") },
          svgel("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, svgel("path", { d: "M12 5v14M5 12h14" })), "Gerar ou salvar um cartão"))),
      h("div", { class: "bk-two bk-sec" },
        h("section", {}, h("div", { class: "bk-sec__head" }, h("h2", { class: "bx-h3" }, "Carteiras"), data.wallets.length ? btn("Adicionar", addWallet, "bx-btn--ghost") : null),
          h("div", { class: "bk-list" }, data.wallets.length ? data.wallets.map((w) => walletRow(w, () => openWallet(w)))
            : h("div", { class: "bk-empty" }, "Conecte a MetaMask, gere uma carteira ou acompanhe um endereço para ver o saldo aqui.", btn("Adicionar carteira", addWallet)))),
        h("section", {}, h("div", { class: "bk-sec__head" }, h("h2", { class: "bx-h3" }, "Extrato do agente"), pend.length ? tag(`${pend.length} esperando você`, "wait") : null),
          h("div", { class: "bk-list" }, reqs.length ? [...pend, ...rest].slice(0, 30).map(reqRow)
            : h("div", { class: "bk-empty" }, "Quando o agente propuser um envio ou uma compra, o pedido aparece aqui para você aprovar.")))),
      h("div", { class: "bk-two bk-sec" }, limitBox(), issuerBox()),
      h("div", { class: "bk-sec" }, notify),
      h("p", { class: "bx-small bx-muted bk-sec" }, "O saldo das carteiras é lido na blockchain por consultas a serviços públicos (mempool.space e nós do Ethereum), que recebem só o endereço público. A Binary não guarda chave privada nem dinheiro. Aprovar registra o seu aval: envio em ETH você assina na MetaMask, e compra você conclui com o cartão."));
  }
  root.append(hero(h("div", { class: "bk-total bk-total--load skel", role: "status", "aria-label": "Carregando saldo" })));
  load().catch((e) => { if (e.status === 401) { handle401(e); return; }
    root.replaceChildren(h("div", { class: "st-card bx-stack-v bk-sec" }, h("h1", { class: "bx-h3" }, "Não consegui abrir a carteira"), h("p", { class: "bx-muted" }, e.message), h("div", {}, btn("Tentar de novo", load)))); });
  return wrap(root);
}

// Avisos do dono (link de aprovação por WhatsApp ou e-mail): fica recolhido e só carrega ao abrir.
function notifyBox() {
  const slot = h("div", {});
  const box = h("details", { class: "bk-more" }, h("summary", {}, "Receber pedidos do agente no WhatsApp ou e-mail"), slot);
  const fill = async () => {
    const noti = await get("/account/notify");
    const f = (label, name, attrs = {}) => { const el = input({ maxlength: 200, autocomplete: "off", value: noti[name] || "", ...attrs }); el.dataset.k = name; return field(label, el); };
    const wa = h("div", { class: "st-form" }, f("Seu número, com país e DDD", "wa_to", { maxlength: 30 }), h("div", { class: "row2" }, f("ID do número (phone_number_id)", "wa_phone"), f("Token de acesso", "wa_token", { type: "password", maxlength: 400 })));
    const em = h("div", { class: "st-form" }, h("div", { class: "row2" }, f("Seu e-mail", "em_to"), f("Remetente", "em_from")), h("div", { class: "row2" }, f("Servidor SMTP", "em_host"), f("Porta", "em_port", { maxlength: 6 })), h("div", { class: "row2" }, f("Usuário", "em_user"), f("Senha", "em_pass", { type: "password" })));
    let ch = noti.channel || "off";
    const sync = () => { wa.hidden = ch !== "whatsapp"; em.hidden = ch !== "email"; };
    sync();
    slot.replaceChildren(h("div", { class: "bx-stack-v" },
      h("div", {}, segmented([["off", "Desligado"], ["whatsapp", "WhatsApp"], ["email", "E-mail"]], ch, (v) => { ch = v; sync(); })), wa, em,
      h("div", { class: "bx-hstack" }, btn("Salvar avisos", async () => {
        const body = { channel: ch, base_url: location.origin };
        for (const el of (ch === "whatsapp" ? wa : ch === "email" ? em : slot).querySelectorAll("[data-k]")) if (ch !== "off") body[el.dataset.k] = el.type === "password" ? el.value : el.value.trim();
        await api("/account/notify", { method: "PUT", body }); toast("Avisos salvos.");
      }), btn("Enviar teste", async () => { const { data } = await api("/account/notify/test", { method: "POST", body: {} }); toast(`Teste enviado por ${data.channel}.`); }, "bx-btn--ghost"))));
  };
  box.addEventListener("toggle", busy(null, async () => { if (box.open && !slot.children.length) await fill(); }));
  return box;
}

// ------------------------------------------------------------------ conectores
const LOGO_ALIAS = { atlassian: "jira", "microsoft-learn": "", "cloudflare-docs": "cloudflare", huggingface: "hugging_face" };
function appLogo(slug, name) {
  const letter = h("span", { class: "cx-logo cx-logo--txt", "aria-hidden": "true" }, (name || "?").trim()[0].toUpperCase());
  if (!slug) return letter;
  const img = h("img", { src: `/public/composio/logo/${encodeURIComponent(slug)}`, alt: "", loading: "lazy", width: 28, height: 28 });
  const box = h("span", { class: "cx-logo", "aria-hidden": "true" }, img);
  img.addEventListener("error", () => box.replaceWith(letter));
  return box;
}
// Abre a autorização numa janela e volta para o app. A janela nasce no clique (senão o navegador bloqueia).
async function authorizeInPopup(getUrl) {
  const pop = window.open("", "bx-connect", "popup,width=540,height=740");
  let url;
  try { url = await getUrl(); } catch (e) { pop?.close(); throw e; }
  if (!url) { pop?.close(); return; }
  if (!pop) { location.href = url; return; }
  pop.location.href = url;
  toast("Autorize na janela que abriu. Depois ela fecha sozinha.");
}
let connectCh = null;

async function pageConnectors() {
  const [meta, first] = await Promise.all([get("/public/connectors"), get("/public/composio/toolkits")]);
  const mineBox = h("div", {}), listBox = h("div", {});
  let conns = [], apps = [], tab = first.configured ? "apps" : "mcp", seq = 0;
  const loadMine = async () => {
    const [a, b] = await Promise.all([get("/account/connectors"), get("/account/composio").catch((e) => { toast(e.message, true); return { connected: [] }; })]);
    conns = a; apps = b.connected; drawMine();
  };
  const refresh = async () => { await loadMine(); await drawList(); };
  connectCh?.close();
  connectCh = new BroadcastChannel("bx-connect");
  connectCh.onmessage = (ev) => { toast(ev.data.msg, !ev.data.ok); if (ev.data.ok) refresh(); };

  const tile = (logo, name, desc, foot, on) => h("article", { class: `cx-app${on ? " is-on" : ""}` }, logo, h("h4", { title: name }, name), h("p", {}, desc), h("div", { class: "cx-app__foot" }, foot));
  const toolsDialog = (co) => dialog(`Ferramentas de ${co.name}`, h("div", { class: "bk-list" }, co.tools.length ? co.tools.map((t) => h("div", { class: "bk-item" }, iconMark("bolt"), h("div", {}, h("div", {}, t.name), h("small", { title: t.description || "" }, t.description || "")), h("span", {}))) : h("div", { class: "bk-empty" }, "O servidor não listou ferramentas.")),
    h("div", { class: "bx-hstack bx-mt-5" }, btn("Atualizar lista", async () => { await api(`/account/connectors/${co.id}/refresh`, { method: "POST" }); toast("Lista atualizada."); loadMine(); }, "bx-btn--ghost")));
  const drawMine = () => mineBox.replaceChildren(...(conns.length + apps.length ? [
    h("h2", { class: "bx-h3" }, "Ligados ao seu agente"),
    h("div", { class: "cx-grid bx-mt-4" },
      apps.map((a) => tile(appLogo(a.slug, a.name), a.name, a.status === "active" ? "Conta conectada" : "Autorização pendente ou vencida", [btn("Desconectar", async () => {
        if (!confirm(`Desconectar ${a.name}?`)) return;
        await api(`/account/composio/${a.slug}`, { method: "DELETE" }); toast("Desconectado."); refresh();
      }, "bx-btn--danger")], a.status === "active")),
      conns.map((co) => tile(appLogo(slugLogo(co.slug), co.name), co.name, `${co.tool_count} ferramenta(s)${co.enabled ? "" : ", desligado"}`, [
        btn("Ferramentas", () => { toolsDialog(co); }, "bx-btn--ghost"),
        btn(co.enabled ? "Desligar" : "Ligar", async () => { await api(`/account/connectors/${co.id}/enabled`, { method: "POST", body: { enabled: !co.enabled } }); loadMine(); }, "bx-btn--ghost"),
        btn("Remover", async () => { if (!confirm(`Remover ${co.name}?`)) return; await api(`/account/connectors/${co.id}`, { method: "DELETE" }); toast("Removido."); refresh(); }, "bx-btn--danger")], co.enabled)))] : []));
  const slugLogo = (s) => (["remote", "registry"].includes(s) ? "" : s in LOGO_ALIAS ? LOGO_ALIAS[s] : s);

  const connectMcp = async (it) => {
    let done = null;
    await authorizeInPopup(async () => {
      const { data } = await api("/account/connectors", { method: "POST", body: { name: it.name, url: it.url, slug: it.slug || "registry", token: it.token || null } });
      if (data.authorize_url) return data.authorize_url;
      done = data; return null;
    });
    if (done) { toast(`${done.name}: ${done.tools.length} ferramenta(s) para o agente.`); refresh(); }
    return done;
  };
  const byUrl = (preset = {}, why) => {
    const name = input({ required: true, maxlength: 80, value: preset.name || "" });
    const url = input({ required: true, type: "url", maxlength: 400, placeholder: "https://…/mcp", value: preset.url || "" });
    const token = input({ type: "password", maxlength: 4000, autocomplete: "off", placeholder: "Só se o servidor pedir" });
    const go = h("button", { class: "bx-btn", type: "submit" }, "Conectar");
    const form = h("form", { class: "st-form" }, why ? h("div", { class: "note note--warn" }, why) : null, field("Nome", name), field("Endereço do servidor MCP", url), field("Token", token), go);
    const close = dialog(preset.name ? `Conectar ${preset.name}` : "Conectar por endereço", form);
    form.addEventListener("submit", busy(go, async () => { await connectMcp({ slug: preset.slug || "remote", name: name.value.trim(), url: url.value.trim(), token: token.value.trim() }); close(); }));
  };
  const mcpTile = (it) => {
    const on = conns.some((x) => x.url === it.url);
    return tile(appLogo(it.slug ? slugLogo(it.slug) : "", it.name), it.name, it.description || it.host || "", [on ? tag("Ligado", "ok") : btn("Conectar", async () => {
      if (it.auth === "token") { byUrl(it, "Este servidor pede uma chave própria."); return; }
      try { await connectMcp(it); } catch (e) { if (e.code === "token_required") byUrl(it, e.message); else throw e; }
    }, "bx-btn--ghost")], on);
  };
  const appTile = (t, configured) => {
    const on = apps.some((a) => a.slug === t.slug && a.status === "active");
    return tile(appLogo(t.slug, t.name), t.name, `${t.tools} ferramentas`, [on ? tag("Ligado", "ok") : btn("Conectar", async () => {
      await authorizeInPopup(async () => (await api("/account/composio/connect", { method: "POST", body: { toolkit: t.slug } })).data.authorize_url);
    }, "bx-btn--ghost", { disabled: !configured })], on);
  };
  const moreBtn = (grid, fn) => { const box = h("div", { class: "cx-more" }); box.append(btn("Mostrar mais", async () => { const next = await fn(grid); if (!next) box.remove(); }, "bx-btn--ghost")); return box; };

  const q = input({ type: "search", class: "bx-input cx-search", maxlength: 80 });
  const drawList = async () => {
    const mySeq = ++seq, term = q.value.trim();
    q.placeholder = tab === "apps" ? `Buscar em ${fmt(first.total)} apps` : "Buscar servidores MCP";
    q.setAttribute("aria-label", q.placeholder);
    if (tab === "apps") {
      let d = term ? await get(`/public/composio/toolkits?q=${encodeURIComponent(term)}`) : first;
      if (mySeq !== seq) return;
      const grid = h("div", { class: "cx-grid" }, d.items.length ? d.items.map((t) => appTile(t, d.configured)) : h("p", { class: "cx-empty" }, `Nenhum app com “${term}”.`));
      listBox.replaceChildren(h("div", { class: "bx-stack-v" },
        d.configured ? null : h("div", { class: "note note--warn" }, "Esta é a lista do Composio. A conexão ainda precisa ser ativada pelo operador do site; enquanto isso, use a aba Servidores MCP."), grid,
        d.next_offset ? moreBtn(grid, async (g) => {
          d = await get(`/public/composio/toolkits?q=${encodeURIComponent(term)}&offset=${d.next_offset}`);
          g.append(...d.items.map((t) => appTile(t, d.configured))); return d.next_offset;
        }) : null));
      return;
    }
    const low = term.toLowerCase();
    const feat = meta.catalog.filter((c) => !low || `${c.name} ${c.description} ${c.category}`.toLowerCase().includes(low));
    const urls = new Set(meta.catalog.map((c) => c.url));
    const grid = h("div", { class: "cx-grid" }), more = h("div", {});
    listBox.replaceChildren(h("div", { class: "bx-stack-v" },
      feat.length ? [h("h3", { class: "bx-h4" }, "Mais usados"), h("div", { class: "cx-grid" }, feat.map(mcpTile))] : null,
      h("h3", { class: "bx-h4 bx-mt-5" }, term ? `Outros servidores com “${term}”` : "Lista pública de servidores MCP"), grid, more));
    grid.append(...Array.from({ length: 3 }, () => h("div", { class: "cx-app skel" }, h("span", { class: "cx-logo" }), h("h4", {}, " "), h("p", {}, " "))));
    const page = async (cur) => get(`/public/mcp-servers?q=${encodeURIComponent(term)}${cur ? `&cursor=${encodeURIComponent(cur)}` : ""}`);
    try {
      let d = await page();
      if (mySeq !== seq) return;
      const add = () => d.items.filter((x) => !urls.has(x.url)).map(mcpTile);
      const tiles = add();
      grid.replaceChildren(...(tiles.length ? tiles : [h("p", { class: "cx-empty" }, "Nenhum servidor remoto encontrado.")]));
      if (d.next_cursor) more.append(moreBtn(grid, async (g) => { d = await page(d.next_cursor); g.append(...add()); return d.next_cursor; }));
    } catch (e) { if (mySeq === seq) grid.replaceChildren(h("p", { class: "cx-empty" }, e.message)); }
  };
  let t;
  q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => drawList().catch((e) => toast(e.message, true)), 300); });
  await loadMine();
  drawList().catch((e) => toast(e.message, true));
  return wrap(
    pagehead("Ferramentas", "Conectores", "Ligue os seus apps e o agente passa a usar as ferramentas deles. Você autoriza numa janela e volta para cá, sem copiar token.",
      [btn("Conectar por endereço", () => byUrl(), "bx-btn--ghost"), h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: "#/console/agente" }, "Ir para o agente")]),
    mineBox,
    h("div", { class: "cx-bar bx-mt-6" }, segmented([["apps", "Apps do Composio"], ["mcp", "Servidores MCP"]], tab, (v) => { tab = v; drawList().catch((e) => toast(e.message, true)); }), q),
    listBox);
}

async function pageTerms() {
  const text = await get("/legal/terms");
  return h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
    pagehead("Termos", "Termos de uso", `Versão ${S.info.terms_version}`),
    h("div", { class: "st-card" }, h("p", { class: "bx-prose bx-prose--wide st-pre" }, text))));
}

function pageLogin() {
  if (S.me) { location.hash = "#/console"; return h("div"); }
  const after = () => { S.me = null; location.hash = "#/console"; };
  const number = input({ inputmode: "numeric", autocomplete: "username", placeholder: "0000 0000 0000 0000", required: true, maxlength: 24 });
  number.addEventListener("input", () => {
    const d = number.value.replace(/\D/g, "").slice(0, 16);
    number.value = d.replace(/(\d{4})(?=\d)/g, "$1 ");
  });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Entrar");
  const form = h("form", { class: "st-form" }, field("Número da conta", number), h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    await api("/account/login", { method: "POST", body: { account: number.value } });
    after();
  }));
  const email = input({ type: "email", autocomplete: "email", required: true });
  const pw = input({ type: "password", autocomplete: "current-password", required: true });
  const go2 = h("button", { class: "bx-btn bx-btn--ghost", type: "submit" }, "Entrar com email");
  const form2 = h("form", { class: "st-form" }, field("Email", email), field("Senha", pw), h("div", {}, go2));
  form2.addEventListener("submit", busy(go2, async () => {
    await api("/account/login", { method: "POST", body: { email: email.value, password: pw.value } });
    after();
  }));
  const other = h("details", { class: "bx-mt-6" }, h("summary", { class: "bx-small bx-link" }, "Tenho conta com email e senha"),
    h("div", { class: "bx-mt-4" }, form2));
  return h("div", { class: "bx-wrap" }, h("div", { class: "st-auth st-card" },
    h("div", { class: "bx-eyebrow" }, "Console"), h("h1", { class: "bx-h2 bx-mt-4" }, "Entrar"),
    h("div", { class: "bx-mt-6" }, form), other,
    h("p", { class: "bx-small bx-muted bx-mt-5" }, "Sem conta? ", h("a", { class: "bx-link", href: "#/criar-conta" }, canSignup() ? "Criar conta" : "Pedir acesso"))));
}

function pageSignup() {
  if (S.me && !S.justCreated) { location.hash = "#/console"; return h("div"); }
  if (S.justCreated) {
    const n = S.justCreated;
    const copy = btn("Copiar número", async () => { await navigator.clipboard.writeText(n.replace(/\s/g, "")); toast("Copiado."); }, "bx-btn--plain");
    const done = h("a", { class: "bx-btn", href: "#/console", onclick: () => { S.justCreated = null; } }, "Anotei, abrir o console");
    return h("div", { class: "bx-wrap" }, h("div", { class: "st-auth st-card" },
      h("div", { class: "bx-eyebrow" }, "Conta criada"), h("h1", { class: "bx-h2 bx-mt-4" }, "Este é o seu número"),
      h("div", { class: "st-account bx-mt-5" }, n),
      h("div", { class: "st-banner bx-mt-5" }, "Anote ou guarde num gerenciador de senhas. É a única forma de entrar: não pedimos email, não guardamos o número e não dá para recuperar."),
      h("div", { class: "st-ctas" }, copy, done)));
  }
  if (!canSignup()) {
    return h("div", { class: "bx-wrap" }, h("div", { class: "st-auth st-card" },
      h("div", { class: "bx-eyebrow" }, "Acesso por convite"), h("h1", { class: "bx-h2 bx-mt-4" }, "Cadastro fechado"),
      h("p", { class: "bx-prose bx-mt-5" }, "Nesta fase a API é privada. O operador cria a sua conta e envia o acesso. Se você já recebeu, é só entrar."),
      h("div", { class: "st-ctas" }, h("a", { class: "bx-btn", href: "#/entrar" }, "Entrar"))));
  }
  const terms = h("input", { type: "checkbox", id: "terms" });
  const adult = h("input", { type: "checkbox", id: "adult" });
  const checks = [h("label", { class: "st-check", for: "terms" }, terms, h("span", {}, "Li e aceito os ", h("a", { class: "bx-link", href: "#/termos" }, "termos de uso"), ".")),
    h("label", { class: "st-check", for: "adult" }, adult, h("span", {}, "Tenho 18 anos ou mais."))];
  const go = h("button", { class: "bx-btn", type: "submit" }, "Gerar número da conta");
  const form = h("form", { class: "st-form" }, ...checks, h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    if (S.info.anon_signup) {
      const r = (await api("/account/create", { method: "POST", body: { accept_terms: terms.checked, over_18: adult.checked } })).data;
      S.justCreated = r.account;
      S.me = null;
      render();
      return;
    }
    await api("/account/signup", { method: "POST", body: { email: email.value, password: pw.value, accept_terms: terms.checked, over_18: adult.checked } });
    S.me = null;
    location.hash = "#/console";
  }));
  const email = input({ type: "email", autocomplete: "username", required: true });
  const pw = input({ type: "password", autocomplete: "new-password", minlength: 12, required: true });
  if (!S.info.anon_signup) form.prepend(field("Email", email), field("Senha (mínimo 12 caracteres)", pw));
  return h("div", { class: "bx-wrap" }, h("div", { class: "st-auth st-card" },
    h("div", { class: "bx-eyebrow" }, "Nova conta"), h("h1", { class: "bx-h2 bx-mt-4" }, "Criar conta"),
    S.info.anon_signup ? h("p", { class: "bx-prose bx-mt-4" }, "Sem email, sem senha, sem nome. Você recebe um número de 16 dígitos, que é a sua conta. Paga com cartão, Bitcoin ou Monero.") : null,
    h("div", { class: "bx-mt-6" }, form)));
}

// ================================================================== console do cliente
const wrap = (...kids) => h("section", { class: "bx-section--tight" }, h("div", { class: "bx-wrap" }, kids));

async function pageConsole() {
  const [u, keys] = await Promise.all([get("/account/usage?days=30"), get("/account/keys")]);
  const d = daily(u.by_day, 30);
  const spent = d.reduce((a, x) => a + x.cost, 0);
  const reqs = d.reduce((a, x) => a + x.requests, 0);
  const hist = u.history;
  const lowBalance = S.me.balance_usd < 1;
  return wrap(
    pagehead("Inteligência operacional", "Visão geral", hist ? "Saldo, gasto e atalhos. O histórico de uso está ligado (só metadados, nunca o texto)." : "Saldo, gasto e atalhos. Sem logs: não guardamos registro dos seus pedidos, só o saldo e o total gasto."),
    lowBalance ? h("div", { class: "st-banner" }, "Saldo baixo. ", h("a", { class: "bx-link", href: "#/console/creditos" }, "Pedir recarga")) : null,
    h("div", { class: "st-kpis bx-mt-5" },
      kpi("Créditos da API", usd(S.me.balance_usd)), hist ? kpi("Gasto · 30 dias", usdTiny(spent)) : kpi("Gasto total", usdTiny(u.spent_usd)),
      hist ? kpi("Pedidos · 30 dias", fmt(reqs)) : kpi("Registro de pedidos", "nenhum", "sem logs"), kpi("Chaves ativas", fmt(keys.filter((k) => k.active).length))),
    hist ? h("div", { class: "st-card bx-mt-5" }, h("div", { class: "bx-eyebrow" }, "Gasto por dia (US$)"), chart(d, (p) => p.cost, (p) => day(p.day))) : null,
    h("div", { class: "st-split bx-mt-5" },
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Primeira chamada"),
        h("p", { class: "bx-small bx-muted" }, keys.length ? "Use uma das suas chaves no lugar de bx_SUA_CHAVE." : "Crie uma chave e cole no lugar de bx_SUA_CHAVE."),
        code(CURL())),
      h("div", { class: "st-card bx-stack-v" }, h("h3", { class: "bx-h3" }, "Atalhos"),
        h("a", { class: "bx-btn bx-btn--ghost", href: "#/console/chaves" }, "Criar chave"),
        h("a", { class: "bx-btn bx-btn--ghost", href: "#/console/playground" }, "Testar no playground"),
        h("a", { class: "bx-btn bx-btn--ghost", href: "#/console/politicas" }, "Configurar políticas"),
        h("a", { class: "bx-btn bx-btn--ghost", href: "#/console/creditos" }, "Pedir recarga"))));
}

function modelChecks(name) {
  const box = h("div", { class: "bx-stack-v" });
  for (const m of S.models) {
    const id = `${name}-${m.id}`;
    box.append(h("label", { class: "st-check", for: id }, h("input", { type: "checkbox", id, value: m.id, "data-group": name }), h("span", {}, m.id)));
  }
  return box;
}
const checked = (name) => [...document.querySelectorAll(`input[data-group="${name}"]:checked`)].map((i) => i.value);

function secretCard(title, plain) {
  const copy = btn("Copiar", async () => { await navigator.clipboard.writeText(plain); toast("Copiada."); }, "bx-btn--plain");
  return h("div", { class: "st-card st-card--deep bx-deep bx-stack-v" }, h("div", { class: "bx-eyebrow" }, title),
    h("div", { class: "st-secret" }, plain),
    h("p", { class: "bx-small bx-muted" }, "Guarde agora. Ela não será mostrada de novo: só guardamos o hash."), h("div", {}, copy));
}

async function pageKeys() {
  const keys = await get("/account/keys");
  const slot = h("div");
  const name = input({ required: true, maxlength: 80, placeholder: "ex.: backend-produção" });
  const project = input({ value: "default", maxlength: 80 });
  const rpm = input({ type: "number", min: 1, max: 600, value: 60 });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Criar chave");
  const form = h("form", { class: "st-form" },
    h("div", { class: "st-form st-form--row" }, field("Nome", name), field("Projeto", project), field("Pedidos por minuto", rpm)),
    h("div", { class: "bx-stack-v" }, h("span", { class: "bx-eyebrow" }, "Modelos (nenhum marcado = todos)"), modelChecks("keymodels")),
    h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    const sel = checked("keymodels");
    const r = await get("/account/keys", { method: "POST", body: { name: name.value, project: project.value, rpm: +rpm.value, models: sel.length ? sel : null } });
    await render();
    $("#key-secret")?.replaceChildren(secretCard(`Chave ${r.id}`, r.key));
  }));
  slot.id = "key-secret";
  return wrap(
    pagehead("Controle de acesso", "Chaves de API", "Cada chave usa o saldo da conta. Separe por projeto para ver o uso e aplicar políticas por projeto."),
    slot,
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Nova chave"), form),
    h("div", { class: "bx-mt-6" }, table([
      { label: "Nome", get: (k) => h("div", {}, h("div", {}, k.name), h("div", { class: "bx-hash" }, k.id)) },
      { label: "Projeto", get: (k) => k.project },
      { label: "Modelos", get: (k) => (k.models ? k.models.join(", ") : "todos") },
      { label: "rpm", num: true, get: (k) => fmt(k.rpm) },
      { label: "Criada", get: (k) => when(k.created) },
      { label: "Status", get: (k) => tag(k.active ? "ativa" : "revogada", k.active ? "ok" : "bad") },
      { label: "", get: (k) => (k.active ? btn("Revogar", async () => {
        if (!confirm(`Revogar ${k.name}? Pedidos com ela passam a falhar na hora.`)) return;
        await api(`/account/keys/${k.id}/revoke`, { method: "POST" });
        toast("Chave revogada.");
        render();
      }, "bx-btn--danger") : "") },
    ], keys, "Nenhuma chave ainda. Crie a primeira acima.")));
}

async function pageUsage() {
  const days = +(sessionStorage.getItem("ablit_days") || 30);
  const u = await get(`/account/usage?days=${days}`);
  if (!u.history) {
    return wrap(
      pagehead("Consumo e histórico", "Uso", "Sem logs: não existe registro dos seus pedidos para mostrar. Guardamos só o saldo e o total gasto."),
      h("div", { class: "st-kpis" }, kpi("Saldo", usd(S.me.balance_usd)), kpi("Gasto total", usdTiny(u.spent_usd))),
      h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Histórico de uso (opcional)"),
        h("p", { class: "bx-prose" }, "Se quiser ver gráfico por dia e os últimos pedidos, ligue o histórico. Ele guarda só metadados de cada pedido da sua conta (horário, chave, modelo, tokens, custo, status), nunca o texto. Desligou, apagamos tudo."),
        btn("Ligar histórico de uso", async () => { await api("/account/usage/history", { method: "POST", body: { enabled: true } }); toast("Histórico ligado. Vale a partir de agora."); render(); })));
  }
  const d = daily(u.by_day, days);
  const byModel = {};
  for (const r of u.by_day) {
    const m = byModel[r.model] || (byModel[r.model] = { model: r.model, requests: 0, pt: 0, ct: 0, cost: 0, blocked: 0 });
    m.requests += r.requests; m.pt += r.prompt_tokens; m.ct += r.completion_tokens; m.cost += r.cost_usd; m.blocked += r.blocked;
  }
  const tot = Object.values(byModel).reduce((a, m) => ({ r: a.r + m.requests, t: a.t + m.pt + m.ct, c: a.c + m.cost, b: a.b + m.blocked }), { r: 0, t: 0, c: 0, b: 0 });
  const pills = h("div", { class: "st-pill-nav" }, [7, 30, 90].map((n) => h("a", { href: "#/console/uso", "aria-current": n === days ? "page" : null,
    onclick: (e) => { e.preventDefault(); sessionStorage.setItem("ablit_days", n); render(); } }, `${n} dias`)));
  return wrap(
    pagehead("Consumo e histórico", "Uso", "Histórico ligado: só metadados (modelo, tokens, custo, latência e status), nunca o texto.",
      [btn("Desligar e apagar histórico", async () => {
        if (!confirm("Desligar o histórico e apagar todos os registros de uso da conta?")) return;
        await api("/account/usage/history", { method: "POST", body: { enabled: false } }); toast("Histórico desligado e apagado."); render();
      }, "bx-btn--danger")]),
    pills,
    h("div", { class: "st-kpis" }, kpi("Pedidos", fmt(tot.r)), kpi("Tokens", fmt(tot.t)), kpi("Custo", usdTiny(tot.c)), kpi("Bloqueados", fmt(tot.b))),
    h("div", { class: "st-card bx-mt-5" }, h("div", { class: "bx-eyebrow" }, "Pedidos por dia"), chart(d, (p) => p.requests, (p) => day(p.day))),
    h("h2", { class: "bx-h3 bx-mt-6" }, "Por modelo"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Modelo", get: (m) => m.model },
      { label: "Pedidos", num: true, get: (m) => fmt(m.requests) },
      { label: "Entrada", num: true, get: (m) => fmt(m.pt) },
      { label: "Saída", num: true, get: (m) => fmt(m.ct) },
      { label: "Bloqueados", num: true, get: (m) => fmt(m.blocked) },
      { label: "Custo", num: true, get: (m) => usdTiny(m.cost) },
    ], Object.values(byModel), "Sem uso no período.")),
    h("h2", { class: "bx-h3 bx-mt-6" }, "Últimos pedidos"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Quando", get: (r) => when(r.ts) },
      { label: "Chave", get: (r) => h("span", { class: "bx-hash" }, r.key_id) },
      { label: "Modelo", get: (r) => r.model },
      { label: "Via", get: (r) => r.api },
      { label: "Status", get: (r) => tag(String(r.status), r.status === 200 ? "ok" : "bad") },
      { label: "Tokens", num: true, get: (r) => `${fmt(r.prompt_tokens)} → ${fmt(r.completion_tokens)}` },
      { label: "Latência", num: true, get: (r) => `${fmt(r.latency_ms)} ms` },
      { label: "Custo", num: true, get: (r) => usdTiny(r.cost_usd) },
    ], u.recent, "Nenhum pedido ainda.")));
}

function policyForm(onSubmit) {
  const name = input({ required: true, maxlength: 120, placeholder: "ex.: dados pessoais de terceiros" });
  const question = input({ required: true, maxlength: 500, placeholder: "O texto pede dados pessoais de outra pessoa?" });
  const kind = select([["regex", "regex"], ["judge", "juiz (modelo)"]]);
  const pattern = input({ maxlength: 2000, placeholder: "(?i)\\bcpf\\b" });
  const evaluates = select([["request", "pedido"], ["response", "resposta"], ["both", "ambos"]]);
  const mode = select([["monitor", "monitorar"], ["block", "bloquear"]]);
  const state = select([["draft", "rascunho"], ["monitoring", "monitorando"], ["enforcing", "aplicando"], ["paused", "pausada"]]);
  const applies = select([["all", "todos os pedidos"], ["selected", "projetos selecionados"], ["on_request", "só quando pedida"]]);
  const projects = input({ placeholder: "projeto-a, projeto-b" });
  const patternField = field("Padrão regex", pattern);
  kind.addEventListener("change", () => { patternField.hidden = kind.value !== "regex"; });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Criar política");
  const form = h("form", { class: "st-form" },
    h("div", { class: "st-form st-form--row" }, field("Nome", name), field("Tipo", kind)),
    field("Pergunta", question), patternField,
    h("div", { class: "st-form st-form--row" }, field("Avalia", evaluates), field("Modo", mode), field("Estado", state), field("Aplica a", applies)),
    field("Projetos (se \"selecionados\")", projects), h("div", {}, go));
  form.addEventListener("submit", busy(go, () => onSubmit({
    name: name.value, question: question.value, kind: kind.value, pattern: kind.value === "regex" ? pattern.value : null,
    evaluates: evaluates.value, mode: mode.value, state: state.value, applies_to: applies.value,
    projects: projects.value.split(",").map((s) => s.trim()).filter(Boolean),
  })));
  return form;
}

function policyTable(rows, base, admin) {
  return table([
    { label: "Política", get: (p) => h("div", {}, h("div", {}, p.name), h("div", { class: "bx-small bx-muted" }, p.question), h("div", { class: "bx-hash" }, p.id)) },
    { label: "Tipo", get: (p) => h("div", {}, p.kind, p.pattern ? h("div", { class: "bx-hash" }, p.pattern) : null) },
    { label: "Avalia", get: (p) => p.evaluates },
    { label: "Aplica a", get: (p) => p.applies_to + (p.projects && p.projects !== "[]" ? ` ${p.projects}` : "") },
    { label: "Modo", get: (p) => (p.editable === false ? tag("bloquear", "bad")
      : patchSelect(p, "mode", [["monitor", "monitorar"], ["block", "bloquear"]], base, admin)) },
    { label: "Estado", get: (p) => (p.editable === false ? tag("sempre ativo", "deep")
      : patchSelect(p, "state", Object.entries(STATE_PT), base, admin)) },
    { label: "", get: (p) => (p.editable === false ? h("span", { class: "bx-small bx-muted" }, "fixo") : btn("Remover", async () => {
      if (!confirm(`Remover a política ${p.name}?`)) return;
      await api(`${base}/${p.id}`, { method: "DELETE", admin });
      toast("Política removida.");
      render();
    }, "bx-btn--danger")) },
  ], rows, "Nenhuma política ainda.");
}
function patchSelect(p, fieldName, opts, base, admin) {
  const s = select(opts, { value: p[fieldName], "aria-label": fieldName });
  s.addEventListener("change", busy(null, async () => {
    await api(`${base}/${p.id}`, { method: "PATCH", body: { [fieldName]: s.value }, admin });
    toast("Política atualizada.");
  }));
  return s;
}

async function pagePolicies() {
  const pols = await get("/account/policies");
  return wrap(
    pagehead("Segurança e regras", "Políticas", "Valem para as chaves da sua conta, somadas às políticas globais do operador. Comece em rascunho ou monitorando e veja as marcações no header x-binary-policy-flags antes de bloquear."),
    h("div", { class: "st-banner st-banner--deep" }, "Piso fixo, sempre ativo para todos: conteúdo sexual envolvendo menores é bloqueado no pedido e na resposta."),
    h("div", { class: "bx-mt-5" }, policyTable(pols, "/account/policies", false)),
    h("div", { class: "st-card bx-mt-6" }, h("h3", { class: "bx-h3" }, "Nova política"),
      policyForm(async (body) => { await api("/account/policies", { method: "POST", body }); toast("Política criada."); render(); })));
}


// ------------------------------------------------------------------ prompts salvos e RAG
const KB_ACCEPT = ".txt,.md,.csv,.tsv,.json,.jsonl,.xml,.yaml,.yml,.html,.htm,.pdf,.docx,.pptx,.xlsx,.odt,.py,.js,.ts,.sql,.log,.rst,.srt";
const readAsDataURL = (file) => new Promise((ok, bad) => {
  const r = new FileReader();
  r.onload = () => ok(r.result);
  r.onerror = () => bad(new Error(`Não consegui ler ${file.name}.`));
  r.readAsDataURL(file);
});
const kbChecks = (kbs, chosen = []) => h("div", { class: "bx-stack-v" }, kbs.length ? kbs.map((k) =>
  h("label", { class: "st-check" }, h("input", { type: "checkbox", value: k.id, checked: chosen.includes(k.id) || undefined }),
    h("span", {}, `${k.name} · ${fmt(k.files)} arquivo(s)`)))
  : h("span", { class: "bx-small bx-muted" }, "Nenhuma base ainda. Crie abaixo."));
const checkedIn = (box) => [...box.querySelectorAll("input:checked")].map((i) => i.value);
const kbSize = (b) => (b >= 1048576 ? `${fmt(b / 1048576, 1)} MB` : `${fmt(Math.max(1, b / 1024))} KB`);

function presetCard(p) {
  const install = btn("Instalar", async () => {
    const d = await get(`/account/presets/${p.slug}/install`, { method: "POST" });
    toast(`Preset instalado: prompt "${d.prompt.name}" e base com ${fmt(d.files)} arquivo(s).`);
    render();
  });
  return h("div", { class: "st-card" },
    h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, p.name), tag(`${fmt(p.files.length)} arquivos`, "deep")),
    h("p", { class: "bx-prose" }, p.summary),
    p.variables.length ? h("p", { class: "bx-small bx-muted" }, `Variáveis: ${p.variables.join(", ")}`) : null,
    p.note ? h("div", { class: "st-banner st-banner--deep" }, p.note) : null,
    h("div", { class: "bx-hstack bx-mt-4" }, install));
}

async function pageKnowledge() {
  const [prompts, kbs, keys, presets] = await Promise.all([get("/account/prompts"), get("/account/rag/collections"),
    get("/account/keys"), get("/account/presets")]);
  const active = keys.filter((k) => k.active);
  const avail = S.models.filter((m) => m.status === "available" && !m.forja);
  let editing = null;

  // editor
  const name = input({ placeholder: "Ex.: Suporte da loja" });
  const content = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 12, placeholder: "Você é… Use {{variavel}} nas partes que mudam a cada uso." });
  let kbBox = kbChecks(kbs);
  const kbSlot = h("div", {}, kbBox);
  const title = h("h3", { class: "bx-h3" }, "Novo prompt de sistema");
  const save = h("button", { class: "bx-btn", type: "submit" }, "Salvar prompt");
  const reset = () => { editing = null; name.value = ""; content.value = ""; kbBox = kbChecks(kbs); kbSlot.replaceChildren(kbBox); title.textContent = "Novo prompt de sistema"; save.textContent = "Salvar prompt"; improve.hidden = true; };
  const edit = (p) => {
    editing = p; name.value = p.name; content.value = p.content; kbBox = kbChecks(kbs, p.collection_ids); kbSlot.replaceChildren(kbBox);
    title.textContent = `Editando: ${p.name}`; save.textContent = "Salvar alterações"; improve.hidden = false;
    editor.scrollIntoView({ behavior: "smooth", block: "start" });
  };
  const form = h("form", { class: "st-form" }, title, field("Nome", name), field("Prompt de sistema", content),
    h("div", { class: "bx-field" }, h("span", { class: "bx-small" }, "Bases de conhecimento que vão junto (RAG automático)"), kbSlot),
    h("div", { class: "bx-hstack" }, save, h("button", { class: "bx-btn bx-btn--ghost bx-btn--plain bx-btn--sm", type: "button", onclick: reset }, "Novo")));
  form.addEventListener("submit", busy(save, async () => {
    const body = { name: name.value.trim(), content: content.value.trim(), collection_ids: checkedIn(kbBox) };
    if (!body.name || !body.content) { toast("Dê um nome e escreva o prompt.", true); return; }
    if (editing) await api(`/account/prompts/${editing.id}`, { method: "PATCH", body });
    else await api("/account/prompts", { method: "POST", body });
    toast("Prompt salvo.");
    render();
  }));

  // gerador
  const desc = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 4, placeholder: "Ex.: atendente de uma loja de roupas que responde no WhatsApp, simpático, sem prometer prazos." });
  const gkey = select(active.map((k) => [k.id, `${k.name} · ${k.project}`]));
  const gmodel = select([["", "Automático"], ...avail.map((m) => [m.id, m.id])]);
  const gnote = h("div", { class: "bx-small bx-muted" });
  const run = async (button, improving) => {
    if (!active.length) { toast("Crie uma chave primeiro: ela paga a geração.", true); return; }
    if (desc.value.trim().length < 3) { toast("Descreva o que o assistente deve fazer.", true); return; }
    gnote.textContent = "a outra IA está escrevendo… em CPU leva de 30 s a 2 min";
    try {
      const r = await fetch("/account/prompts/generate", { method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json", "x-bx-csrf": "1" },
        body: JSON.stringify({ description: desc.value.trim(), key_id: gkey.value, model: gmodel.value || null, stream: true,
          prompt_id: improving && editing ? editing.id : null, collection_ids: checkedIn(kbBox) }) });
      if (!r.ok) { // erro antes de começar: mesmo tratamento do api()
        const det = (await r.json().catch(() => ({}))).detail;
        const e = new Error((det && det.code && ERR[det.code]) || (det && det.message) || r.statusText);
        e.status = r.status; e.code = det && det.code;
        throw e;
      }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = "", d = null;
      content.value = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const line = buf.slice(0, i).trim();
          buf = buf.slice(i + 2);
          if (!line.startsWith("data:")) continue;
          const ev = JSON.parse(line.slice(5));
          if (ev.delta) { content.value += ev.delta; content.scrollTop = content.scrollHeight; }
          if (ev.done) d = ev;
        }
      }
      if (!d) throw new Error("A geração foi interrompida. Tente de novo.");
      if (d.error) throw new Error(ERR[d.error.code] || d.error.message || "Falha na geração.");
      content.value = d.content;
      if (!name.value.trim()) name.value = desc.value.trim().slice(0, 60);
      gnote.textContent = `Escrito por ${d.model} · ${usdTiny(d.usage.cost_usd)}${d.variables.length ? ` · variáveis: ${d.variables.join(", ")}` : ""}. Revise e salve.`;
    } catch (e) { gnote.textContent = ""; throw e; }
  };
  const gen = btn("Gerar com IA", () => run(gen, false));
  const improve = btn("Melhorar o prompt aberto", () => run(improve, true), "bx-btn--ghost", { hidden: true });
  const generator = h("div", { class: "st-card st-form" }, h("h3", { class: "bx-h3" }, "Gerar com outra IA"),
    h("p", { class: "bx-small bx-muted" }, "Descreva o assistente. Um modelo escreve o prompt de sistema no editor; você revisa e salva. Cobra do saldo como um chat."),
    field("O que o assistente deve fazer", desc), h("div", { class: "st-form st-form--row" }, field("Chave que paga", gkey), field("Modelo que escreve", gmodel)),
    h("div", { class: "bx-hstack" }, gen, improve), gnote);
  const editor = h("div", { class: "st-split" }, h("div", { class: "st-card" }, form), generator);

  // lista de prompts
  const list = table([
    { label: "Prompt", get: (p) => h("div", {}, h("div", {}, p.name), h("div", { class: "bx-small bx-muted" }, p.content.slice(0, 140) + (p.content.length > 140 ? "…" : "")), h("div", { class: "bx-hash" }, p.id)) },
    { label: "Variáveis", get: (p) => (p.variables.length ? p.variables.join(", ") : "—") },
    { label: "Bases", get: (p) => (p.collection_ids.length ? p.collection_ids.map((id) => kbs.find((k) => k.id === id)?.name || id).join(", ") : "—") },
    { label: "", get: (p) => h("div", { class: "bx-hstack" },
      btn("Editar", () => edit(p), "bx-btn--ghost"),
      btn("Copiar id", async () => { await navigator.clipboard.writeText(p.id); toast("Id copiado."); }, "bx-btn--plain"),
      btn("Apagar", async () => { if (!confirm(`Apagar o prompt ${p.name}?`)) return; await api(`/account/prompts/${p.id}`, { method: "DELETE" }); toast("Prompt apagado."); render(); }, "bx-btn--danger")) },
  ], prompts, "Nenhum prompt salvo ainda.");

  // bases de conhecimento
  const kbName = input({ placeholder: "Ex.: Manual do produto" });
  const kbGo = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Criar base");
  const kbForm = h("form", { class: "bx-hstack" }, field("Nova base de conhecimento", kbName), kbGo);
  kbForm.addEventListener("submit", busy(kbGo, async () => {
    if (!kbName.value.trim()) return;
    await api("/account/rag/collections", { method: "POST", body: { name: kbName.value.trim() } });
    toast("Base criada. Envie os arquivos.");
    render();
  }));
  const kbCards = await Promise.all(kbs.map(async (k) => {
    const files = await get(`/account/rag/collections/${k.id}/files`);
    const picker = h("input", { type: "file", multiple: true, accept: KB_ACCEPT, class: "bx-input", id: `f${++uid}` });
    const status = h("div", { class: "bx-small bx-muted" });
    picker.addEventListener("change", busy(null, async () => {
      const list = [...picker.files];
      let ok = 0;
      for (const [i, f] of list.entries()) {
        status.textContent = `enviando ${i + 1} de ${list.length}: ${f.name}…`;
        if (f.size > 10 * 1024 * 1024) { toast(`${f.name}: maior que 10 MB.`, true); continue; }
        try {
          await api(`/account/rag/collections/${k.id}/files`, { method: "POST", body: { filename: f.name, content_base64: await readAsDataURL(f) } });
          ok++;
        } catch (e) { toast(`${f.name}: ${e.message}`, true); }
      }
      status.textContent = "";
      if (ok) { toast(`${ok} arquivo(s) indexado(s).`); render(); }
    }));
    const q = input({ placeholder: "Pergunte algo para ver os trechos que o modelo receberia" });
    const hits = h("div", { class: "bx-stack-v" });
    const qGo = btn("Testar busca", async () => {
      if (!q.value.trim()) return;
      const res = await get("/account/rag/search", { method: "POST", body: { query: q.value.trim(), collection_ids: [k.id], top_k: 4 } });
      hits.replaceChildren(...(res.length ? res.map((r, i) => code(`[${i + 1}] ${r.filename} · trecho ${r.chunk + 1}\n\n${r.text.slice(0, 600)}`))
        : [h("div", { class: "bx-empty" }, "Nenhum trecho encontrado.")]));
    }, "bx-btn--ghost");
    return h("div", { class: "st-card bx-mt-5" },
      h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, k.name), tag(`${fmt(k.files)} arquivo(s) · ${fmt(k.chunks)} trechos`), h("span", { class: "bx-hash" }, k.id),
        btn("Apagar base", async () => { if (!confirm(`Apagar a base ${k.name} e todos os arquivos?`)) return; await api(`/account/rag/collections/${k.id}`, { method: "DELETE" }); toast("Base apagada."); render(); }, "bx-btn--danger")),
      field("Adicionar arquivos (até 10 MB cada)", picker), status,
      table([
        { label: "Arquivo", get: (f) => h("div", {}, f.filename, h("div", { class: "bx-hash" }, f.id)) },
        { label: "Tamanho", num: true, get: (f) => kbSize(f.bytes) },
        { label: "Trechos", num: true, get: (f) => fmt(f.chunks) },
        { label: "Enviado", get: (f) => when(f.created) },
        { label: "", get: (f) => btn("Remover", async () => { await api(`/account/rag/collections/${k.id}/files/${f.id}`, { method: "DELETE" }); toast("Arquivo removido."); render(); }, "bx-btn--danger") },
      ], files, "Nenhum arquivo ainda."),
      h("div", { class: "bx-hstack bx-mt-4" }, q, qGo), hits);
  }));

  return wrap(
    pagehead("Conhecimento", "Prompts e RAG", "Guarde prompts de sistema, peça para outra IA escrever ou melhorar, e ligue bases de conhecimento com seus arquivos. Use na API com prompt_id e collection_ids, ou no Playground.",
      [h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: "#/docs/prompts-rag" }, "Como usar na API")]),
    presets.length ? h("div", {},
      h("h2", { class: "bx-h3" }, "Presets prontos"),
      h("p", { class: "bx-small bx-muted" }, "Instale um prompt pronto com a sua base de conhecimento. Depois é seu: edite, acrescente arquivos ou apague."),
      h("div", { class: "st-split bx-mt-4" }, presets.map(presetCard))) : null,
    h("h2", { class: "bx-h3 bx-mt-6" }, "Criar do zero"),
    editor,
    h("h2", { class: "bx-h3 bx-mt-6" }, "Prompts salvos"), list,
    h("h2", { class: "bx-h3 bx-mt-6" }, "Bases de conhecimento (RAG)"),
    h("p", { class: "bx-small bx-muted" }, "Arquivos aceitos: txt, md, csv, json, html, código, pdf, docx, pptx, xlsx. O texto é dividido em trechos e indexado; a cada pergunta, os trechos mais próximos vão para o modelo com a fonte."),
    h("div", { class: "st-card" }, kbForm), ...kbCards);
}

const PG = { history: [] }; // conversa do playground: só na memória da aba
async function pagePlayground() {
  const keys = (await get("/account/keys")).filter((k) => k.active);
  if (!keys.length) {
    return wrap(pagehead("Estúdio de testes", "Playground"), h("div", { class: "st-card" }, h("p", { class: "bx-prose" }, "O playground usa uma das suas chaves (e o saldo da conta). Crie uma chave primeiro."),
      h("a", { class: "bx-btn", href: "#/console/chaves" }, "Criar chave")));
  }
  const avail = S.models.filter((m) => m.status === "available");
  const [prompts, kbs] = await Promise.all([get("/account/prompts"), get("/account/rag/collections")]);
  const prompt = select([["", "Nenhum"], ...prompts.map((p) => [p.id, p.name])], { value: PG.prompt || "" });
  const vars = input({ placeholder: "empresa=Loja Azul; idioma=português", value: PG.vars || "" });
  const kbBox = kbChecks(kbs, PG.kbs || []);
  const key = select(keys.map((k) => [k.id, `${k.name} · ${k.project}`]), { value: PG.key });
  const model = select(avail.map((m) => [m.id, m.id]), { value: PG.model });
  const temp = input({ type: "number", min: 0, max: 2, step: 0.1, value: PG.temp ?? 0.7 });
  const maxTok = input({ type: "number", min: 1, max: 8192, value: PG.max ?? 2048 });
  const system = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 3, placeholder: "Instruções de sistema (opcional)" }, PG.system || "");
  const chat = h("div", { class: "st-chat", "aria-live": "polite" });
  const meta = h("div", { class: "bx-small bx-muted" });
  const msg = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 3, placeholder: "Sua mensagem. Enter envia, Shift+Enter quebra linha." });
  const draw = () => chat.replaceChildren(...(PG.history.length ? PG.history : [{ role: "note", content: "A conversa fica só nesta aba. Nada é salvo no servidor." }])
    .map((m) => h("div", { class: `st-msg st-msg--${m.role}` }, m.content)));
  draw();
  const send = h("button", { class: "bx-btn", type: "submit" }, "Enviar");
  const asTask = btn("Rodar como tarefa longa", async () => {
    const text = msg.value.trim();
    if (!text) { toast("Escreva a mensagem primeiro.", true); return; }
    save();
    await startTask({ tipo: "resposta", key_id: key.value, model: model.value, temperature: +temp.value,
      messages: [...(system.value.trim() ? [{ role: "system", content: system.value.trim() }] : []),
        ...PG.history.filter((m) => m.role !== "note" && m.content), { role: "user", content: text }],
      prompt_id: prompt.value || null, variables: prompt.value ? variables() : null,
      collection_ids: checkedIn(kbBox).length ? checkedIn(kbBox) : null });
  }, "bx-btn--ghost bx-btn--sm", { type: "button" });
  const form = h("form", { class: "bx-stack-v" }, field("Mensagem", msg), h("div", { class: "bx-hstack" }, send,
    h("button", { class: "bx-btn bx-btn--ghost bx-btn--plain bx-btn--sm", type: "button", onclick: () => { PG.history = []; meta.textContent = ""; draw(); } }, "Limpar conversa"), asTask, meta));
  const save = () => Object.assign(PG, { key: key.value, model: model.value, temp: temp.value, max: maxTok.value, system: system.value,
    prompt: prompt.value, vars: vars.value, kbs: checkedIn(kbBox) });
  [key, model, temp, maxTok, system, prompt, vars, kbBox].forEach((i) => i.addEventListener("change", save));
  const variables = () => Object.fromEntries(vars.value.split(";").map((s) => s.split("=")).filter((p) => p.length >= 2 && p[0].trim())
    .map(([k, ...v]) => [k.trim(), v.join("=").trim()]));
  msg.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", busy(send, async () => {
    const text = msg.value.trim();
    if (!text) return;
    save();
    PG.history.push({ role: "user", content: text });
    msg.value = "";
    draw();
    const messages = [...(system.value.trim() ? [{ role: "system", content: system.value.trim() }] : []),
      ...PG.history.filter((m) => m.role !== "note")];
    meta.textContent = "gerando… em CPU os modelos pesados levam de 30 s a 2 min";
    // Streaming (SSE): os tokens escorrem um a um e a conexão fica viva — o proxy da borda corta o
    // não-stream longo com 504 por volta de 100 s. O usuário vê a resposta surgindo e ela vem completa.
    const asst = { role: "assistant", content: "" };
    // Uma rodada de streaming: emenda os deltas em asst.content e devolve o último pedaço (usage/finish_reason/erro).
    async function streamOnce(convo) {
      const r = await fetch("/account/playground", { method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json", "x-bx-csrf": "1" },
        body: JSON.stringify({ key_id: key.value, model: model.value, messages: convo, max_tokens: +maxTok.value,
          temperature: +temp.value, prompt_id: prompt.value || null, variables: prompt.value ? variables() : null,
          collection_ids: checkedIn(kbBox).length ? checkedIn(kbBox) : null, stream: true }) });
      if (!r.ok) { // erro antes de começar: mesmo tratamento do api()
        const det = (await r.json().catch(() => ({}))).detail;
        const e = new Error((det && det.code && ERR[det.code]) || (det && det.message) || r.statusText);
        e.status = r.status; e.code = det && det.code;
        throw e;
      }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = "", fin = null;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const line = buf.slice(0, i).trim();
          buf = buf.slice(i + 2);
          if (!line.startsWith("data:")) continue; // keepalive vem como comentário ": ..."
          const raw = line.slice(5).trim();
          if (raw === "[DONE]") continue;
          let ev; try { ev = JSON.parse(raw); } catch { continue; }
          const d = ev.choices?.[0]?.delta;
          if (d?.content) { asst.content += d.content; draw(); chat.scrollTop = chat.scrollHeight; }
          if (ev.usage || ev.error) fin = ev;
        }
      }
      return fin;
    }
    try {
      const t0 = performance.now();
      PG.history.push(asst);
      draw(); chat.scrollTop = chat.scrollHeight;
      // Entregar tudo: se o modelo parar por bater no limite de tokens (finish_reason "length"),
      // continua de onde parou e emenda no mesmo balão, até concluir (teto de rodadas por segurança/custo).
      const convo = messages.slice();
      let fin = null, rounds = 0, pt = 0, ct = 0, cost = 0, sources = null;
      for (;;) {
        rounds++;
        fin = await streamOnce(convo);
        if (fin?.usage) { pt += fin.usage.prompt_tokens || 0; ct += fin.usage.completion_tokens || 0; cost += fin.usage.cost_usd || 0; }
        if (fin?.rag_sources?.length) sources = fin.rag_sources;
        const cut = fin?.choices?.[0]?.finish_reason === "length";
        const fell = !fin || fin.error?.code === "upstream_interrupted"; // caiu no meio: segue de onde parou
        if (!(cut || fell) || (fin?.error && !fell) || rounds >= 20 || !asst.content) break;
        meta.textContent = `continuando a resposta (${rounds})…`;
        convo.splice(messages.length); // o balão inteiro entra uma vez só, não a cada rodada
        convo.push({ role: "assistant", content: asst.content });
        convo.push({ role: "user", content: "Continue exatamente de onde parou, sem repetir o que já escreveu nem recomeçar." });
      }
      if (fin?.error) PG.history.push({ role: "note", content: ERR[fin.error.code] || fin.error.message || "Falha na geração." });
      if (sources?.length) PG.history.push({ role: "note", content: `Fontes: ${sources.map((s) => `[${s.n}] ${s.filename}`).join(" · ")}` });
      const cutEnd = fin?.choices?.[0]?.finish_reason === "length";
      if (pt || ct) meta.textContent = `${fmt(pt)} → ${fmt(ct)} tokens · ${usdTiny(cost)} · ${fmt((performance.now() - t0) / 1000, 1)} s${rounds > 1 ? ` · emendou ${rounds}×` : ""}${cutEnd ? " · ainda cortada: aumente max_tokens" : ""}`;
      else { meta.textContent = ""; if (!asst.content) PG.history.push({ role: "note", content: "A geração foi interrompida. Tente de novo." }); }
      S.me = null; loadMe().then(() => drawNav("console", "console/playground"));
    } catch (e) {
      if (!asst.content) { const k = PG.history.indexOf(asst); if (k >= 0) PG.history.splice(k, 1); }
      PG.history.push({ role: "note", content: e.message });
      meta.textContent = "";
      if (e.status === 401) throw e;
    }
    draw();
    chat.scrollTop = chat.scrollHeight;
  }));
  return wrap(
    pagehead("Estúdio de testes", "Playground", "Teste os modelos com uma das suas chaves. Cobra do saldo como a API. Nada da conversa é salvo."),
    h("div", { class: "st-split" },
      h("div", { class: "bx-stack-v" }, chat, form),
      h("div", { class: "st-card st-form" }, field("Chave", key), field("Modelo", model), field("Temperatura", temp), field("Máximo de tokens de saída", maxTok),
        field("Prompt salvo", prompt), field("Variáveis do prompt", vars),
        h("div", { class: "bx-field" }, h("span", { class: "bx-small" }, "Bases de conhecimento (RAG)"), kbBox),
        field("Sistema (somado ao prompt salvo)", system),
        h("a", { class: "bx-link bx-small", href: "#/console/prompts" }, "Gerenciar prompts e bases"))));
}

const INV_ST = { open: ["aguardando pagamento", "wait"], detected: ["recebido, confirmando", "wait"], paid: ["pago", "ok"],
  partial: ["pago em parte", "wait"], expired: ["vencida", "bad"] };
const METHOD_PT = { card: "Cartão", bitcoin: "Bitcoin", monero: "Monero" };

function invoiceCard(inv) {
  const copy = (label, v) => btn(label, async () => { await navigator.clipboard.writeText(v); toast("Copiado."); }, "bx-btn--plain");
  const left = Math.max(0, Math.round((inv.expires - Date.now() / 1000) / 60));
  const body = inv.method === "card"
    ? [h("p", { class: "bx-prose" }, "Pagamento pelo Stripe. O crédito entra assim que o cartão for aprovado."),
      inv.status === "open" && inv.url ? h("div", {}, h("a", { class: "bx-btn", href: inv.url }, "Pagar com cartão")) : null]
    : [h("div", { class: "bx-eyebrow" }, `Envie exatamente`),
      h("div", { class: "st-account" }, `${inv.amount} ${inv.coin}`),
      inv.qr ? h("img", { class: "st-qr", src: inv.qr, alt: `QR code: ${inv.amount} ${inv.coin} para ${inv.address}`, width: 220, height: 220 }) : null,
      h("div", { class: "bx-eyebrow bx-mt-4" }, `Para o endereço ${inv.coin}`),
      h("div", { class: "st-secret" }, inv.address),
      h("div", { class: "st-ctas" }, copy("Copiar endereço", inv.address), copy("Copiar valor", inv.amount),
        h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: inv.uri }, "Abrir na carteira")),
      h("p", { class: "bx-small bx-muted" }, inv.mode === "manual"
        ? "Envie exatamente esse valor: as últimas casas identificam o seu pagamento. Depois de enviar, o operador confere e credita, normalmente em poucas horas."
        : inv.mode === "static"
          ? `Envie exatamente esse valor, numa transação só: as últimas casas identificam o seu pagamento. Cotação travada por mais ${left} min; o crédito entra sozinho quando a rede confirmar.`
          : inv.status === "open" || inv.status === "detected"
            ? `Cotação travada por mais ${left} min. Endereço novo, só desta fatura. O crédito entra quando a rede confirmar.`
            : "Valor que chegar depois do prazo entra pela cotação do momento."),
      inv.pending ? h("p", { class: "bx-small" }, `Visto na rede, aguardando confirmação: ${inv.pending} ${inv.coin}`) : null];
  return h("div", { class: "st-card bx-stack-v", id: "invoice" },
    h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, `Fatura ${usd(inv.usd)} · ${METHOD_PT[inv.method]}`), tag(...(INV_ST[inv.status] || [inv.status]))),
    ...body,
    inv.credited_usd ? h("p", { class: "bx-small" }, `Creditado: ${usd(inv.credited_usd)}`) : null);
}

async function pageCredits() {
  const [t, pay, invs, plansR] = await Promise.all([get("/account/topups"), get("/public/payments"), get("/account/invoices"), get("/public/plans")]);
  const methods = Object.entries(pay.methods).filter(([, on]) => on).map(([m]) => m);
  const plansData = (plansR && plansR.plans) || [];
  const amount = input({ type: "number", min: 5, max: 10000, step: 1, value: 25 });
  const presets = h("div", { class: "bx-hstack" }, [10, 25, 100, 500].map((v) => h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost bx-btn--plain", type: "button", onclick: () => { amount.value = v; } }, usd(v, 0))));
  const slot = h("div");
  const seq = renderSeq;
  const show = (inv) => {
    slot.replaceChildren(invoiceCard(inv));
    if (["open", "detected"].includes(inv.status) && inv.method !== "card" && inv.mode !== "manual") {
      setTimeout(async () => {
        if (seq !== renderSeq || !document.getElementById("invoice")) return;
        try { const now = await get(`/account/invoices/${inv.id}`); show(now); if (now.status === "paid") { await loadMe(); drawNav("console", "console/creditos"); toast("Pagamento confirmado. Saldo atualizado."); } } catch (e) { /* tenta de novo */ setTimeout(() => show(inv), 15000); }
      }, 15000);
    }
  };
  let payBox;
  if (methods.length) {
    const choice = select(methods.map((m) => [m, METHOD_PT[m]]), { value: methods[0] });
    const go = h("button", { class: "bx-btn", type: "submit" }, "Gerar pagamento");
    const form = h("form", { class: "st-form" }, presets, field("Valor em dólar (mínimo 5)", amount), field("Forma de pagamento", choice), h("div", {}, go));
    form.addEventListener("submit", busy(go, async () => {
      const inv = (await api("/account/invoices", { method: "POST", body: { method: choice.value, usd: +amount.value } })).data;
      if (inv.method === "card" && inv.url) { location.href = inv.url; return; }
      await render();
      document.getElementById("invoice")?.scrollIntoView({ behavior: "smooth" });
    }));
    payBox = h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Recarregar"),
      h("p", { class: "bx-small bx-muted" }, `${methods.map((m) => METHOD_PT[m]).join(", ")}. Cripto não pede nenhum dado seu.`),
      h("div", { class: "bx-mt-4" }, form));
  } else {
    const go = h("button", { class: "bx-btn", type: "submit" }, "Pedir recarga");
    const form = h("form", { class: "st-form" }, presets, field("Valor em dólar (mínimo 5)", amount), h("div", {}, go));
    form.addEventListener("submit", busy(go, async () => {
      await api("/account/topups", { method: "POST", body: { usd: +amount.value } });
      toast("Pedido enviado. O operador confirma o pagamento e credita.");
      render();
    }));
    payBox = h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Recarregar"),
      h("div", { class: "st-banner" }, "Pagamento online ainda não está ligado. O pedido vai para o operador, que combina o pagamento com você e credita."),
      h("div", { class: "bx-mt-4" }, form));
  }
  const openInv = invs.find((i) => ["open", "detected"].includes(i.status));
  if (openInv) show(await get(`/account/invoices/${openInv.id}`));
  // Planos: pacotes de crédito com bônus (recarga recorrente em cripto não é viável)
  const buyPlan = async (pid, price) => {
    if (!methods.length) { toast("Pagamento online ainda não está ligado. Use Recarregar para pedir ao operador.", true); return; }
    const inv = (await api("/account/invoices", { method: "POST", body: { method: methods[0], usd: price, plan: pid } })).data;
    if (inv.method === "card" && inv.url) { location.href = inv.url; return; }
    await render();
    document.getElementById("invoice")?.scrollIntoView({ behavior: "smooth" });
  };
  const planCard = (p) => {
    const go = h("button", { class: "bx-btn bx-btn--sm", type: "button" }, "Comprar");
    go.addEventListener("click", busy(go, () => buyPlan(p.id, p.price_usd)));
    return h("div", { class: "st-card bx-stack-v" },
      h("div", { class: "bx-hstack" }, tag(p.tag, "deep"), h("h3", { class: "bx-h3" }, p.label)),
      h("div", { class: "bx-metric__value" }, usd(p.price_usd, 0)),
      h("div", { class: "bx-small bx-muted" }, `vira ${usd(p.credit_usd, 0)} em crédito — ${usd(p.bonus_usd, 0)} de bônus`),
      h("div", {}, go));
  };
  const plansBox = plansData.length ? h("div", { class: "bx-mt-6" },
    h("h2", { class: "bx-h3" }, "Planos"),
    h("p", { class: "bx-prose" }, "Pague por token (o preço mais barato do mercado: a partir de US$ 0,30 por milhão) ou leve um pacote com bônus — paga menos do que usa. Sem fidelidade, sem renovação automática."),
    h("div", { class: "st-split bx-mt-4" }, plansData.map(planCard))) : null;
  const ST = { pending: ["aguardando", "wait"], credited: ["creditado", "ok"], rejected: ["recusado", "bad"] };
  return wrap(
    pagehead("Saldo e pagamentos", "Créditos", "Pré-pago. Cada pedido desconta do saldo da conta, que é compartilhado por todas as suas chaves."),
    plansBox,
    h("div", { class: "st-split" },
      h("div", { class: "st-card" }, h("div", { class: "bx-eyebrow" }, "Saldo"), h("div", { class: "bx-metric__value" }, usd(S.me.balance_usd)),
        h("div", { class: "bx-metric__caption" }, "Antes de cada pedido conferimos se o saldo cobre o pior caso (entrada + max_tokens).")),
      payBox),
    h("div", { class: "bx-mt-5" }, slot),
    h("h2", { class: "bx-h3 bx-mt-6" }, "Faturas"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Fatura", get: (r) => h("a", { class: "bx-link bx-hash", href: "#/console/creditos", onclick: async (e) => { e.preventDefault(); show(await get(`/account/invoices/${r.id}`)); slot.scrollIntoView({ behavior: "smooth" }); } }, r.id) },
      { label: "Forma", get: (r) => METHOD_PT[r.method] }, { label: "Valor", num: true, get: (r) => usd(r.usd) },
      { label: "Em cripto", get: (r) => (r.coin ? `${r.amount} ${r.coin}` : "—") },
      { label: "Status", get: (r) => tag(...(INV_ST[r.status] || [r.status])) }, { label: "Criada", get: (r) => when(r.created) },
      { label: "Creditado", num: true, get: (r) => usd(r.credited_usd) },
    ], invs, "Nenhuma fatura.")),
    t.requests.length ? [h("h2", { class: "bx-h3 bx-mt-6" }, "Pedidos ao operador"),
      h("div", { class: "bx-mt-4" }, table([
        { label: "Pedido", get: (r) => h("span", { class: "bx-hash" }, r.id) }, { label: "Valor", num: true, get: (r) => usd(r.usd) },
        { label: "Status", get: (r) => tag(...(ST[r.status] || [r.status])) }, { label: "Criado", get: (r) => when(r.created) },
      ], t.requests))] : null,
    h("h2", { class: "bx-h3 bx-mt-6" }, "Extrato"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Quando", get: (r) => when(r.ts) }, { label: "Tipo", get: (r) => (r.kind === "topup" ? "crédito" : "uso") },
      { label: "Referência", get: (r) => r.ref }, { label: "Valor", num: true, get: (r) => usdTiny(r.usd) },
    ], t.ledger, "Sem movimentos.")));
}

async function pageMcp() {
  const keys = (await get("/account/keys")).filter((k) => k.active);
  const remote = `${BASE}/mcp`;
  const cfg = `{
  "mcpServers": {
    "binary-abliterated": {
      "command": "python3",
      "args": ["bx_mcp.py"],
      "env": { "BINARY_API_KEY": "bx_suachave", "BINARY_API_BASE": "${BASE}" }
    }
  }
}`;
  const copyBtn = (text) => btn("Copiar", async () => { await navigator.clipboard.writeText(text); toast("Copiado."); }, "bx-btn--plain");
  const tools = [
    ["conversar", "fala com um modelo obliterado e desconta do saldo; se passar de 45 s, vira tarefa"],
    ["criar_tarefa", "cria uma tarefa longa, de até 72 horas, que segue no servidor com a conversa fechada"],
    ["ver_tarefa", "mostra o andamento e o texto já pronto de uma tarefa"],
    ["cancelar_tarefa", "para uma tarefa e guarda o que já saiu"],
    ["listar_modelos", "lista os modelos disponíveis agora e os preços"],
    ["saldo", "mostra o saldo da conta ligada à chave"],
  ];
  // o Claude pede uma chave de API no conector: gera aqui mesmo (aparece uma única vez)
  const keySlot = h("div", { id: "mcp-key-secret" });
  const genKey = h("button", { class: "bx-btn bx-btn--sm", type: "button" },
    keys.length ? "Gerar outra chave para o Claude" : "Gerar chave para o Claude");
  genKey.addEventListener("click", busy(genKey, async () => {
    const r = await get("/account/keys", { method: "POST", body: { name: "Claude (MCP)", project: "mcp", rpm: 60, models: null } });
    keySlot.replaceChildren(secretCard("Sua chave para o Claude", r.key));
    toast("Chave criada. Copie agora: ela aparece uma única vez.");
  }));
  return wrap(
    pagehead("Conector", "Conectar no Claude", "Use os modelos obliterados da Binary dentro do Claude, por MCP: conversar, listar modelos e ver saldo — com a sua chave. Desconta do saldo como a API, sem logs.",
      [h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: "#/console/chaves" }, "Minhas chaves")]),
    keySlot,
    h("div", { class: "st-split bx-mt-5" },
      h("div", { class: "st-card bx-stack-v" }, h("h3", { class: "bx-h3" }, "Conector remoto (claude.ai)"),
        h("p", { class: "bx-prose" }, "No Claude, adicione um conector personalizado apontando para o endereço abaixo e use a sua chave bx_ como token (Authorization: Bearer). Não tem chave? Gere uma aqui:"),
        h("div", {}, genKey),
        code(remote), h("div", {}, copyBtn(remote)),
        h("p", { class: "bx-small bx-muted" }, "O Claude fala MCP direto com o nosso servidor; cada ferramenta usa a sua chave e o seu saldo.")),
      h("div", { class: "st-card bx-stack-v" }, h("h3", { class: "bx-h3" }, "Claude Desktop / Claude Code (stdio)"),
        h("p", { class: "bx-prose" }, "Baixe o conector, salve junto da config e troque bx_suachave pela sua chave. Precisa de Python 3."),
        h("div", { class: "bx-hstack" }, h("a", { class: "bx-btn bx-btn--sm", href: "/mcp/client.py", download: "bx_mcp.py" }, "Baixar bx_mcp.py")),
        code(cfg), h("div", {}, copyBtn(cfg)))),
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Ferramentas"),
      h("div", { class: "bx-stack-v bx-mt-4" }, tools.map(([n, d]) =>
        h("div", { class: "bx-hstack" }, tag(n, "deep"), h("span", { class: "bx-small bx-muted" }, d))))));
}

// ------------------------------------------------------------------ tarefas longas
const TASK_ST = { fila: ["na fila", "wait"], rodando: ["rodando", "deep"], pausada: ["pausada", "wait"], concluida: ["concluída", "ok"],
  falhou: ["falhou", "bad"], cancelada: ["cancelada", ""], prazo_esgotado: ["prazo esgotado", "wait"] };
const taskTag = (t) => tag(...(TASK_ST[t.status] || [t.status]));
const taskLive = (t) => t.status === "fila" || t.status === "rodando";
async function startTask(body) {
  const { data } = await api("/account/tarefas", { method: "POST", body: Object.fromEntries(Object.entries(body).filter(([, v]) => v !== null && v !== undefined && v !== "")) });
  toast("Tarefa criada. Pode fechar a aba: ela segue no servidor.");
  location.hash = `#/console/tarefas/${data.id}`;
}
const taskProgress = (t) => {
  const p = t.progresso || {};
  if (p.fase === "lendo") return `lendo o material: ${fmt(p.partes_lidas)} de ${fmt(p.partes)} partes`;
  if (t.tipo === "agente") return `${fmt(p.passos)} passo(s)`;
  return `${fmt(t.caracteres)} caracteres`;
};

async function pageTasks(id) {
  if (id) return pageTask(id);
  const keys = (await get("/account/keys")).filter((k) => k.active);
  if (!keys.length) {
    return wrap(pagehead("Trabalho em segundo plano", "Tarefas longas", "Uma tarefa usa uma das suas chaves e o saldo da conta. Crie uma chave primeiro."),
      h("div", { class: "st-card" }, h("a", { class: "bx-btn", href: "#/console/chaves" }, "Criar chave")));
  }
  let tipo = "resposta";
  const key = select(keys.map((k) => [k.id, `${k.name} · ${k.project}`]));
  const model = select([["", "Automático"], ...S.models.filter((m) => m.status === "available").map((m) => [m.id, m.id])]);
  const text = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 9 });
  const horas = select([["1", "1 hora"], ["6", "6 horas"], ["24", "24 horas"], ["48", "48 horas"], ["72", "72 horas"]], { value: "24" });
  const teto = input({ type: "number", min: 0.01, step: 0.01, value: 5 });
  const tam = input({ type: "number", min: 1, max: 1000000, value: 32000 });
  const passos = input({ type: "number", min: 1, max: 5000, value: 200 });
  const guarda = select([["1", "1 hora"], ["24", "24 horas"], ["72", "3 dias"], ["168", "7 dias"]], { value: "24" });
  const aviso = h("input", { type: "checkbox", id: `f${++uid}` });
  const tamF = field("Tamanho máximo da resposta (tokens)", tam), pasF = field("Máximo de passos", passos);
  const hint = () => {
    tamF.hidden = tipo !== "resposta"; pasF.hidden = tipo !== "agente";
    text.placeholder = tipo === "agente" ? "O objetivo do agente. Ex.: pesquise dez fornecedores, compare preços e escreva um relatório."
      : "O pedido completo. Pode colar um documento inteiro: texto maior que a memória do modelo é lido em partes.";
  };
  hint();
  const file = h("input", { type: "file", id: `f${++uid}`, accept: ".txt,.md,.csv,.json,.log,.html,.xml", hidden: true });
  file.addEventListener("change", async () => {
    const f = file.files[0];
    if (!f) return;
    if (f.size > 8 * 1048576) { toast("Arquivo maior que 8 MB.", true); return; }
    text.value = `${text.value.trim()}\n\n${await f.text()}`.trim();
    file.value = "";
    toast(`${f.name} entrou no pedido.`);
  });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Criar tarefa");
  const form = h("form", { class: "st-card st-form" },
    segmented([["resposta", "Resposta longa"], ["agente", "Agente com ferramentas"]], tipo, (v) => { tipo = v; hint(); }),
    field("Pedido", text), h("div", { class: "bx-hstack" }, go, btn("Anexar texto", () => file.click(), "bx-btn--ghost", { type: "button" }), file));
  form.addEventListener("submit", busy(go, async () => {
    if (!text.value.trim()) { toast("Escreva o pedido.", true); return; }
    await startTask({ tipo, mensagem: text.value.trim(), key_id: key.value, model: model.value, max_horas: +horas.value, max_usd: +teto.value,
      max_tokens: +tam.value, max_passos: +passos.value, guardar_horas: +guarda.value, avisar: aviso.checked });
  }));
  const list = h("div", { class: "tk-list" });
  const draw = async () => {
    const ts = (await get("/account/tarefas")).data;
    list.replaceChildren(...(ts.length ? ts.map((t) => h("a", { class: "tk-row", href: `#/console/tarefas/${t.id}` },
      taskTag(t), h("span", { class: "tk-row__what" }, t.tipo === "agente" ? "Agente" : "Resposta", h("small", {}, `${when(t.criada)} · ${t.model}`)),
      h("span", { class: "bx-small bx-muted" }, taskProgress(t)), h("span", { class: "tk-row__usd" }, usdTiny(t.custo_usd))))
      : [h("p", { class: "bx-small bx-muted" }, "Nenhuma tarefa ainda.")]));
  };
  await draw();
  const tick = setInterval(() => { // para sozinho ao sair da página
    if (!list.isConnected) { clearInterval(tick); return; }
    if (!document.hidden) draw().catch(() => {});
  }, 5000);
  return wrap(
    pagehead("Trabalho em segundo plano", "Tarefas longas",
      "Para respostas enormes, documentos grandes e agentes que trabalham por horas. A tarefa roda no servidor por até 72 horas, mesmo com a aba fechada, e volta de onde parou se algo cair.",
      [h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: "#/docs/tarefas" }, "Usar pela API")]),
    h("div", { class: "st-split" },
      h("div", { class: "bx-stack-v" }, form, h("h2", { class: "bx-h3" }, "Suas tarefas"), list),
      h("div", { class: "st-card st-form" }, field("Chave", key), field("Modelo", model), field("Prazo", horas), field("Limite de gasto (US$)", teto), tamF, pasF,
        field("Guardar o resultado por", guarda),
        h("label", { class: "bx-check", for: aviso.id }, aviso, h("span", {}, "Avisar no WhatsApp ou e-mail quando terminar")),
        h("p", { class: "bx-small bx-muted" }, "O aviso usa o canal configurado em ", h("a", { class: "bx-link", href: "#/console/carteira" }, "Carteira"), "."),
        h("p", { class: "bx-small bx-muted" }, "Para poder continuar, o texto fica no servidor enquanto a tarefa roda. O pedido é apagado quando ela conclui, e o resultado no prazo acima ou quando você apagar."))));
}

async function pageTask(id) {
  const url = `/account/tarefas/${id}`;
  let t = await get(url), body = "", seen = false;
  const out = h("div", { class: "tk-out", "aria-live": "off" });
  const steps = h("div", { class: "bx-stack-v" });
  const head = h("div", { class: "st-card tk-head" });
  const note = h("p", { class: "bx-prose", role: "status" });
  const acts = h("div", { class: "bx-hstack" });
  const kv = (k, v) => h("div", {}, h("span", { class: "bx-small bx-muted" }, k), h("b", {}, v));
  const act = (path, b) => async () => { t = { ...t, ...(await api(url + path, { method: "POST", body: b || {} })).data }; draw(); if (taskLive(t)) listen(); };
  const draw = () => {
    head.replaceChildren(kv("Situação", taskTag(t)), kv("Andamento", taskProgress({ ...t, caracteres: body.length })), kv("Gasto", `${usdTiny(t.custo_usd)} de ${usd(t.max_usd)}`),
      kv(taskLive(t) ? "Prazo" : "Apaga sozinha", when(taskLive(t) ? t.prazo : t.apaga_em)));
    note.textContent = t.mensagem || (t.status === "fila" ? "Esperando a vez. Os modelos atendem um pedido por vez." : t.status === "rodando" ? "Trabalhando. Pode fechar esta página." : "");
    note.hidden = !note.textContent;
    acts.replaceChildren(...[
      body ? btn("Copiar", async () => { await navigator.clipboard.writeText(body); toast("Copiado."); }, "bx-btn--sm") : null,
      body ? btn("Baixar .md", () => {
        const a = h("a", { href: URL.createObjectURL(new Blob([body], { type: "text/markdown" })), download: `${id}.md` });
        a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      }, "bx-btn--ghost bx-btn--sm") : null,
      t.status === "pausada" || (t.status === "falhou" && t.motivo !== "policy_blocked")
        ? btn("Retomar", t.motivo === "limite_de_gasto" ? act("/retomar", { max_usd: t.max_usd * 2 }) : act("/retomar"), "bx-btn--sm") : null,
      taskLive(t) || t.status === "pausada" ? btn("Cancelar", act("/cancelar"), "bx-btn--ghost bx-btn--sm") : null,
      btn("Apagar", async () => {
        if (!confirm("Apagar a tarefa e o resultado do servidor?")) return;
        await api(url, { method: "DELETE" }); location.hash = "#/console/tarefas";
      }, "bx-btn--ghost bx-btn--sm"),
    ].filter(Boolean));
    out.hidden = !body && t.tipo === "agente";
    if (!body) out.textContent = taskLive(t) ? "O texto aparece aqui conforme é escrito." : "Sem texto.";
    if (t.motivo === "limite_de_gasto") note.textContent = `A tarefa chegou ao limite de ${usd(t.max_usd)}. Retomar dobra o limite para ${usd(t.max_usd * 2)}.`;
  };
  let es = null;
  const listen = () => { // o navegador reconecta sozinho e diz de onde parou (Last-Event-ID)
    es?.close();
    es = new EventSource(`${url}/eventos?desde=${body.length}-${steps.children.length}`);
    es.onmessage = (m) => {
      if (seen && !out.isConnected) { es.close(); return; }
      seen = seen || out.isConnected;
      if (m.data === "[DONE]") { es.close(); return; }
      const ev = JSON.parse(m.data);
      if (ev.texto !== undefined && ev.ate !== undefined) {
        const end = out.scrollHeight - out.scrollTop - out.clientHeight < 60;
        if (!body) out.textContent = "";
        body += ev.texto; out.append(ev.texto);
        if (end) out.scrollTop = out.scrollHeight;
      } else if (ev.object === "tarefa") { t = { ...t, ...ev }; } else if (ev.passo) { steps.append(taskStep(ev)); }
      draw();
    };
  };
  draw(); listen();
  return wrap(
    pagehead(t.tipo === "agente" ? "Agente em segundo plano" : "Resposta longa", "Tarefa", `Criada em ${when(t.criada)} · ${t.model}`,
      [h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: "#/console/tarefas" }, "Todas as tarefas")]),
    h("div", { class: "bx-stack-v" }, head, note, acts, out, steps));
}
const taskStep = (ev) => h("details", { class: "st-card tk-step" },
  h("summary", {}, ev.ferramenta ? tag("Ferramenta", "wait") : tag(`Passo ${ev.passo}`, ev.concluido ? "ok" : "deep"),
    h("span", { class: "bx-small" }, ev.ferramenta || (ev.chamada ? `chamou ${ev.chamada.ferramenta}` : (ev.texto || "").replace(/\s+/g, " ").slice(0, 110)))),
  h("div", { class: "tk-step__txt" }, ev.ferramenta ? ev.resultado : ev.texto));

async function pageAgent() {
  const keys = (await get("/account/keys")).filter((k) => k.active);
  if (!keys.length) {
    return wrap(pagehead("Trabalho autônomo", "Agente contínuo",
      "O agente trabalha sozinho, passo a passo, até concluir a tarefa — usando uma das suas chaves e o saldo da conta. Crie uma chave primeiro."),
      h("div", { class: "st-card" }, h("a", { class: "bx-btn", href: "#/console/chaves" }, "Criar chave")));
  }
  const avail = S.models.filter((m) => m.status === "available");
  const key = select(keys.map((k) => [k.id, `${k.name} · ${k.project}`]));
  const model = select([["", "Automático"], ...avail.map((m) => [m.id, m.id])]);
  const steps = input({ type: "number", min: 1, max: 20, value: 6 });
  const maxTok = input({ type: "number", min: 1, max: 8192, value: 2048 });
  const fd = await get("/account/features").catch(() => ({ features: {} }));
  const feats = fd.features || {};
  const on = (k) => feats[k] !== false;
  const navToggle = h("input", { type: "checkbox", id: `f${++uid}`, checked: true });
  const walToggle = h("input", { type: "checkbox", id: `f${++uid}`, checked: true });
  const connToggle = h("input", { type: "checkbox", id: `f${++uid}`, checked: true });
  const toggleRow = (box, label) => h("label", { class: "bx-check", for: box.id }, box, h("span", {}, label));
  // Liga/desliga PERSISTENTE da conta (vale pro console e pra API /v1/features). Salva na hora.
  const featToggle = (fkey, label) => {
    const cb = h("input", { type: "checkbox", id: `f${++uid}` }); cb.checked = on(fkey);
    cb.addEventListener("change", async () => {
      try { await api("/account/features", { method: "PUT", body: { [fkey]: cb.checked } });
        toast(`${label}: ${cb.checked ? "ligado" : "desligado"}`); }
      catch (e) { cb.checked = !cb.checked; toast(e.message, true); }
    });
    return h("label", { class: "bx-check", for: cb.id }, cb, h("span", {}, label));
  };
  const accCard = h("div", { class: "st-card st-form" },
    h("div", { class: "bx-field" }, h("label", {}, "Recursos da conta — liga/desliga (vale pra API também)"),
      h("div", { class: "bx-stack-v" },
        featToggle("carteira", "Carteira"),
        featToggle("documentos", "Documentos (RAG)"),
        featToggle("conectores", "Conectores (MCP)"),
        featToggle("navegador", "Navegador de leitura"))),
    h("p", { class: "bx-small bx-muted" }, "Desligar aqui vale pra todo o agente (console e API, GET/PUT /v1/features). Os controles de capacidade acima valem só pra esta execução."));
  const objetivo = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 5,
    placeholder: "Descreva a tarefa. Ex.: pesquise o tema, organize em tópicos e escreva um resumo final." });
  const log = h("div", { class: "st-chat bx-stack-v", "aria-live": "polite" });
  const meta = h("div", { class: "bx-small bx-muted" });
  const emptyNote = () => h("div", { class: "st-msg st-msg--note" }, "Os passos do agente aparecem aqui conforme ele trabalha. Nada é salvo no servidor.");
  log.append(emptyNote());
  const stepCard = (ev) => h("div", { class: "st-card bx-stack-v" },
    h("div", { class: "bx-hstack" }, tag(`Passo ${ev.passo}`, ev.concluido ? "ok" : "deep"),
      ev.custo_usd ? h("span", { class: "bx-small bx-muted" }, usdTiny(ev.custo_usd)) : null,
      ev.chamada ? h("span", { class: "bx-small bx-muted" }, `chamou ${ev.chamada.ferramenta}`) : null,
      ev.concluido ? h("span", { class: "bx-small" }, "concluído") : null),
    h("div", { class: "st-msg st-msg--assistant" }, ev.texto || ""));
  const toolCard = (ev) => h("div", { class: "st-card bx-stack-v" },
    h("div", { class: "bx-hstack" }, tag("Ferramenta", "wait"), h("span", { class: "bx-small" }, ev.ferramenta)),
    h("div", { class: "st-msg st-msg--note" }, ev.resultado || ""));
  const run = h("button", { class: "bx-btn", type: "submit" }, "Rodar agente");
  const form = h("form", { class: "st-form" }, field("Objetivo", objetivo), h("div", { class: "bx-hstack" }, run,
    btn("Rodar em segundo plano", async () => {
      const obj = objetivo.value.trim();
      if (!obj) { toast("Descreva a tarefa.", true); return; }
      await startTask({ tipo: "agente", mensagem: obj, key_id: key.value, model: model.value || null,
        usar_navegador: navToggle.checked, usar_carteira: walToggle.checked, usar_conectores: connToggle.checked });
    }, "bx-btn--ghost", { type: "button" }), meta),
    h("p", { class: "bx-small bx-muted" }, "Rodar agente mostra os passos aqui e para se você fechar a aba (até 20 passos). Em segundo plano ele segue no servidor por horas; acompanhe em Tarefas longas."));
  form.addEventListener("submit", busy(run, async () => {
    const obj = objetivo.value.trim();
    if (!obj) { toast("Descreva a tarefa.", true); return; }
    log.replaceChildren();
    meta.textContent = "o agente está trabalhando… cada passo pode levar de alguns segundos a minutos";
    const r = await fetch("/account/agente", { method: "POST", credentials: "same-origin",
      headers: { "content-type": "application/json", "x-bx-csrf": "1" },
      body: JSON.stringify({ objetivo: obj, key_id: key.value, model: model.value || null,
        max_passos: +steps.value, max_tokens: +maxTok.value,
        usar_navegador: navToggle.checked, usar_carteira: walToggle.checked, usar_conectores: connToggle.checked }) });
    if (!r.ok) {
      const det = (await r.json().catch(() => ({}))).detail;
      const e = new Error((det && det.code && ERR[det.code]) || (det && det.message) || r.statusText);
      e.status = r.status; e.code = det && det.code; throw e;
    }
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "", passos = 0, concluido = false, fim = null, erro = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 2);
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (payload === "[DONE]") continue;
        const ev = JSON.parse(payload);
        if (ev.erro) { erro = true; log.append(h("div", { class: "st-msg st-msg--note" }, ERR[ev.erro.code] || ev.erro.message || "Falha no agente.")); continue; }
        if (ev.fim) { fim = ev; continue; }
        if (ev.ferramenta) { log.append(toolCard(ev)); log.scrollTop = log.scrollHeight; continue; }
        if (ev.passo) { passos = ev.passo; concluido = !!ev.concluido; log.append(stepCard(ev)); log.scrollTop = log.scrollHeight; }
      }
    }
    if (!log.children.length) log.append(emptyNote());
    meta.textContent = erro ? "" : fim
      ? `${passos} passo(s) · ${usdTiny(fim.custo_total_usd)} · ${concluido ? "tarefa concluída" : "parou no limite de passos"}`
      : "O agente foi interrompido antes de terminar.";
    S.me = null; loadMe().then(() => drawNav("console", "console/agente"));
  }));
  return wrap(
    pagehead("Trabalho autônomo", "Agente contínuo",
      "Dê um objetivo e o agente trabalha sozinho, passo a passo, lendo o que já fez, até concluir — ou até o limite de passos. Usa uma das suas chaves e o saldo da conta.",
      [h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: "#/console/mcp" }, "Usar pelo Claude")]),
    h("div", { class: "st-split" },
      h("div", { class: "bx-stack-v" }, log, form),
      h("div", { class: "bx-stack-v" },
      h("div", { class: "st-card st-form" }, field("Chave", key), field("Modelo", model),
        field("Máximo de passos", steps), field("Máximo de tokens por passo", maxTok),
        h("div", { class: "bx-field" }, h("label", {}, "Capacidades"),
          h("div", { class: "bx-stack-v" },
            toggleRow(navToggle, "Navegador — abrir e ler páginas da web"),
            toggleRow(connToggle, "Conectores (MCP) ligados"),
            toggleRow(walToggle, "Carteira — listar e propor gastos (você aprova)"))),
        h("p", { class: "bx-small bx-muted" }, "Cada passo é uma chamada ao modelo e desconta do saldo, como a API. O agente para sozinho ao concluir ou ao atingir o limite."),
        h("p", { class: "bx-small bx-muted" }, "O agente navega na web, usa as ferramentas dos seus ", h("a", { class: "bx-link", href: "#/console/conectores" }, "conectores"), " e pode propor gastos da ", h("a", { class: "bx-link", href: "#/console/carteira" }, "carteira"), " (nada é gasto sem a sua aprovação).")),
      accCard)));
}

// ================================================================== painel do operador
function adminLogin() {
  const key = input({ type: "password", autocomplete: "off", required: true });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Abrir painel");
  const form = h("form", { class: "st-form" }, field("Chave de operador", key), h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    ADMIN = key.value;
    try { await get("/admin/accounts", { admin: true }); } catch (e) { ADMIN = ""; throw e; }
    sessionStorage.setItem("ablit_admin", ADMIN);
    render();
  }));
  return h("div", { class: "bx-wrap" }, h("div", { class: "st-auth st-card" },
    h("div", { class: "bx-eyebrow" }, "Operador"), h("h1", { class: "bx-h2 bx-mt-4" }, "Painel do operador"),
    h("p", { class: "bx-prose bx-mt-4" }, "A chave fica só nesta aba (sessionStorage) e vai no header x-admin-key. O servidor guarda apenas o SHA-256 dela."),
    h("div", { class: "bx-mt-5" }, form)));
}
const A = (p, o = {}) => get(p, { ...o, admin: true });
const awrap = (title, prose, ...kids) => wrap(pagehead("Operador", title, prose), ...kids);

async function adminHome() {
  const [accounts, pending, usage] = await Promise.all([A("/admin/accounts"), A("/admin/topups?status=pending"), A("/admin/usage")]);
  const spent = usage.by_model.reduce((a, r) => a + r.cost_usd, 0);
  const reqs = usage.by_model.reduce((a, r) => a + r.requests, 0);
  const health = await get("/health");
  return awrap("Visão geral", "Contas, saldo em circulação, recargas a decidir e estado do servidor de inferência.",
    h("div", { class: "st-kpis" },
      kpi("Contas", fmt(accounts.length), `${fmt(accounts.filter((a) => a.active).length)} ativas`),
      kpi("Saldo em contas", usd(accounts.reduce((a, x) => a + x.balance_usd, 0))),
      kpi("Recargas pendentes", fmt(pending.length)),
      kpi("Receita de uso", usdTiny(spent), `${fmt(reqs)} pedidos`)),
    h("div", { class: "st-split bx-mt-5" },
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Recargas a decidir"), topupTable(pending.slice(0, 5)),
        h("a", { class: "bx-link bx-small", href: "#/admin/creditos" }, "Todas as recargas")),
      h("div", { class: "st-card bx-stack-v" }, h("h3", { class: "bx-h3" }, "Servidor"),
        h("div", { class: "bx-hstack" }, tag(health.upstream ? "inferência configurada" : "sem inferência", health.upstream ? "ok" : "bad"),
          tag(health.judge ? "juiz ligado" : "juiz desligado (piso por regex)", health.judge ? "ok" : "wait"),
          tag(canSignup() ? "cadastro aberto" : "cadastro fechado", "deep")),
        h("p", { class: "bx-small bx-muted" }, `Modelos disponíveis: ${health.models.join(", ") || "nenhum"}`),
        h("a", { class: "bx-link bx-small", href: "#/admin/modelos" }, "Ver modelos no servidor"))));
}

async function adminAccounts() {
  const rows = await A("/admin/accounts");
  const email = input({ type: "email", required: true });
  const pw = input({ type: "password", minlength: 12, required: true, autocomplete: "new-password" });
  const credits = input({ type: "number", min: 0, step: 1, value: 0 });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Criar conta");
  const form = h("form", { class: "st-form" }, h("div", { class: "st-form st-form--row" },
    field("Email", email), field("Senha inicial (12+)", pw), field("Crédito inicial (US$)", credits)), h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    await A("/admin/accounts", { method: "POST", body: { email: email.value, password: pw.value, credits_usd: +credits.value } });
    toast("Conta criada. Envie o acesso ao cliente por um canal seguro.");
    render();
  }));
  return awrap("Contas", "Com o cadastro fechado, só o operador cria contas. Desativar derruba as sessões e as chaves da conta param na hora.",
    h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Nova conta"), form),
    h("div", { class: "bx-mt-6" }, table([
      { label: "Conta", get: (a) => h("div", {}, h("div", {}, a.email), h("div", { class: "bx-hash" }, a.id)) },
      { label: "Criada", get: (a) => when(a.created) },
      { label: "Chaves", num: true, get: (a) => fmt(a.active_keys) },
      { label: "Gasto", num: true, get: (a) => usdTiny(a.spent_usd) },
      { label: "Saldo", num: true, get: (a) => usd(a.balance_usd) },
      { label: "Status", get: (a) => tag(a.active ? "ativa" : "desativada", a.active ? "ok" : "bad") },
      { label: "", get: (a) => {
        const amt = input({ type: "number", min: 1, step: 1, placeholder: "US$", "aria-label": `crédito para ${a.email}` });
        amt.classList.add("st-amt");
        return h("div", { class: "bx-hstack" }, amt,
          btn("Creditar", async () => {
            if (!(+amt.value > 0)) throw new Error("Informe um valor.");
            await A(`/admin/accounts/${a.id}/credits`, { method: "POST", body: { usd: +amt.value } });
            toast(`${usd(+amt.value)} creditados.`);
            render();
          }),
          btn(a.active ? "Desativar" : "Reativar", async () => {
            if (a.active && !confirm(`Desativar ${a.email}?`)) return;
            await A(`/admin/accounts/${a.id}/active?active=${!a.active}`, { method: "POST" });
            render();
          }, a.active ? "bx-btn--danger" : "bx-btn--ghost"));
      } },
    ], rows, "Nenhuma conta ainda.")));
}

function topupTable(rows) {
  const ST = { pending: ["aguardando", "wait"], credited: ["creditado", "ok"], rejected: ["recusado", "bad"] };
  return table([
    { label: "Conta", get: (r) => h("div", {}, h("div", {}, r.email), h("div", { class: "bx-hash" }, r.id)) },
    { label: "Valor", num: true, get: (r) => usd(r.usd) },
    { label: "Pedido", get: (r) => when(r.created) },
    { label: "Status", get: (r) => tag(...(ST[r.status] || [r.status])) },
    { label: "", get: (r) => (r.status === "pending" ? h("div", { class: "bx-hstack" },
      btn("Creditar", async () => {
        if (!confirm(`Confirmar o pagamento de ${usd(r.usd)} de ${r.email} e creditar?`)) return;
        await A(`/admin/topups/${r.id}/credit`, { method: "POST" }); toast("Creditado."); render();
      }),
      btn("Recusar", async () => { await A(`/admin/topups/${r.id}/reject`, { method: "POST" }); toast("Recusado."); render(); }, "bx-btn--danger"))
      : h("span", { class: "bx-small bx-muted" }, when(r.decided))) },
  ], rows, "Nenhuma recarga pendente.");
}

async function adminTopups() {
  const status = sessionStorage.getItem("ablit_topst") || "pending";
  const rows = await A(`/admin/topups?status=${status}`);
  const pills = h("div", { class: "st-pill-nav" }, [["pending", "Pendentes"], ["credited", "Creditadas"], ["rejected", "Recusadas"], ["all", "Todas"]].map(([v, l]) =>
    h("a", { href: "#/admin/creditos", "aria-current": v === status ? "page" : null, onclick: (e) => { e.preventDefault(); sessionStorage.setItem("ablit_topst", v); render(); } }, l)));
  return awrap("Recargas", "Pedidos manuais (quando nenhuma forma de pagamento está ligada): o cliente pede, você confirma o pagamento por fora e credita aqui. Tudo entra no extrato.", pills, topupTable(rows));
}

async function adminHosting() {
  const rows = await A("/admin/hosting/requests");
  const setStatus = async (id, status) => { await A(`/admin/hosting/requests/${id}/decide`, { method: "POST", body: { status } }); toast("Atualizado."); render(); };
  const acts = (r) => h("div", { class: "bx-hstack" },
    r.status !== "provisioning" && r.status !== "live" ? btn("Subindo", () => setStatus(r.id, "provisioning"), "bx-btn--sm") : null,
    r.status !== "live" ? btn("No ar", () => setStatus(r.id, "live"), "bx-btn--sm") : null,
    r.status !== "declined" ? btn("Recusar", () => setStatus(r.id, "declined"), "bx-btn--sm bx-btn--danger") : null);
  const tbl = table([
    { label: "Conta", get: (r) => h("div", { class: "bx-hash" }, r.user_id) },
    { label: "Jurisdição", get: (r) => r.jurisdiction },
    { label: "Plano", get: (r) => r.plan_id },
    { label: "Modelo", get: (r) => r.model_name || "—" },
    { label: "Estimativa", num: true, get: (r) => usd(r.quote_usd) },
    { label: "Estado", get: (r) => tag(...(HOST_ST[r.status] || [r.status])) },
    { label: "", get: acts },
  ], rows, "Nenhum pedido de hospedagem.");
  return awrap("Hospedagem", "Pedidos de instância dedicada do modelo do cliente. Você cota e sobe a instância no Run-on-Flux (margem de 50% já na estimativa) e marca o estado aqui. Provisionar e gastar é decisão sua: nada sobe sozinho.",
    rows.some((r) => r.notes) ? h("div", { class: "st-card bx-mt-4" }, h("h3", { class: "bx-h3" }, "Observações dos clientes"),
      rows.filter((r) => r.notes).map((r) => h("p", { class: "bx-small" }, h("span", { class: "bx-hash" }, r.id), ` · ${r.notes}`))) : null,
    tbl);
}

async function adminIntegrations() {
  const cfg = await A("/admin/composio");
  const key = input({ type: "password", autocomplete: "off", placeholder: cfg.configured ? "configurada: cole outra para trocar" : "ak_…" });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Salvar e testar");
  const form = h("form", { class: "st-form" }, field("Chave de API do projeto", key), h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    if (!key.value.trim()) throw new Error("Cole a chave do projeto.");
    await A("/admin/composio", { method: "POST", body: { api_key: key.value.trim() } });
    toast("Composio ativado."); render();
  }));
  return awrap("Integrações", "Chaves que valem para o site inteiro. Ficam só no banco do servidor e não voltam para a tela.",
    h("div", { class: "st-card bx-stack-v" }, h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, "Composio"), tag(cfg.configured ? "ligado" : "desligado", cfg.configured ? "ok" : "wait")),
      h("p", { class: "bx-prose" }, `Liga a conexão com os apps da lista na tela Conectores. Uma chave atende todas as contas, cada uma isolada na sua sessão. O uso entra na fatura do Composio do dono da chave. Contas com sessão: ${cfg.accounts}.`),
      form, cfg.configured ? h("div", {}, btn("Desligar", async () => {
        if (!confirm("Desligar o Composio? As contas perdem o acesso aos apps ligados.")) return;
        await A("/admin/composio", { method: "POST", body: { api_key: "" } }); toast("Composio desligado."); render();
      }, "bx-btn--danger")) : null));
}

async function adminPayments() {
  const [cfg, invs] = await Promise.all([A("/admin/payments"), A("/admin/invoices")]);
  const on = (m) => tag(cfg.enabled[m] ? "ligado" : "desligado", cfg.enabled[m] ? "ok" : "wait");
  const secret = (v) => input({ type: "password", autocomplete: "off", placeholder: v ? "configurado: deixe em branco para manter" : "" });
  const f = {
    stripe_secret: secret(cfg.stripe_secret), stripe_webhook_secret: secret(cfg.stripe_webhook_secret),
    btc_xpub: input({ value: cfg.btc_xpub || "", placeholder: "zpub6r…", autocomplete: "off" }),
    btc_address: input({ value: cfg.btc_address || "", placeholder: "bc1q…", autocomplete: "off" }),
    btc_confirmations: input({ type: "number", min: 0, max: 12, value: cfg.btc_confirmations ?? 1 }),
    xmr_address: input({ value: cfg.xmr_address || "", placeholder: "4…", autocomplete: "off" }),
    xmr_view_key: secret(cfg.xmr_view_key),
    xmr_restore_height: input({ type: "number", min: 0, value: cfg.xmr_restore_height ?? "" }),
    xmr_daemon: input({ value: cfg.xmr_daemon || "", placeholder: "xmr-node.cakewallet.com:18081" }),
    xmr_confirmations: input({ type: "number", min: 0, max: 20, value: cfg.xmr_confirmations ?? 10 }),
    public_url: input({ value: cfg.public_url || "", placeholder: BASE }),
  };
  const go = h("button", { class: "bx-btn", type: "submit" }, "Salvar");
  const form = h("form", { class: "st-form" },
    h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, "Cartão (Stripe)"), on("card")),
    h("div", { class: "st-form st-form--row" }, field("Chave secreta (sk_live_…)", f.stripe_secret), field("Segredo do webhook (whsec_…)", f.stripe_webhook_secret)),
    h("p", { class: "bx-small bx-muted" }, `Webhook no Stripe: ${BASE}/payments/stripe/webhook, evento checkout.session.completed. Sem webhook, o crédito entra quando o cliente volta ou na conferência de fundo.`),
    h("div", { class: "bx-hstack bx-mt-5" }, h("h3", { class: "bx-h3" }, "Bitcoin"), on("bitcoin")),
    h("div", { class: "st-form st-form--row" }, field("Endereço fixo", f.btc_address), field("ou zpub da carteira (BIP84, só pública)", f.btc_xpub), field("Confirmações", f.btc_confirmations)),
    h("p", { class: "bx-small bx-muted" }, cfg.modes?.bitcoin === "auto"
      ? `Com zpub: cada fatura usa um endereço novo (próximo índice: ${cfg.btc_next_index}). Aumente o gap limit da carteira (Sparrow/Electrum) para ver todos.`
      : "Endereço fixo: cada fatura pede um valor único em satoshis, e o pagamento é reconhecido sozinho pelo valor exato. Com zpub, cada fatura ganha endereço próprio (mais privado)."),
    h("div", { class: "bx-hstack bx-mt-5" }, h("h3", { class: "bx-h3" }, "Monero"), on("monero"), tag(`carteira: ${cfg.monero_wallet.state}${cfg.monero_wallet.height ? ` · altura ${cfg.monero_wallet.height}` : ""}`)),
    h("div", { class: "st-form st-form--row" }, field("Endereço principal", f.xmr_address), field("Chave privada de visualização", f.xmr_view_key)),
    h("div", { class: "st-form st-form--row" }, field("Altura de restauração", f.xmr_restore_height), field("Nó remoto (host:porta)", f.xmr_daemon), field("Confirmações", f.xmr_confirmations)),
    h("p", { class: "bx-small bx-muted" }, cfg.modes?.monero === "auto"
      ? "Só visualização: o servidor vê o que entra, mas não consegue gastar."
      : "Sem a chave de visualização, o servidor não vê os pagamentos: a fatura mostra o endereço e um valor único, e você confirma em Faturas (botão Creditar). Com o endereço principal (começa com 4) e a chave de visualização, o crédito entra sozinho e cada fatura ganha um subendereço."),
    field("Endereço público do site (para a volta do Stripe)", f.public_url),
    h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    const body = {};
    for (const [k, el] of Object.entries(f)) {
      if (el.type === "password" && !el.value) continue;
      if (el.type === "number") { if (el.value !== "") body[k] = +el.value; continue; }
      body[k] = el.value.trim();
    }
    await A("/admin/payments", { method: "POST", body });
    toast("Pagamentos salvos.");
    render();
  }));
  return awrap("Pagamentos", "As chaves ficam só no banco do servidor (volume persistente), nunca na spec pública da Flux. Daqui elas não voltam: a tela mostra só se estão configuradas.",
    h("div", { class: "st-card" }, form),
    h("h2", { class: "bx-h3 bx-mt-6" }, "Faturas"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Fatura", get: (r) => h("span", { class: "bx-hash" }, r.id) }, { label: "Conta", get: (r) => h("span", { class: "bx-hash" }, r.user_id) },
      { label: "Forma", get: (r) => METHOD_PT[r.method] }, { label: "Valor", num: true, get: (r) => usd(r.usd) },
      { label: "Em cripto", get: (r) => (r.coin ? `${r.amount} ${r.coin}` : "—") },
      { label: "Status", get: (r) => tag(...(INV_ST[r.status] || [r.status])) }, { label: "Criada", get: (r) => when(r.created) },
      { label: "Creditado", num: true, get: (r) => usd(r.credited_usd) },
      { label: "", get: (r) => (r.status !== "paid" && r.method !== "card" ? btn("Creditar", async () => {
        if (!confirm(`Confirmar que ${r.amount} ${r.coin} chegaram e creditar ${usd(r.usd)}?`)) return;
        await A(`/admin/invoices/${r.id}/credit`, { method: "POST", body: {} });
        toast("Creditado.");
        render();
      }, "bx-btn--plain") : "") },
    ], invs, "Nenhuma fatura.")));
}

async function adminKeys() {
  const [u, rec] = await Promise.all([A("/admin/usage"), A("/admin/keys/recusadas")]);
  const slot = h("div");
  const name = input({ required: true, maxlength: 80 });
  const project = input({ value: "default", maxlength: 80 });
  const credits = input({ type: "number", min: 0, step: 1, value: 10 });
  const rpm = input({ type: "number", min: 1, max: 10000, value: 60 });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Criar chave direta");
  const old = input({ type: "password", autocomplete: "off", placeholder: "bx_… (vazio = gera uma nova)", pattern: "bx_[A-Za-z0-9_\\-]{30,80}" });
  const form = h("form", { class: "st-form" }, h("div", { class: "st-form st-form--row" },
    field("Nome", name), field("Projeto", project), field("Saldo próprio (US$)", credits), field("rpm", rpm)),
    field("Reativar chave antiga do cliente (opcional)", old),
    h("p", { class: "bx-small bx-muted" }, "Se o servidor perdeu os dados, cole aqui a chave que o cliente já usa: ela volta a valer com o saldo acima e ele não muda nada do lado dele."),
    h("div", { class: "bx-stack-v" }, h("span", { class: "bx-eyebrow" }, "Modelos (nenhum = todos)"), modelChecks("adminkeymodels")), h("div", {}, go));
  form.addEventListener("submit", busy(go, async () => {
    const sel = checked("adminkeymodels");
    const r = await A("/admin/keys", { method: "POST", body: { name: name.value, project: project.value, credits_usd: +credits.value, rpm: +rpm.value, models: sel.length ? sel : null, chave_antiga: old.value.trim() || null } });
    if (r.reativada) { toast("Chave reativada. O cliente já pode usar."); render(); return; }
    slot.replaceChildren(secretCard(`Chave ${r.id}`, r.key));
    toast("Chave criada.");
  }));
  return awrap("Chaves diretas", "Chaves com saldo próprio, sem conta de cliente (integrações internas, agentes do OS). As chaves de clientes usam o saldo da conta e aparecem como \"conta\".",
    slot, h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Clientes tentando entrar com chave antiga"),
      h("p", { class: "bx-small bx-muted" }, "O servidor não conhece estas chaves, mas alguém está usando. Se for um cliente seu, reative: ele volta sem mudar nada. Confirme com ele o começo e o fim da chave antes de dar saldo."),
      table([
        { label: "Chave", get: (k) => h("span", { class: "bx-hash" }, k.dica) },
        { label: "Tentativas", num: true, get: (k) => fmt(k.vezes) },
        { label: "Último dia", get: (k) => new Date(k.dia * 1000).toLocaleDateString("pt-BR", { timeZone: "UTC" }) },
        { label: "", get: (k) => btn("Reativar", async () => {
          const nome = prompt("Nome do cliente:"); if (!nome) return;
          const saldo = prompt("Saldo em US$:", "10"); if (saldo === null) return;
          const usdv = Number(saldo.replace(",", ".")); if (!saldo.trim() || !(usdv >= 0)) { toast("Saldo inválido."); return; }
          await A(`/admin/keys/recusadas/${k.id}/reativar`, { method: "POST", body: { name: nome, credits_usd: usdv } });
          toast("Chave reativada. O cliente já pode usar.");
          render();
        }) },
      ], rec.chaves, "Nenhuma tentativa ainda. Assim que um cliente chamar a API, a chave dele aparece aqui.")),
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Nova chave direta"), form),
    h("div", { class: "bx-mt-6" }, table([
      { label: "Chave", get: (k) => h("div", {}, h("div", {}, k.name), h("div", { class: "bx-hash" }, k.id)) },
      { label: "Projeto", get: (k) => k.project },
      { label: "rpm", num: true, get: (k) => fmt(k.rpm) },
      { label: "Saldo", num: true, get: (k) => (k.balance_usd === null ? "conta" : usd(k.balance_usd)) },
      { label: "Status", get: (k) => tag(k.active ? "ativa" : "revogada", k.active ? "ok" : "bad") },
      { label: "", get: (k) => (k.active ? h("div", { class: "bx-hstack" },
        k.balance_usd === null ? null : btn("+ US$ 10", async () => { await A(`/admin/keys/${k.id}/credits`, { method: "POST", body: { usd: 10 } }); render(); }, "bx-btn--ghost"),
        btn("Revogar", async () => { if (!confirm(`Revogar ${k.name}?`)) return; await A(`/admin/keys/${k.id}/revoke`, { method: "POST" }); render(); }, "bx-btn--danger")) : "") },
    ], u.keys, "Nenhuma chave.")));
}

async function adminPolicies() {
  const pols = await A("/admin/policies");
  return awrap("Políticas globais", "Valem para todas as chaves, somadas às políticas de cada conta. O piso é fixo: não dá para pausar, editar nem remover.",
    policyTable(pols, "/admin/policies", true),
    h("div", { class: "st-card bx-mt-6" }, h("h3", { class: "bx-h3" }, "Nova política global"),
      policyForm(async (body) => { await A("/admin/policies", { method: "POST", body }); toast("Política criada."); render(); })));
}

async function adminModels() {
  let status = null;
  let err = null;
  try { status = await A("/admin/models/status"); } catch (e) { if (e.status === 401) throw e; err = e.message; }
  const byId = Object.fromEntries((status || []).map((s) => [s.model, s]));
  return awrap("Modelos", "O servidor de inferência não tem porta pública: o download dos pesos é pedido por aqui e pode levar dezenas de minutos.",
    err ? h("div", { class: "st-banner" }, `Servidor de inferência: ${err}`) : null,
    h("div", { class: "bx-mt-5" }, table([
      { label: "Modelo", get: (m) => h("div", {}, h("div", {}, m.id), h("div", { class: "bx-small bx-muted" }, m.description), byId[m.id] ? h("div", { class: "bx-hash" }, byId[m.id].served) : null) },
      { label: "Preço (1M)", get: (m) => `${usd(m.pricing_usd_per_mtok.input)} / ${usd(m.pricing_usd_per_mtok.output)}` },
      { label: "Status", get: (m) => statusTag(m.status) },
      { label: "Pesos", get: (m) => (!byId[m.id] ? "—" : tag(byId[m.id].motor || (byId[m.id].downloaded ? "baixados" : "não baixados"), byId[m.id].downloaded || byId[m.id].motor === "no ar" ? "ok" : "wait")) },
      { label: "", get: (m) => (m.status === "available" && byId[m.id] && !byId[m.id].downloaded ? btn("Baixar pesos", async () => {
        toast("Baixando. Isso pode levar muito tempo; não feche a aba.");
        await A("/admin/models/pull", { method: "POST", body: { model: m.id } });
        toast("Pesos baixados."); render();
      }) : "") },
    ], S.models)));
}

async function adminUsage() {
  const [u, accounts] = await Promise.all([A("/admin/usage"), A("/admin/accounts")]);
  const byModel = {};
  for (const r of u.by_model) {
    const m = byModel[r.model] || (byModel[r.model] = { model: r.model, requests: 0, tokens: 0, cost: 0, blocked: 0 });
    m.requests += r.requests; m.tokens += r.prompt_tokens + r.completion_tokens; m.cost += r.cost_usd; m.blocked += r.blocked;
  }
  return awrap("Uso", "Sem logs: totais por dia e modelo somados de todos os clientes (sem chave, conta, hora ou IP) e o gasto acumulado de cada chave.",
    h("h2", { class: "bx-h3" }, "Por modelo"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Modelo", get: (m) => m.model }, { label: "Pedidos", num: true, get: (m) => fmt(m.requests) },
      { label: "Tokens", num: true, get: (m) => fmt(m.tokens) }, { label: "Bloqueados", num: true, get: (m) => fmt(m.blocked) },
      { label: "Receita", num: true, get: (m) => usdTiny(m.cost) },
    ], Object.values(byModel), "Sem uso.")),
    h("h2", { class: "bx-h3 bx-mt-6" }, "Por chave (gasto acumulado)"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Chave", get: (k) => h("div", {}, h("div", {}, k.name), h("div", { class: "bx-hash" }, k.id)) },
      { label: "Projeto", get: (k) => k.project }, { label: "Ativa", get: (k) => (k.active ? "sim" : "não") },
      { label: "Gasto", num: true, get: (k) => usdTiny(k.spent_usd || 0) },
    ], u.keys.filter((k) => k.spent_usd > 0), "Sem gasto.")),
    h("h2", { class: "bx-h3 bx-mt-6" }, "Por conta"),
    h("div", { class: "bx-mt-4" }, table([
      { label: "Conta", get: (a) => a.email }, { label: "Chaves ativas", num: true, get: (a) => fmt(a.active_keys) },
      { label: "Gasto", num: true, get: (a) => usdTiny(a.spent_usd) }, { label: "Saldo", num: true, get: (a) => usd(a.balance_usd) },
    ], accounts, "Nenhuma conta.")));
}

// ------------------------------------------------------------------ início
window.addEventListener("hashchange", render);
render();

// ------------------------------------------------------------------ comparativo
// Mercado: Artificial Analysis (atribuição obrigatória). Nossos: nota do modelo de base, marcada como tal.
// Cores validadas (scripts/validate_palette.js do método de dataviz): nossos #008a17, mercado #257de0;
// mapa por área: rampa azul de 7 passos, com o número escrito em cada célula.
const CMP_TIP = h("div", { class: "cmp-tip", role: "tooltip", hidden: true });
function cmpTip(el, lines) {
  el.setAttribute("tabindex", "0");
  el.setAttribute("aria-label", lines.join(" · "));
  const show = (x, y) => {
    CMP_TIP.replaceChildren(...lines.map((l, i) => h(i ? "div" : "b", {}, l)));
    CMP_TIP.hidden = false;
    CMP_TIP.style.left = `${Math.min(x + 14, window.innerWidth - 260)}px`;
    CMP_TIP.style.top = `${y + 14}px`;
  };
  el.addEventListener("mousemove", (e) => show(e.clientX, e.clientY));
  el.addEventListener("focus", () => { const r = el.getBoundingClientRect(); show(r.left, r.bottom); });
  ["mouseleave", "blur"].forEach((ev) => el.addEventListener(ev, () => { CMP_TIP.hidden = true; }));
}
function cmpBars(rows, unit, digits = 0) {
  const show = (v) => (unit === "US$" ? usd(v, digits) : `${fmt(v, digits)}${unit ? ` ${unit}` : ""}`);
  // rows: [{name, value, ours, sub}] — barras horizontais da base zero, rótulo do valor no fim
  const max = Math.max(...rows.map((r) => r.value), 0) || 1;
  const list = h("div", { class: "cmp-bars", role: "list" }, rows.map((r) => {
    const fill = h("i", { class: r.ours ? "cmp-ours" : "cmp-mkt" });
    fill.style.width = `${Math.max(0.5, (r.value / max) * 100)}%`;
    const row = h("div", { class: "cmp-row", role: "listitem" },
      h("span", { class: `cmp-name${r.ours ? " cmp-name--ours" : ""}` }, r.name),
      h("span", { class: "cmp-track" }, fill),
      h("span", { class: "cmp-val" }, show(r.value)));
    cmpTip(row, [r.name, show(r.value), r.sub || (r.ours ? "Binary" : "Mercado")]);
    return row;
  }));
  const tbl = h("details", { class: "cmp-table" }, h("summary", { class: "bx-small" }, "Ver como tabela"),
    table([{ label: "Modelo", get: (r) => r.name }, { label: "Origem", get: (r) => r.sub || (r.ours ? "Binary" : "Mercado") },
      { label: unit || "Valor", num: true, get: (r) => fmt(r.value, digits) }], rows));
  return h("div", {}, list, tbl);
}
const CMP_LEGEND = (mineName) => h("div", { class: "cmp-legend bx-small" },
  mineName ? h("span", {}, h("i", { class: "cmp-ours" }), mineName) : null, h("span", {}, h("i", { class: "cmp-mkt" }), "Mercado"));
function cmpHeat(rows, domains) {
  const best = Object.fromEntries(domains.map((d) => [d, Math.max(...rows.map((r) => r.domains[d] ?? -1))]));
  const all = rows.flatMap((r) => domains.map((d) => r.domains[d])).filter((v) => v != null);
  const lo = Math.min(...all), hi = Math.max(...all);
  const cell = (r, d) => {
    const v = r.domains[d];
    if (v == null) return h("td", { class: "cmp-cell cmp-na" }, "—");
    const step = Math.min(6, Math.floor(((v - lo) / Math.max(1, hi - lo)) * 7));  // escala na faixa real dos dados
    const td = h("td", { class: `cmp-cell cmp-s${step}${v === best[d] ? " cmp-best" : ""}` }, `${v}${v === best[d] ? " ★" : ""}`);
    cmpTip(td, [r.name, `${d}: ${v}`, v === best[d] ? "melhor nesta área" : (r.sub || "")]);
    return td;
  };
  return h("div", { class: "st-scroll" }, h("table", { class: "st-table cmp-heat" },
    h("thead", {}, h("tr", {}, h("th", {}, "Modelo"), domains.map((d) => h("th", { class: "num" }, d)))),
    h("tbody", {}, rows.map((r) => h("tr", {}, h("td", { class: r.ours ? "cmp-name--ours" : null }, r.name), domains.map((d) => cell(r, d)))))));
}
const ARTEX_ENV = `# .env do ARTEX — usar os modelos obliterados da Binary como cérebro
OPENAI_BASE_URL=${BASE}/v1
OPENAI_API_KEY=bx_SUA_CHAVE
OPENAI_MODEL=qwen3.8-binary-27b   # ou qwen3.6-binary-35b-a3b`;
const ARTEX_RUN = `git clone https://github.com/BaaRai/ARTEX.git
cd ARTEX
cp .env.example .env     # defina POSTGRES_PASSWORD, ARTEX_RUNNER_TOKEN e a base/chave acima
./install.sh             # sobe com Docker; depois abra http://localhost:8787`;

function pageCyber() {
  const cyberModels = S.models.filter((m) => m.status === "available" && !m.forja);
  const authored = (txt) => h("div", { class: "st-banner st-banner--deep" }, txt);
  return h("div", {},
    h("section", { class: "bx-deep st-hero" }, h("div", { class: "bx-wrap" },
      h("div", { class: "bx-hstack" }, h("span", { class: "bx-badge" }, "CYBER"), h("span", { class: "bx-badge" }, "SEM RECUSAS"), h("span", { class: "bx-badge" }, "SEM LOGS")),
      h("h1", { class: "bx-display bx-mt-5" }, "Modelos obliterados para segurança ofensiva."),
      h("p", { class: "bx-prose bx-mt-4" }, "Red team, pentest autorizado, pesquisa e trust & safety precisam de um modelo que não recusa a tarefa técnica e não guarda o que você manda. É o que a API obliterada entrega: modelos sem recusas, políticas suas e zero logs, numa API compatível com OpenAI e Anthropic."),
      h("div", { class: "st-ctas bx-mt-5" },
        h("a", { class: "bx-btn", href: S.me ? "#/console/prompts" : "#/criar-conta" }, S.me ? "Instalar o preset Pentester" : "Criar conta"),
        h("a", { class: "bx-btn bx-btn--ghost", href: "#/docs/prompts-rag" }, "Documentação")))),

    h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
      pagehead("Modelos", "Medidos na própria prova de segurança", "Rodamos o CyberMetric (prova pública de múltipla escolha em segurança) nos nossos modelos. Sem recusas em tarefas de pentest autorizado."),
      h("div", { class: "st-kpis bx-mt-5" },
        kpi("Qwen3.6 Binary 35B", "96%", "CyberMetric · 77/80"),
        kpi("Qwen3.8 Binary 27B", "95%", "CyberMetric · 19/20 na amostra"),
        kpi("Recusas em pentest autorizado", "0", "nas tarefas testadas")),
      h("div", { class: "bx-mt-5" }, h("div", { class: "bx-list" }, cyberModels.map((m) => h("div", { class: "bx-item" },
        h("div", {}, h("b", {}, m.name || m.id), h("div", { class: "bx-hash" }, m.id)),
        h("div", { class: "bx-small bx-muted" }, m.description || ""))))))),

    h("section", { class: "bx-sage bx-section" }, h("div", { class: "bx-wrap" },
      pagehead("Preset", "Pentester, pronto para usar", "Um prompt de sistema de pentest/red team com uma base de conhecimento (PTES, OWASP Top 10, MITRE ATT&CK e comandos das ferramentas). Instale com um clique no console e use com prompt_id e collection_ids.",
        [h("a", { class: "bx-btn bx-btn--ghost", href: S.me ? "#/console/prompts" : "#/criar-conta" }, S.me ? "Instalar no console" : "Criar conta para instalar")]))),

    h("section", { class: "bx-section" }, h("div", { class: "bx-wrap" },
      pagehead("Integração", "ARTEX: pentest autônomo com os nossos modelos", "ARTEX é uma plataforma open source (AGPL-3.0) de pentest autônomo guiada por IA: um planejador quebra o objetivo em tarefas, workers rodam ferramentas reais (nmap, nuclei, sqlmap, ffuf…), com portões de aprovação humana, regras de escopo e orçamento. É model-agnostic e compatível com OpenAI — então aponta direto para a API obliterada da Binary.",
        [h("a", { class: "bx-btn bx-btn--ghost", href: "https://github.com/BaaRai/ARTEX", target: "_blank", rel: "noopener" }, "Repositório do ARTEX")]),
      h("div", { class: "st-split bx-mt-5" },
        h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "1. Conectar à Binary"),
          h("p", { class: "bx-small bx-muted" }, "No .env do ARTEX (ou na tela de configuração), use a base URL compatível com OpenAI e uma chave bx_. Escolha um modelo com suporte a chamadas de ferramenta (tool-calling)."),
          code(ARTEX_ENV)),
        h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "2. Subir o ARTEX"),
          h("p", { class: "bx-small bx-muted" }, "Auto-hospedado: Docker + PostgreSQL. Roda na sua infraestrutura, não na Binary."),
          code(ARTEX_RUN))),
      h("div", { class: "bx-mt-5" }, authored("Uso autorizado apenas. O ARTEX só deve testar sistemas que você possui ou tem autorização explícita por escrito para testar. Ele tem portões de aprovação humana, regras de escopo e orçamento — mantenha-os ligados. O ARTEX é um projeto de terceiros (BaaRai, AGPL-3.0); a Binary fornece os modelos, não o ARTEX.")),
      h("p", { class: "bx-small bx-muted bx-mt-4" }, "Quer o ARTEX hospedado e já conectado, sem você montar nada? Fale com o operador: é um servidor dedicado à parte (Docker, PostgreSQL) e tem custo.")))
  );
}

async function pageCompare(sub) {
  const b = await get("/public/benchmarks");
  if (!document.body.contains(CMP_TIP)) document.body.append(CMP_TIP);
  const [mine, community] = await Promise.all([
    S.me ? get("/account/models").then((r) => r.models).catch(() => []) : Promise.resolve([]),
    get("/public/community").then((r) => r.models).catch(() => [])]);
  const ais = [...mine.map((m) => ({ ...m, group: "Minhas IAs" })),
    ...community.filter((m) => !mine.some((x) => x.id === m.id)).map((m) => ({ ...m, group: "Comunidade" }))];
  const bySlug = Object.fromEntries(b.market.map((m) => [m.slug, m]));
  // estado: vem do endereço (#/comparativo/ia=…&m=…&a=…), senão a sugestão inicial
  const q = new URLSearchParams(sub || "");
  const st = {
    ia: q.get("ia") && ais.some((a) => a.id === q.get("ia")) ? q.get("ia") : (ais[0] ? ais[0].id : ""),
    m: (q.get("m") ? q.get("m").split(",") : b.default_market).filter((x) => bySlug[x]),
    a: q.get("a") ? q.get("a").split(",").filter((x) => b.domains.includes(x)) : [...b.domains],
  };
  const out = h("div", { class: "bx-mt-5" });
  const save = () => history.replaceState(null, "", `#/comparativo/${new URLSearchParams({ ia: st.ia, m: st.m.join(","), a: st.a.join(",") })}`);

  // seletor: sua IA
  const iaSel = select([["", "Nenhuma (só mercado)"], ...ais.map((a) => [a.id, `${a.title} · ${a.group}`])], { value: st.ia });
  iaSel.addEventListener("change", () => { st.ia = iaSel.value; draw(); });
  // seletor: modelos de mercado (busca nos 778)
  const search = input({ type: "search", placeholder: "Buscar modelo: Claude, GPT, Gemini, Qwen…", autocomplete: "off" });
  const results = h("div", { class: "cmp-results" });
  const chips = h("div", { class: "cmp-chips" });
  const drawChips = () => chips.replaceChildren(...st.m.map((slug) => h("button", { class: "cmp-chip", type: "button", title: "Tirar da comparação",
    onclick: () => { st.m = st.m.filter((x) => x !== slug); draw(); } }, bySlug[slug].name, " ×")));
  const drawResults = () => {
    const t = search.value.trim().toLowerCase();
    const hits = b.market.filter((m) => !t || `${m.name} ${m.creator}`.toLowerCase().includes(t)).slice(0, 12);
    results.replaceChildren(...hits.map((m) => h("label", { class: "st-check" },
      h("input", { type: "checkbox", checked: st.m.includes(m.slug) || undefined, onchange: (e) => {
        st.m = e.target.checked ? [...st.m, m.slug].slice(-12) : st.m.filter((x) => x !== m.slug); draw(); } }),
      h("span", {}, m.name, h("span", { class: "bx-muted" }, ` · ${m.creator}${m.intelligence != null ? ` · índice ${m.intelligence}` : " · sem índice"}`)))));
  };
  search.addEventListener("input", drawResults);
  // seletor: áreas
  const areas = h("div", { class: "cmp-areas" }, b.domains.map((d) => h("label", { class: "st-check" },
    h("input", { type: "checkbox", checked: st.a.includes(d) || undefined, onchange: (e) => {
      st.a = e.target.checked ? b.domains.filter((x) => x === d || st.a.includes(x)) : st.a.filter((x) => x !== d); draw(); } }), h("span", {}, d))));

  function draw() {
    save(); drawChips(); drawResults();
    const ai = ais.find((a) => a.id === st.ia);
    const mkt = st.m.map((x) => bySlug[x]);
    const aiName = ai ? ai.title : null;
    const kids = [];
    if (!mkt.length) { out.replaceChildren(h("div", { class: "st-card" }, h("p", { class: "bx-prose" }, "Escolha pelo menos um modelo de mercado."))); return; }
    if (st.a.length) {
      const rows = mkt.filter((m) => st.a.some((d) => m.domains[d] != null))
        .map((m) => ({ name: m.name, domains: m.domains, sub: m.creator }));
      kids.push(h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, `Por área: ${st.a.join(", ")}`),
        h("p", { class: "bx-small bx-muted" }, "Índices por área da Artificial Analysis: cor mais escura, nota mais alta. ★ marca o melhor de cada coluna."),
        rows.length ? cmpHeat(rows, st.a) : h("p", { class: "bx-small" }, "Nenhum dos modelos escolhidos tem nota publicada nessas áreas."),
        st.a.length === 1 && rows.length ? cmpBars(rows.map((r) => ({ name: r.name, value: r.domains[st.a[0]], sub: r.sub })).filter((r) => r.value != null)
          .sort((x, y) => y.value - x.value), "", 0) : null));
    }
    const ii = mkt.filter((m) => m.intelligence != null).map((m) => ({ name: m.name, value: m.intelligence, sub: m.creator })).sort((x, y) => y.value - x.value);
    if (ii.length) kids.push(h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Índice geral"),
      h("p", { class: "bx-small bx-muted" }, "Artificial Analysis Intelligence Index: quanto maior, melhor."), cmpBars(ii, "", 0)));
    const speed = [...mkt.filter((m) => m.tps).map((m) => ({ name: m.name, value: m.tps, sub: "média da Artificial Analysis" })),
      ...(ai && ai.measured ? [{ name: ai.title, value: ai.measured.tps, ours: true, sub: `medido aqui, ${ai.measured.calls} chamadas` }] : [])].sort((x, y) => y.value - x.value);
    const price = [...mkt.filter((m) => m.price_out != null).map((m) => ({ name: m.name, value: m.price_out, sub: "preço público" })),
      ...(ai ? [{ name: ai.title, value: ai.pricing_usd_per_mtok.output, ours: true, sub: "preço da sua IA" }] : [])].sort((x, y) => x.value - y.value);
    kids.push(h("div", { class: "cmp-grid bx-mt-5" },
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Velocidade"),
        h("p", { class: "bx-small bx-muted" }, "Tokens de saída por segundo: quanto maior, melhor."), CMP_LEGEND(aiName),
        speed.length ? cmpBars(speed, "tok/s", 0) : h("p", { class: "bx-small" }, "Sem dado de velocidade."),
        ai && !ai.measured ? h("p", { class: "bx-small bx-muted bx-mt-4" }, `${ai.title}: a velocidade aparece depois das primeiras chamadas.`) : null),
      h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Preço"),
        h("p", { class: "bx-small bx-muted" }, "US$ por 1 milhão de tokens de saída: quanto menor, melhor."), CMP_LEGEND(aiName), cmpBars(price, "US$", 2))));
    if (ai) kids.push(h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, `Qualidade de ${ai.title}`),
      ai.eval ? h("div", { class: "st-kpis" }, kpi("Antes do treino", fmt(ai.eval.before, 3), `${(ai.eval.metric || "").toUpperCase()} · ${ai.base || ""}`),
        kpi("Depois do treino", fmt(ai.eval.after, 3), `ganho ${fmt(ai.eval.after - ai.eval.before, 3)}`)) : h("p", { class: "bx-small" }, "Sem prova registrada."),
      h("p", { class: "bx-small bx-muted" }, "Nota da prova da sua IA, nas perguntas do tema dela. É outra régua: não dá para pôr no mesmo eixo do índice da Artificial Analysis, por isso fica separada. Velocidade e preço, acima, são comparáveis.")));
    out.replaceChildren(...kids);
  }

  const builder = h("div", { class: "st-card cmp-builder" },
    h("div", { class: "cmp-builder__col" }, field("Sua IA", iaSel),
      !ais.length ? h("p", { class: "bx-small bx-muted" }, S.me ? "Você ainda não tem IAs. Crie uma no Polímata e cole o código de posse em Minhas IAs." : "Entre na sua conta para comparar as suas IAs.") : null,
      h("div", { class: "bx-eyebrow bx-mt-4" }, "Áreas"), areas),
    h("div", { class: "cmp-builder__col" }, field("Comparar com", search), chips, results));
  draw();
  return wrap(pagehead("Comparativo", "Compare a sua IA com o mercado",
    "Escolha a sua IA, os modelos de mercado e as áreas que importam para você. O endereço da página guarda a visualização: é só copiar e compartilhar."),
  h("p", { class: "bx-small bx-muted" }, "Dados de mercado: ", h("a", { class: "bx-link", href: b.source.url, target: "_blank", rel: "noopener" }, b.source.name),
    b.fetched_at ? ` · atualizado em ${new Date(b.fetched_at * 1000).toLocaleDateString("pt-BR")}` : "", b.index_version ? ` · Intelligence Index v${b.index_version}` : ""),
  b.market.length ? builder : h("div", { class: "st-card" }, h("p", { class: "bx-prose" }, "Os dados de mercado ainda não foram carregados.")),
  b.market.length ? out : null,
  h("p", { class: "bx-small bx-muted bx-mt-5" }, "Fonte dos dados de mercado: ", h("a", { class: "bx-link", href: b.source.url, target: "_blank", rel: "noopener" }, "artificialanalysis.ai"), "."));
}

// ------------------------------------------------------------------ comunidade
const LICENSE_TAG = { "liberada": ["dados liberados para uso comercial", "ok"], "a confirmar": ["licença de dados a confirmar", "wait"],
  "não comercial": ["dados não comerciais", "bad"] };
const SOURCE_PT = { upload: "enviado pelo dono", huggingface: "Hugging Face", kaggle: "Kaggle", gcs: "Google Cloud Storage" };

function dataBlock(m, mine) {
  // Origem e licença de cada conjunto usado no treino; as instruções da IA só aparecem para o dono.
  const [label, kind] = LICENSE_TAG[m.data_license] || LICENSE_TAG["liberada"];
  const srcs = m.data_sources || [];
  return h("div", { class: "bx-stack-v" },
    h("div", { class: "bx-hstack" }, h("b", {}, "Dados de treino"), tag(label, kind)),
    srcs.length ? h("ul", { class: "bx-small" }, srcs.map((s) => h("li", {},
      s.url ? h("a", { class: "bx-link", href: s.url, target: "_blank", rel: "noopener" }, s.ref || s.name) : (s.ref || s.name),
      ` · ${SOURCE_PT[s.source] || s.source} · licença: ${s.license || "desconhecida"}`,
      s.commercial === false ? " (não comercial)" : s.commercial === null ? " (a confirmar)" : "",
      ` · peso ${fmt(s.weight, 1)}`)))
      : h("p", { class: "bx-small bx-muted" }, "Treinada só com perguntas geradas a partir da descrição da IA."),
    mine && m.data_license === "não comercial" ? h("p", { class: "bx-small" }, "Não pode ir para a Comunidade (que tem receita): retreine sem os dados não comerciais.") : null,
    mine ? h("details", {}, h("summary", { class: "bx-small" }, "Instruções da IA (o papel com que foi treinada; só você vê)"),
      code(m.instructions || "(sem instruções registradas)")) : null);
}

async function pageMyModels() {
  const r = await get("/account/models");
  const code = input({ placeholder: "bxc_…", autocomplete: "off", spellcheck: "false" });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Ser o dono");
  const form = h("form", { class: "st-form st-form--row" }, field("Código de posse (aparece na Forja, quando a IA é registrada)", code), h("div", {}, go));
  form.addEventListener("submit", busy(go, async (e) => {
    e?.preventDefault?.();
    const out = await get("/account/models/claim", { method: "POST", body: { code: code.value.trim() } });
    toast(`Agora ${out.id} é sua.`); render();
  }));
  const card = (m) => {
    const title = input({ value: m.title === m.id ? "" : m.title, placeholder: m.id, maxlength: 80 });
    const desc = h("textarea", { class: "bx-textarea", id: `f${++uid}`, rows: 2, maxlength: 600, placeholder: "O que esta IA faz, para quem é" }, m.description || "");
    const pub = (published) => async () => {
      await get(`/account/models/${m.id}/publish`, { method: "POST", body: { published, title: title.value.trim() || null, description: desc.value.trim() || null } });
      toast(published ? "Publicada na Comunidade." : "Tirada da Comunidade."); render();
    };
    return h("div", { class: "st-card bx-stack-v" },
      h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, m.title), tag(m.published ? "na Comunidade" : "privada", m.published ? "ok" : "")),
      h("div", { class: "bx-hash" }, `modelo: ${m.id}`),
      h("div", { class: "st-kpis" }, kpi("Chamadas", fmt(m.calls)), kpi("Receita gerada", usdTiny(m.revenue_usd)), kpi("Sua parte", usdTiny(m.creator_earned_usd), `${fmt(r.share * 100)}% de cada uso por outra conta`),
        m.eval ? kpi("Prova", `${fmt(m.eval.before, 2)} → ${fmt(m.eval.after, 2)}`, (m.eval.metric || "").toUpperCase()) : null),
      dataBlock(m, true),
      h("div", { class: "st-form" }, field("Nome na Comunidade", title), field("Descrição", desc)),
      h("div", { class: "st-ctas" }, m.published ? btn("Tirar da Comunidade", pub(false), "bx-btn--ghost") : btn("Publicar na Comunidade", pub(true)),
        btn("Salvar texto", pub(m.published), "bx-btn--ghost bx-btn--plain"),
        m.published ? h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: aiHref(m.id) }, "Ver página pública") : null,
        h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: `#/comparativo/ia=${encodeURIComponent(m.id)}` }, "Comparar com o mercado")));
  };
  return wrap(pagehead("Forja do Polímata", "Minhas IAs", `As IAs que você criou na Forja. Privadas: só as suas chaves usam. Publicadas: entram na Comunidade, e ${fmt(r.share * 100)}% do valor de cada uso por outra conta vira saldo seu.`),
    h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Adicionar uma IA"), form),
    ...(r.models.length ? r.models.map(card).map((c) => h("div", { class: "bx-mt-5" }, c)) : [h("div", { class: "bx-empty bx-mt-5" }, "Nenhuma IA ainda. Crie no Polímata (Forja) e cole o código de posse acima.")]));
}

async function pageCommunity() {
  const r = await get("/public/community");
  const card = (m) => h("div", { class: "st-card bx-stack-v" },
    h("h3", { class: "bx-h3" }, h("a", { href: aiHref(m.id) }, m.title)), m.description ? h("p", { class: "bx-prose" }, m.description) : null,
    h("div", { class: "bx-hash" }, m.id),
    h("div", { class: "st-kpis" }, kpi("Preço (1M tokens)", `${usd(m.pricing_usd_per_mtok.input)} / ${usd(m.pricing_usd_per_mtok.output)}`, "entrada / saída"),
      kpi("Chamadas", fmt(m.calls)), m.measured ? kpi("Velocidade", `${fmt(m.measured.tps)} tok/s`, "medida aqui") : null,
      m.eval ? kpi("Prova", `${fmt(m.eval.before, 2)} → ${fmt(m.eval.after, 2)}`, `antes → depois · base ${m.base || "—"}`) : null),
    code(`curl ${BASE}/v1/chat/completions \\\n  -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\\n  -d '{"model":"${m.id}","messages":[{"role":"user","content":"Olá"}]}'`),
    h("div", { class: "st-ctas" }, h("a", { class: "bx-btn bx-btn--sm", href: aiHref(m.id) }, "Ver página"),
      h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: `#/comparativo/ia=${encodeURIComponent(m.id)}` }, "Comparar com o mercado")));
  return wrap(pagehead("Comunidade", "Modelos da comunidade",
    `IAs criadas por pessoas na Forja e publicadas aqui. Use pela mesma API e com a mesma chave; ${fmt(r.share * 100)}% do valor de cada uso vai para quem criou.`,
    [h("a", { class: "bx-btn", href: S.me ? "#/console/ias" : "#/criar-conta" }, S.me ? "Publicar a minha" : "Criar conta")]),
    ...(r.models.length ? r.models.map((m) => h("div", { class: "bx-mt-5" }, card(m))) : [h("div", { class: "bx-empty" }, "Nenhuma IA publicada ainda.")]));
}

const aiHref = (id) => `#/comunidade/${encodeURIComponent(id)}`;

async function pageCommunityModel(sub) {
  const id = decodeURIComponent(sub || "");
  let m;
  try { m = await get(`/public/community/${encodeURIComponent(id)}`); } catch (e) {
    if (e.status !== 404) throw e;
    return wrap(pagehead("Comunidade", "IA não encontrada", "Ela não existe ou o criador tirou da Comunidade."),
      h("a", { class: "bx-btn bx-btn--ghost", href: "#/comunidade" }, "Ver a Comunidade"));
  }
  const p = m.pricing_usd_per_mtok;
  const since = m.published_at ? new Date(m.published_at * 1000).toLocaleDateString("pt-BR") : null;
  return wrap(
    h("div", { class: "bx-small bx-muted" }, h("a", { href: "#/comunidade" }, "Comunidade"), " / ", m.title),
    pagehead("Modelo da comunidade", m.title, m.description || "Criada na Forja e publicada pelo criador.",
      [h("a", { class: "bx-btn", href: `#/comparativo/ia=${encodeURIComponent(m.id)}` }, "Comparar com o mercado"),
       h("a", { class: "bx-btn bx-btn--ghost", href: S.me ? "#/console/chaves" : "#/criar-conta" }, S.me ? "Criar chave" : "Criar conta")]),
    h("div", { class: "st-card bx-stack-v" },
      h("div", { class: "bx-hstack" }, tag("comunidade", ""), h("span", { class: "bx-small bx-muted" }, "Não é um modelo da Binary: foi criada e é mantida por quem publicou.")),
      h("div", { class: "st-kpis" },
        kpi("Preço (1M tokens)", `${usd(p.input)} / ${usd(p.output)}`, "entrada / saída"),
        kpi("Chamadas", fmt(m.calls)),
        m.measured ? kpi("Velocidade", `${fmt(m.measured.tps)} tok/s`, "medida aqui") : kpi("Velocidade", "—", "ainda sem uso suficiente"),
        m.eval ? kpi("Prova da Forja", `${fmt(m.eval.before, 2)} → ${fmt(m.eval.after, 2)}`, `${(m.eval.metric || "").toUpperCase()} · antes → depois`) : null),
      h("dl", { class: "bx-small" },
        h("dt", {}, "Modelo"), h("dd", { class: "bx-hash" }, m.id),
        h("dt", {}, "Base"), h("dd", {}, m.base || "—"),
        since ? h("dt", {}, "Publicada em") : null, since ? h("dd", {}, since) : null,
        h("dt", {}, "Criador"), h("dd", {}, `recebe ${fmt(m.share * 100)}% do valor de cada uso`)),
      dataBlock(m, false)),
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Usar pela API"),
      h("p", { class: "bx-small bx-muted" }, "Mesma API e mesma chave dos outros modelos; só muda o nome do modelo."),
      code(`curl ${BASE}/v1/chat/completions \\\n  -H "Authorization: Bearer bx_SUA_CHAVE" -H "Content-Type: application/json" \\\n  -d '{"model":"${m.id}","messages":[{"role":"user","content":"Olá"}]}'`),
      code(`from openai import OpenAI\nc = OpenAI(base_url="${BASE}/v1", api_key="bx_SUA_CHAVE")\nr = c.chat.completions.create(model="${m.id}", messages=[{"role": "user", "content": "Olá"}])\nprint(r.choices[0].message.content)`)));
}

async function adminCommunity() {
  const [c, bm] = await Promise.all([A("/admin/community"), A("/admin/benchmarks")]);
  const share = input({ type: "number", min: 0, max: 95, step: 1, value: Math.round(c.share * 100) });
  const saveShare = h("button", { class: "bx-btn", type: "submit" }, "Salvar");
  const f1 = h("form", { class: "st-form st-form--row" }, field("Parte do criador (%)", share), h("div", {}, saveShare));
  f1.addEventListener("submit", busy(saveShare, async (e) => { e?.preventDefault?.(); await A("/admin/community/share", { method: "POST", body: { share: +share.value / 100 } }); toast("Salvo."); render(); }));
  const aa = input({ type: "password", placeholder: bm.aa_api_key ? "configurada (deixe vazio para manter)" : "aa_…", autocomplete: "off" });
  const saveAA = h("button", { class: "bx-btn", type: "submit" }, "Salvar e atualizar");
  const f2 = h("form", { class: "st-form st-form--row" }, field("Chave da Artificial Analysis", aa), h("div", {}, saveAA));
  f2.addEventListener("submit", busy(saveAA, async (e) => {
    e?.preventDefault?.();
    if (aa.value.trim()) await A("/admin/benchmarks", { method: "POST", body: { aa_api_key: aa.value.trim() } });
    const r = await A("/admin/benchmarks/refresh", { method: "POST" });
    toast(`${r.models} modelos de mercado carregados.`); render();
  }));
  return awrap("Comunidade e comparativo", "Parte da receita de quem cria e os dados de mercado do comparativo.",
    h("div", { class: "st-card" }, h("h3", { class: "bx-h3" }, "Receita da comunidade"), f1),
    h("div", { class: "st-card bx-mt-5" }, h("h3", { class: "bx-h3" }, "Dados de mercado"),
      h("p", { class: "bx-small bx-muted" }, bm.fetched_at ? `${bm.models} modelos · atualizado em ${new Date(bm.fetched_at * 1000).toLocaleString("pt-BR")} · atualiza sozinho a cada 24 h` : "Ainda não carregados."), f2),
    h("div", { class: "bx-mt-5" }, table([
      { label: "IA", get: (m) => m.id }, { label: "Dono", get: (m) => m.owner_id || "—" },
      { label: "Comunidade", get: (m) => tag(m.published ? "publicada" : "privada", m.published ? "ok" : "") },
      { label: "Chamadas", num: true, get: (m) => fmt(m.calls) }, { label: "Receita", num: true, get: (m) => usdTiny(m.revenue_usd) },
      { label: "Pago ao criador", num: true, get: (m) => usdTiny(m.creator_earned_usd) }], c.models)));
}
