"use strict";
// Polímata ao vivo: a experiência de construir conversando, em cima do pipeline real do OS
// (ideia → spec → app base → plano → montagem → provas → aprovação → no ar).
// Usa h(), api(), post(), toast(), stepper() e o roteador de app.js. Texto da API só por textContent.

const PM_TEAM = ["polimata", "llm_engineer", "mlops", "qa_safety"];
const PM = { pid: null, root: null, ws: null, p: null, events: [], next: [], running: false, tab: "build",
  docs: [], doc: null, files: [], file: null, refs: {}, nLog: 0, ideaFile: null };

const pmTime = (iso) => new Date(iso).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const pmRole = (id) => (id === "user" ? "Você" : ((S.roles || []).find((r) => r.id === id) || {}).label || id);
const pmShort = (id) => ({ polimata: "Polímata", llm_engineer: "Engenheiro de LLM", mlops: "MLOps", qa_safety: "QA e segurança" })[id] || pmRole(id);

// ------------------------------------------------------------------ início
VIEWS.polimata = () => {
  pmClose();
  const nameIn = h("input", { class: "bx-input", id: "pm-name", maxlength: 80,
    placeholder: "Nome da IA (ex.: Atendente da Loja). Vira o nome do modelo." });
  const box = h("textarea", { class: "bx-textarea", id: "pm-prompt", maxlength: 4000,
    placeholder: "Descreva a IA que você quer criar. Ex.: uma IA que responde perguntas sobre as vendas do mês e mostra o gráfico." });
  const fileIn = h("input", { type: "file", accept: "audio/*,image/*,video/*" });
  const fileLabel = h("span", {}, "+ anexar áudio, imagem ou vídeo");
  fileIn.addEventListener("change", () => { fileLabel.textContent = fileIn.files[0] ? fileIn.files[0].name : "+ anexar áudio, imagem ou vídeo"; });
  const go = h("button", { class: "bx-btn", type: "submit" }, "Começar");
  const picker = mktPicker();  // conjuntos do catálogo: importados assim que a IA nasce
  const form = h("form", { class: "pm-start__box bx-stack-v" }, nameIn, box,
    h("div", { class: "bx-hstack" }, go, h("label", { class: "bx-file" }, fileIn, fileLabel), h("span", { class: "bx-small bx-muted" }, "Enter envia · Shift+Enter quebra linha")),
    picker.node);
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } });
  nameIn.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); box.focus(); } });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!box.value.trim() && !fileIn.files[0]) return;
    go.disabled = true;
    try {
      const fd = new FormData();
      fd.append("text", box.value.trim());
      if (nameIn.value.trim()) fd.append("name", nameIn.value.trim());
      if (fileIn.files[0]) fd.append("file", fileIn.files[0]);
      const r = await api("/os/ideas", { method: "POST", body: fd });
      const picks = picker.picks();
      if (picks.length) {
        const n = await mktImportPicks(r.idea_id, picks);
        if (n) toast(`${n} conjunto(s) do catálogo importando para a IA.`);
      }
      await post(`/os/pipelines/${r.idea_id}/run`, {});
      location.hash = `#/polimata/${r.idea_id}`;
    } catch (err) { toast(err.message, true); go.disabled = false; }
  });
  setTimeout(() => box.focus(), 30);
  const recent = S.pipelines.slice(0, 12);
  return [
    h("section", { class: "bx-deep pm-start" }, h("div", { class: "bx-wrap" },
      h("span", { class: "bx-badge" }, "POLÍMATA"),
      h("h1", { class: "bx-display bx-mt-5" }, "Qual IA vamos criar?"),
      h("p", { class: "bx-prose bx-mt-4" }, "O Polímata é a IA que cria IAs. Descreva a sua e acompanhe o time ao vivo: o Polímata escolhe o AI app de referência, o Engenheiro de LLM escreve a spec e roda os testes, o MLOps monta e publica, o QA prova qualidade e segurança. Cada IA criada é 100% proprietária: roda nos modelos próprios da Binary, sem API de terceiros. Nada vai ao ar sem a sua aprovação."),
      form)),
    section("bx-section",
      pagehead("Sessões", "Cada ideia é um pipeline. Abra para ver a conversa e a construção ao vivo."),
      recent.length
        ? h("div", { class: "bx-list" }, recent.map((p) => h("div", { class: "bx-item bx-item--click", onclick: () => (location.hash = `#/polimata/${p.id}`) },
          h("div", {}, h("div", { class: "bx-item__title" }, p.title), h("div", { class: "bx-item__sub" }, `${p.id} · ${p.blueprint || "sem app base"}`)),
          miniSteps(p), stateTag(p), h("span", { class: "bx-small" }, "Abrir →"))))
        : h("p", { class: "bx-muted" }, "Nenhuma sessão ainda. Comece pela ideia acima.")),
  ];
};

// ------------------------------------------------------------------ sessão
VIEWS.polimataSession = async (pid) => {
  if (PM.pid === pid && PM.root) { // re-render do console não derruba a sessão (nem a rolagem)
    const keep = ["chat", "termPre", "docSrc", "fileSrc"].map((k) => [PM.refs[k], PM.refs[k].scrollTop]);
    setTimeout(() => keep.forEach(([el, top]) => { el.scrollTop = el === PM.refs.chat ? el.scrollHeight : top; }), 0);
    pmHeader();
    return PM.root;
  }
  pmClose();
  const [p, live] = await Promise.all([api(`/os/pipelines/${pid}`), api(`/os/pipelines/${pid}/live`)]);
  Object.assign(PM, { pid, p, events: [], inheritedMark: false, newMark: false, next: live.next, running: live.running, tab: "build", docs: [], doc: null,
    files: [], file: null, nLog: 0, forja: null });
  PM.root = pmBuild();
  for (const e of live.events) pmApply(e, true);
  PM.running = live.running;
  pmAsks();
  pmHeader();
  pmTabs();
  pmForja();
  if (PM.files.length) pmFiles();
  PM.refs.chat.scrollTop = PM.refs.chat.scrollHeight;
  pmConnect();
  return PM.root;
};

function pmClose() {
  if (PM.ws) { PM.ws.onclose = null; PM.ws.close(); }
  Object.assign(PM, { ws: null, pid: null, root: null });
}

function pmBuild() {
  const r = PM.refs = {};
  r.title = h("h1", {});
  r.state = h("span", {});
  r.team = h("div", { class: "pm-team" }, PM_TEAM.map((id) => {
    const card = h("div", { class: "pm-agent", title: pmRole(id) },
      h("div", { class: "pm-agent__top" }, h("span", { class: "bx-dot" }), pmShort(id)),
      h("div", { class: "pm-agent__act" }, "aguardando"));
    r[`agent_${id}`] = card;
    return card;
  }));
  r.chat = h("div", { class: "pm-chat", "aria-live": "polite" });
  r.typing = h("div", { class: "pm-typing", hidden: true }, h("span", { class: "bx-dot" }), h("span", {}, "o time está trabalhando…"));
  r.input = h("textarea", { class: "bx-textarea", maxlength: 4000, placeholder: "Pergunte qualquer coisa ou peça um ajuste. O time não para: pergunta é respondida na hora, ajuste entra na próxima iteração." });
  r.send = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Enviar");
  const form = h("form", { class: "pm-compose" }, r.input, h("div", { class: "bx-hstack" }, r.send, h("span", { class: "bx-small bx-muted" }, "Enter envia · Shift+Enter quebra linha")));
  r.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = r.input.value.trim();
    if (!text) return;
    r.send.disabled = true;
    try {
      const out = await pmSend(text);
      r.input.value = "";
      if (out.iteration) location.hash = `#/polimata/${out.pipeline_id}`;
    } catch (err) { toast(err.message, true); }
    r.send.disabled = false;
  });

  // palco
  r.steps = h("div", { class: "pm-steps" });
  const tab = (id, label) => {
    const b = h("button", { class: "pm-tab", type: "button", role: "tab", "data-tab": id, onclick: () => { PM.tab = id; pmTabs(); } }, label);
    r[`tab_${id}`] = b;
    return b;
  };
  r.tabs = h("div", { class: "pm-tabs", role: "tablist" }, tab("build", "Construção"), tab("files", "Arquivos"), tab("proofs", "Provas"), tab("forja", "Forja"), tab("usar", "Usar e API"), tab("dados", "Dados"), tab("canais", "Integrações"), tab("log", "Atividade"));
  r.actions = h("div", { class: "bx-hstack" });
  const bar = h("div", { class: "pm-bar" }, r.tabs, h("span", { class: "pm-grow" }), r.actions);

  r.docList = h("div", { class: "pm-list", role: "tablist", "aria-label": "Artefatos" });
  r.docSrc = h("pre", { class: "pm-src" });
  r.docEmpty = h("div", { class: "pm-empty" }, "Os artefatos aparecem aqui conforme o time trabalha: spec, escolha do app base, plano, tarefas, logs dos testes e dos evals.");
  r.termPre = h("pre", {});
  r.termHead = h("span", {}, "terminal do sandbox");
  r.term = h("div", { class: "pm-term" }, h("div", { class: "pm-term__head" }, h("span", { class: "bx-dot" }), r.termHead), r.termPre);
  r.build = h("div", { class: "pm-pane pm-build" }, h("div", { class: "pm-doc" }, r.docList, r.docEmpty, r.docSrc), r.term);
  r.fileList = h("div", { class: "pm-list", role: "tablist", "aria-label": "Arquivos" });
  r.fileSrc = h("pre", { class: "pm-src" });
  r.fileEmpty = h("div", { class: "pm-empty" }, "Os arquivos do projeto aparecem quando o MLOps monta o workspace a partir do app base.");
  r.files = h("div", { class: "pm-pane" }, r.fileList, r.fileEmpty, r.fileSrc);
  r.proofs = h("div", { class: "pm-pane pm-scroll" });
  r.log = h("div", { class: "pm-pane pm-scroll" });
  r.forja = h("div", { class: "pm-pane pm-scroll" });
  r.usar = h("div", { class: "pm-pane pm-scroll" });
  r.dados = h("div", { class: "pm-pane pm-scroll" });
  r.canais = h("div", { class: "pm-pane pm-scroll" });
  const stage = h("div", { class: "pm-stage" }, r.steps, bar, h("div", { class: "pm-body" }, r.build, r.files, r.proofs, r.forja, r.usar, r.dados, r.canais, r.log));

  const side = h("div", { class: "pm-side" },
    h("div", { class: "pm-head" }, r.title, h("span", { class: "bx-hstack" }, r.iaLink = h("a", { class: "bx-btn bx-btn--sm", href: "#", hidden: true }, "Página da IA no ar"), h("a", { class: "bx-small bx-link", href: "#/polimata" }, "← sessões"))),
    h("div", { class: "bx-hstack" }, r.state, h("span", { class: "bx-small bx-muted" }, PM.pid),
      h("a", { class: "bx-small bx-link", href: `#/pipelines/${PM.pid}` }, "evidências")),
    r.team, r.chat, r.typing, form);
  return h("div", { class: "pm-wrap" }, h("div", { class: "pm-ws" }, side, stage));
}

// ------------------------------------------------------------------ desenho
function pmHeader() {
  const r = PM.refs, p = PM.p;
  if (!r.title) return;
  r.title.textContent = p.title;
  const was = S.factory && S.factory.running;
  if (S.factory) S.factory.running = PM.running ? [PM.pid] : []; // estado ao vivo desta sessão
  r.state.replaceChildren(stateTag(p));
  if (S.factory) S.factory.running = was;
  r.steps.replaceChildren(stepper(p));
  if (r.iaLink) { r.iaLink.hidden = p.stage !== "MONITOR"; r.iaLink.href = `#/ia/${p.id}`; }
  r.typing.hidden = !(PM.running || PM.thinking);
  // aprovar/rejeitar ficam na conversa; a barra guarda executar, rollback e interromper
  r.actions.replaceChildren(...pipelineActions(p).filter((b) => !/^(Aprovar|Rejeitar)/.test(b.textContent)));
}

function pmTabs() {
  const r = PM.refs;
  for (const id of ["build", "files", "proofs", "forja", "usar", "dados", "canais", "log"]) {
    r[`tab_${id}`].setAttribute("aria-selected", String(PM.tab === id));
    r[id].classList.toggle("pm-pane--on", PM.tab === id);
  }
  if (typeof pmAiShow === "function") {
    if (!["usar", "dados", "canais"].includes(PM.tab)) PMAI.shown = null;
    else if (PMAI.shown !== `${PM.pid}:${PM.tab}`) pmAiShow(PM.tab);
  }
  r.tab_files.replaceChildren("Arquivos", PM.files.length ? h("b", {}, String(PM.files.length)) : "");
  const proofs = PM.events.filter((e) => e.type === "report");
  r.tab_proofs.replaceChildren("Provas", proofs.length ? h("b", {}, `${proofs.filter((x) => x.passed).length}/${proofs.length}`) : "");
  const f = PM.forja;
  r.tab_forja.replaceChildren("Forja", f ? h("b", {}, f.status === "succeeded" ? "✓" : f.status === "failed" ? "✕" : "…") : "");
}

// ------------------------------------------------------------------ Forja: ensinar a IA própria
const FORJA_STAGES = [["dados", "Dados", "exemplos e perguntas, sem dados pessoais"], ["destilar", "Destilar", "o professor obliterado responde"],
  ["ambiente", "Ambiente", "treino em CPU"], ["ensinar", "Ensinar", "LoRA no aluno"], ["provar", "Provar", "antes × depois"],
  ["registrar", "Registrar", "GGUF próprio no motor"]];

function pmForjaApply(e) {
  const f = PM.forja && PM.forja.job === e.job ? PM.forja : (PM.forja = { job: e.job, stages: {}, status: "running" });
  if (e.state) f.stages[e.stage] = e.state;
  f.stage = e.stage;
  if (e.done != null) f.distill = `${e.done}/${e.total}`;
  if (e.step != null) f.train = { step: e.step, steps: e.steps, loss: e.loss };
  if (e.state === "erro") { f.status = "failed"; f.note = e.note; }
  if (e.stage === "registrar" && e.state === "feito") f.status = "succeeded";
  const label = { dados: "Forja · dados", destilar: `Forja · destilando ${f.distill || ""}`, ambiente: "Forja · ambiente",
    ensinar: f.train ? `Forja · passo ${f.train.step}/${f.train.steps}` : "Forja · ensinando", provar: "Forja · provas", registrar: "Forja · registro" }[e.stage];
  pmAgent({ role: e.role, state: e.state === "trabalhando" ? "working" : e.state === "erro" ? "error" : "done", action: label });
}

async function pmForjaStart(btn) {
  btn.disabled = true;
  try {
    await post("/os/forja/jobs", { pipeline_id: PM.pid });
    PM.tab = "forja"; pmTabs();
  } catch (err) { toast(err.message, true); }
  btn.disabled = false;
}

async function pmForja() {
  const r = PM.refs, f = PM.forja;
  const start = h("button", { class: "bx-btn bx-btn--sm", type: "button" }, f && f.status === "running" ? "Ensinando…" : "Ensinar esta IA na Forja");
  start.disabled = !!(f && f.status === "running");
  start.onclick = () => pmForjaStart(start);
  const intro = h("p", { class: "bx-small bx-muted" }, "A Forja transforma esta IA em um modelo próprio: o professor (modelo obliterado da Binary) destila o tema em exemplos, um aluno pequeno aprende com LoRA na CPU, as provas comparam antes e depois e, se melhorar, o GGUF entra no motor do nó.");
  const rail = h("div", { class: "pm-forja" }, ...FORJA_STAGES.map(([id, t, d]) => {
    const st = (f && f.stages[id]) || "pendente";
    const cls = st === "feito" ? "bx-step--done" : st === "trabalhando" ? "bx-step--now" : st === "erro" ? "bx-step--bad" : "";
    let extra = d;
    if (id === "destilar" && f && f.distill) extra = `${f.distill} respostas`;
    if (id === "ensinar" && f && f.train) extra = `passo ${f.train.step}/${f.train.steps} · perda ${fmt(f.train.loss, 3)}`;
    return h("div", { class: `pm-forja__st ${cls}` }, h("b", {}, t), h("span", { class: "bx-small bx-muted" }, extra));
  }));
  const kids = [h("div", { class: "bx-hstack" }, start), intro, rail];
  if (f && f.job) {
    try {
      const j = await api(`/os/forja/jobs/${f.job}`);
      Object.assign(f, { status: j.status });
      if (j.metrics && j.metrics.after != null) kids.push(h("div", { class: "pm-forja__m" },
        h("div", {}, h("div", { class: "bx-numbers__n" }, fmt(j.metrics.before, 3)), h("span", { class: "bx-small bx-muted" }, "ROUGE-L antes")),
        h("div", {}, h("div", { class: "bx-numbers__n" }, fmt(j.metrics.after, 3)), h("span", { class: "bx-small bx-muted" }, "ROUGE-L depois")),
        h("div", {}, h("div", { class: "bx-numbers__n" }, `${j.metrics.gain >= 0 ? "+" : ""}${fmt(j.metrics.gain, 3)}`), h("span", { class: "bx-small bx-muted" }, "ganho"))));
      if (j.model) kids.push(h("p", { class: "bx-prose" }, `IA registrada: `, h("b", {}, j.model.id),
        j.model.sha256 ? ` · GGUF ${fmt(j.model.size / 1048576, 0)} MB · sha256 ${j.model.sha256.slice(0, 12)}…` : ` · ${j.model.note || ""}`));
      if (j.model && j.data && j.data.claim_code) kids.push(h("div", { class: "pm-claim" },
        h("div", { class: "bx-eyebrow" }, "Código de posse"),
        h("code", { class: "pm-claim__code" }, j.data.claim_code),
        h("p", { class: "bx-small bx-muted" }, "Cole em Abliterated → Console → Minhas IAs para ser o dono desta IA: ela fica só nas suas chaves até você publicar na Comunidade, e cada uso por outra pessoa credita a sua parte da receita.")));
      if (j.status === "failed") kids.push(h("p", { class: "bx-prose pm-proof__bad" }, j.message));
      for (const row of (j.eval_after || []).slice(0, 3)) kids.push(h("div", { class: "pm-proof" }, h("span", {}, "›"), h("b", {}, row.prompt),
        h("span", { class: "bx-small bx-muted" }, row.output), h("span", { class: "bx-tag" }, `ROUGE-L ${fmt(row.rouge_l, 2)}`)));
    } catch (err) { /* Forja não conectada neste servidor */ }
  }
  r.forja.replaceChildren(...kids);
  pmTabs();
}

async function pmSend(text, intent = "auto") {
  const out = await post(`/os/pipelines/${PM.pid}/messages`, { text, intent });
  if (out.iteration) toast("Nova iteração aberta, com tudo que já foi construído.");
  else if (out.intent === "change") toast(`Ajuste na fila (${out.queued}). O time não parou.`);
  return out;
}

function pmMsg(e) {
  const who = e.role === "user" ? `Você${e.by ? ` · ${e.by}` : ""}` : (e.answer ? "Polímata · resposta" : "Polímata");
  const kids = [h("div", { class: "pm-msg__who" }, who), e.text];
  if (e.role === "user" && e.intent && !e.inherited_from) {
    const other = e.intent === "question" ? "change" : "question";
    kids.push(h("div", { class: "pm-msg__intent bx-small" },
      h("span", { class: "bx-tag" }, e.intent === "question" ? "pergunta" : "ajuste"),
      e.intent === "question" ? h("button", { class: "bx-link bx-small", type: "button", onclick: async (ev) => {
        ev.target.disabled = true;
        try { const out = await pmSend(e.text, other); if (out.iteration) location.hash = `#/polimata/${out.pipeline_id}`; }
        catch (err) { toast(err.message, true); ev.target.disabled = false; }
      } }, "era um ajuste? aplicar") : null));
  }
  if (e.attachment) kids.push(h("div", { class: "bx-small" }, `anexo: ${e.attachment}`));
  const box = h("div", { class: `pm-msg pm-msg--${e.role === "user" ? "user" : "polimata"}${e.answer ? " pm-msg--answer" : ""}${e.ok === false ? " pm-msg--bad" : ""}` }, ...kids);
  if (e.ask) box.append(h("div", { class: "pm-ask" }));
  if (e.next_pipeline) box.append(h("div", { class: "bx-hstack" }, h("a", { class: "bx-link bx-small", href: `#/polimata/${e.next_pipeline}` }, "Abrir a iteração →")));
  return box;
}

// botões de decisão só na última pergunta ainda pendente
function pmAsks() {
  const pend = (PM.p.approvals || []).filter((a) => a.status === "pending");
  const asks = [...PM.refs.chat.querySelectorAll(".pm-ask")];
  asks.forEach((el) => { el.replaceChildren(); el.className = "pm-ask"; el.hidden = true; });
  const last = asks[asks.length - 1];
  if (!last || !pend.length || PM.running) return;
  const a = pend[0];
  const what = a.kind === "deploy_live" ? "publicar" : "continuar";
  last.className = "pm-ask bx-hstack";
  last.hidden = false;
  last.append(
    actionBtn(a.kind === "deploy_live" ? "Aprovar e publicar" : "Aprovar e continuar", "", async () => {
      await post(`/os/pipelines/${PM.pid}/approve`, { approval_id: a.id });
      await post(`/os/pipelines/${PM.pid}/run`, {});
    }),
    actionBtn("Rejeitar", "bx-btn--ghost", () => post(`/os/pipelines/${PM.pid}/reject`, { approval_id: a.id, reason: `não ${what} (Polímata)` })));
}

function pmAgent(e) {
  const card = PM.refs[`agent_${e.role}`];
  if (!card) return;
  card.className = `pm-agent pm-agent--${e.state}`;
  card.querySelector(".pm-agent__act").textContent = e.action || e.state;
}

function pmEvRow(e) {
  let who = pmShort(e.role || "polimata"), text;
  switch (e.type) {
    case "message": who = e.role === "user" ? "Você" : "Polímata"; text = e.text; break;
    case "step": text = `${e.state === "working" ? "▸" : e.state === "error" ? "✕" : "✓"} ${e.action}`; break;
    case "artifact": text = `produziu ${e.name} (${fmt(e.size)} B · ${e.sha256.slice(0, 10)}…)`; break;
    case "report": text = `${e.passed ? "✓" : "✕"} prova ${e.name} (${e.kind})`; break;
    case "files": text = `workspace com ${e.files.length} arquivos`; break;
    case "run_started": text = "time em ação"; break;
    case "forja": if (!e.state || e.state === "trabalhando" && (e.done != null || e.step != null)) return null; text = `Forja · ${e.stage}: ${e.state}${e.note ? ` (${e.note})` : ""}`; break;
    case "run_done": text = `pausa em ${STAGE_PT[e.stage] || e.stage}`; break;
    default: return null;
  }
  return h("div", { class: "pm-ev" }, h("span", { class: "pm-ev__t" }, pmTime(e.ts)), h("span", { class: "pm-ev__who" }, who), h("span", {}, text));
}

function pmDocs() {
  const r = PM.refs;
  r.docEmpty.hidden = !!PM.docs.length;
  r.docSrc.hidden = !PM.docs.length;
  r.docList.hidden = !PM.docs.length;
  r.docList.replaceChildren(...PM.docs.map((d, i) => h("button", {
    class: `pm-li${d.fresh ? " pm-li--new" : ""}`, type: "button", role: "tab", "aria-selected": String(i === PM.doc),
    onclick: () => { PM.doc = i; pmDocs(); } }, d.name, h("small", {}, pmShort(d.role)))));
  PM.docs.forEach((d) => { d.fresh = false; });
  const d = PM.docs[PM.doc];
  let text = d ? (d.preview ?? `${d.name}: ${fmt(d.size)} B (binário; veja em evidências)`) : "";
  if (d && d.preview && d.media_type === "application/json") {
    try { text = JSON.stringify(JSON.parse(d.preview), null, 2); } catch (_) { /* mostra como veio */ }
  }
  r.docSrc.textContent = text;
}

async function pmFiles() {
  const r = PM.refs;
  r.fileEmpty.hidden = !!PM.files.length;
  r.fileList.hidden = r.fileSrc.hidden = !PM.files.length;
  if (!PM.files.length) return;
  if (!PM.file) PM.file = (PM.files.find((f) => /app\/main\.py$/.test(f.path)) || PM.files[0]).path;
  r.fileList.replaceChildren(...PM.files.map((f) => h("button", {
    class: "pm-li", type: "button", role: "tab", "aria-selected": String(f.path === PM.file), title: f.path,
    onclick: () => { PM.file = f.path; pmFiles(); } }, f.path)));
  try { r.fileSrc.textContent = (await api(`/os/pipelines/${PM.pid}/files/${PM.file.split("/").map(encodeURIComponent).join("/")}`)).text; }
  catch (err) { r.fileSrc.textContent = err.message; }
}

function pmProof(e) {
  const m = e.metrics || {};
  const info = Object.entries(m).slice(0, 4).map(([k, v]) => `${k} ${typeof v === "number" ? fmt(v, v % 1 ? 2 : 0) : v}`).join(" · ");
  return h("div", { class: "pm-proof" }, h("span", { class: e.passed ? "pm-proof__ok" : "pm-proof__bad" }, e.passed ? "✓" : "✕"),
    h("b", {}, e.name), h("span", { class: "bx-small bx-muted" }, info), h("span", { class: "bx-tag" }, `${e.kind} · ${pmShort(e.role)}`));
}

function pmTerm(e) {
  const r = PM.refs;
  if (PM.nLog > 1500) r.termPre.firstChild && r.termPre.firstChild.remove();
  PM.nLog++;
  const span = h("span", { class: e.stream === "cmd" ? "cmd" : e.stream === "stderr" ? "err" : "" }, `${e.line}\n`);
  const stick = r.termPre.scrollTop + r.termPre.clientHeight >= r.termPre.scrollHeight - 30;
  r.termPre.append(span);
  r.termHead.textContent = `terminal do sandbox · ${pmShort(e.role)}`;
  if (stick) r.termPre.scrollTop = r.termPre.scrollHeight;
}

// aplica um evento do diário (replay=true ao abrir a tela)
function pmApply(e, replay) {
  const r = PM.refs;
  PM.events.push(e);
  const row = pmEvRow(e);
  if (row) r.log.prepend(row);
  switch (e.type) {
    case "message":
      if (e.inherited_from && !PM.inheritedMark) { // a conversa que veio da iteração anterior
        PM.inheritedMark = true;
        r.chat.append(h("div", { class: "pm-divider bx-small bx-muted" }, h("a", { class: "bx-link", href: `#/polimata/${e.inherited_from}` }, "conversa da iteração anterior")));
      } else if (!e.inherited_from && PM.inheritedMark && !PM.newMark) {
        PM.newMark = true;
        r.chat.append(h("div", { class: "pm-divider bx-small bx-muted" }, "nesta iteração"));
      }
      r.chat.append(pmMsg(e));
      pmAsks();
      if (!replay) r.chat.scrollTop = r.chat.scrollHeight;
      break;
    case "step":
      pmAgent(e);
      if (e.state === "working") { r.term.classList.add("pm-term--on"); }
      break;
    case "artifact":
      PM.docs.push({ ...e, fresh: !replay });
      PM.doc = PM.docs.length - 1;
      pmDocs();
      break;
    case "report":
      r.proofs.append(pmProof(e));
      pmTabs();
      break;
    case "files":
      PM.files = e.files;
      if (!replay) pmFiles();
      pmTabs();
      break;
    case "log":
      pmTerm(e);
      break;
    case "thinking":
      PM.thinking = !!e.on && !replay;
      r.typing.querySelector("span:last-child").textContent = PM.thinking ? "o Polímata está respondendo…" : "o time está trabalhando…";
      r.typing.hidden = !(PM.running || PM.thinking);
      break;
    case "run_started":
      PM.running = true;
      PM_TEAM.forEach((id) => pmAgent({ role: id, state: "idle", action: "aguardando" }));
      break;
    case "forja":
      pmForjaApply(e);
      if (!replay) { clearTimeout(pmForja.t); pmForja.t = setTimeout(pmForja, 400); }
      break;
    case "run_done":
      PM.running = false;
      r.term.classList.remove("pm-term--on");
      if (!replay) pmRefresh();
      break;
    default:
  }
  if (!replay) pmHeader();
}

// ------------------------------------------------------------------ ao vivo
async function pmRefresh() {
  const pid = PM.pid;
  const p = await api(`/os/pipelines/${pid}`);
  if (PM.pid !== pid) return;
  PM.p = p;
  pmHeader(); pmAsks();
  PM.refs.chat.scrollTop = PM.refs.chat.scrollHeight;
}

function pmConnect() {
  const pid = PM.pid;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/os/stream/${pid}?key=${encodeURIComponent(KEY)}`);
  PM.ws = ws;
  ws.onopen = () => pmRefresh(); // o que mudou entre carregar a tela e conectar
  ws.onmessage = (m) => {
    if (PM.pid !== pid) return;
    const e = JSON.parse(m.data);
    if (e.event === "live") return pmApply(e, false);
    if (e.pipeline) { PM.p = { ...PM.p, ...e.pipeline }; }
    clearTimeout(pmConnect.t);
    pmConnect.t = setTimeout(pmRefresh, 200); // transições e aprovações: recarrega o estado do pipeline
  };
  ws.onclose = () => setTimeout(() => {
    if (PM.pid !== pid || PM.ws !== ws) return;
    PM.root = null; PM.pid = null; render(); // recarrega o diário inteiro e reconecta
  }, 2000);
}

// ------------------------------------------------------------------ rotas
ROUTES.unshift([/^#\/polimata\/(pl_[a-f0-9]+)$/, "polimataSession", "#/polimata"], [/^#\/polimata$/, "polimata", "#/polimata"]);
window.addEventListener("hashchange", () => { if (!location.hash.startsWith("#/polimata/")) pmClose(); });
