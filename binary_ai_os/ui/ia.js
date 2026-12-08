"use strict";
// Página da IA no ar: a solução inteira num lugar só. Entregáveis, status, endpoints, documentação,
// chaves, conversa com a IA, conversa para melhorar a IA (abre iteração sem parar nada), dados e canais.

const IA = { pid: null, latest: null, root: null, file: null };

function iaSection(title, sub, ...kids) {
  return h("div", { class: "ia-block" }, h("div", { class: "ia-block__head" }, h("h2", { class: "bx-h3" }, title),
    sub ? h("p", { class: "bx-small bx-muted" }, sub) : null), ...kids);
}

async function iaSlot(render) {
  // monta um painel de polimata_ai.js num slot próprio, recarregando só ele
  const slot = h("div", { class: "ia-slot" }, h("div", { class: "pm-empty" }, "carregando…"));
  const draw = async () => {
    try {
      PMAI.v = await api(`/os/ai/${IA.pid}`);
      if (PMAI.root !== PMAI.v.root) { PMAI.root = PMAI.v.root; PMAI.chat = []; PMAI.newKey = null; }
      PMAI.pid = IA.pid;
      PMAI.reload = () => IA.reloadAll();
      slot.replaceChildren(...render(PMAI.v));
    } catch (err) { slot.replaceChildren(h("div", { class: "pm-empty" }, err.message)); }
  };
  await draw();
  return slot;
}

function iaDeliverables(files, ev, v) {
  const reports = ev.flatMap((e) => [...e.test_reports, ...e.eval_reports]);
  const ok = reports.filter((r) => r.passed).length;
  const groups = {};
  for (const f of files) (groups[f.path.includes("/") ? f.path.split("/")[0] : "raiz do projeto"] ||= []).push(f);
  const fileBox = h("pre", { class: "pm-src ia-src" }, "Escolha um arquivo para ver.");
  let buttons = [];
  const mark = (path) => buttons.forEach((b) => b.setAttribute("aria-selected", String(b.dataset.path === path)));
  const open = async (path) => {
    IA.file = path; mark(path);  // lembra a escolha: sobrevive a reload e re-render
    try { fileBox.textContent = (await api(`/os/pipelines/${IA.latest}/files/${path.split("/").map(encodeURIComponent).join("/")}`)).text; }
    catch (err) { fileBox.textContent = err.message; }
  };
  const list = h("div", { class: "ia-files" }, Object.entries(groups).map(([g, fs]) => h("details", { open: fs.length < 8 || fs.some((f) => f.path === IA.file) },
    h("summary", {}, `${g} `, h("span", { class: "bx-small bx-muted" }, `${fs.length}`)),
    fs.map((f) => {
      const b = h("button", { class: "pm-li", type: "button", "data-path": f.path, onclick: () => open(f.path) }, f.path);
      buttons.push(b);
      return b;
    }))));
  if (IA.file && files.some((f) => f.path === IA.file)) open(IA.file);  // reabre o último arquivo escolhido
  return iaSection("Entregáveis", "O que o time construiu e provou nesta versão.",
    h("div", { class: "pm-stgrid" },
      h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Arquivos"), h("b", {}, fmt(files.length))),
      h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Provas"), h("b", {}, `${ok}/${reports.length} verdes`)),
      h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Versão"), h("b", {}, `iteração ${v.chain.length}`)),
      h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Evidências assinadas"), h("b", {}, fmt(ev.length)))),
    reports.length ? h("div", { class: "bx-tags" }, reports.map((r) => h("span", { class: `bx-tag ${r.passed ? "bx-tag--ok" : "bx-tag--bad"}` }, `${r.passed ? "✓" : "✗"} ${r.name}`))) : null,
    files.length ? h("div", { class: "ia-split" }, list, fileBox) : h("p", { class: "bx-small bx-muted" }, "Nenhum arquivo nesta versão."));
}

function iaImprove(events) {
  const msgs = events.filter((e) => e.type === "message").slice(-12);
  const log = h("div", { class: "pm-aichat" }, msgs.length ? msgs.map((e) => h("div", { class: `pm-msg pm-msg--${e.role === "user" ? "user" : "polimata"}` },
    h("div", { class: "pm-msg__who" }, e.role === "user" ? "Você" : "Polímata"), e.text)) : [h("div", { class: "pm-empty" }, "Peça melhorias: o Polímata abre uma nova iteração com tudo que já existe, prova de novo e pede sua aprovação antes de trocar a versão no ar.")]);
  const box = h("textarea", { class: "bx-textarea", rows: 2, maxlength: 4000, placeholder: "Ex.: adicione um endpoint que resume os dados da semana" });
  const send = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Pedir melhoria");
  const form = h("form", { class: "pm-compose" }, box, h("div", { class: "bx-hstack" }, send,
    h("a", { class: "bx-link bx-small", href: `#/polimata/${IA.latest}` }, "acompanhar o time ao vivo →"),
    h("span", { class: "bx-small bx-muted" }, "Enter envia · Shift+Enter quebra linha")));
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); } });
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = box.value.trim();
    if (!text) return;
    send.disabled = true;
    log.append(h("div", { class: "pm-msg pm-msg--user" }, h("div", { class: "pm-msg__who" }, "Você"), text));
    box.value = "";
    try {
      const out = await post(`/os/pipelines/${IA.latest}/messages`, { text, intent: "auto" });
      const note = out.iteration ? "Iteração aberta com tudo que já foi construído. A versão atual continua no ar até você aprovar a nova."
        : out.intent === "question" ? "Pergunta recebida: a resposta aparece aqui em instantes."
          : `Ajuste na fila (${out.queued}): entra quando o ciclo atual terminar.`;
      log.append(h("div", { class: "pm-msg pm-msg--polimata" }, h("div", { class: "pm-msg__who" }, "Polímata"), note,
        out.iteration ? h("div", {}, h("a", { class: "bx-link bx-small", href: `#/polimata/${out.pipeline_id}` }, "acompanhar a iteração →")) : null));
      if (out.intent === "question") setTimeout(async () => {
        const live = await api(`/os/pipelines/${IA.latest}/live`).catch(() => null);
        const ans = live && live.events.filter((x) => x.type === "message" && x.answer).pop();
        if (ans) log.append(h("div", { class: "pm-msg pm-msg--polimata" }, h("div", { class: "pm-msg__who" }, "Polímata · resposta"), ans.text));
      }, 6000);
    } catch (err) { toast(err.message, true); }
    send.disabled = false;
    log.scrollTop = log.scrollHeight;
  });
  return iaSection("Melhorar a IA", "Converse com o Polímata sobre esta IA. Pergunta é respondida na hora; ajuste vira uma nova versão.", log, form);
}

const CMP_DOMAINS = [
  ["Finanças", /finan|banc|cont[aá]bil|fiscal|imposto|investim|cr[eé]dito|pagament|cobran|fatur|or[çc]ament/i],
  ["Jurídico", /jur[ií]dic|\blegal\b|contrat|\blei\b|processo|advog|complianc|regulat|tribut/i],
  ["Saúde", /sa[uú]de|m[eé]dic|cl[ií]nic|paciente|hospital|diagn[oó]st|farmac|enfermag/i],
  ["Engenharia", /engenh|c[oó]digo|software|program|devops|sensor|\biot\b|hardware|arduino|raspberry|rob[oó]|\bapi\b|servidor/i],
  ["Economia", /economi|macro|\bpib\b|infla[çc]|commodit/i],
  ["Estratégia", /estrat[eé]g|opera[çc]|gest[aã]o|neg[oó]ci|planejament|produtiv|marketing|vendas|atend/i],
];
const cmpDomain = (text) => { const t = (text || "").toLowerCase(); for (const [l, re] of CMP_DOMAINS) if (re.test(t)) return l; return null; };

function iaCompare(p, v, ev) {
  // Comparativo honesto: o mercado é generalista (índice da Artificial Analysis); a IA é provada na própria tarefa.
  const taskText = [p.idea && p.idea.text, p.title].filter(Boolean).join(" ");
  const label = cmpDomain(taskText);
  const slot = h("div", { class: "ia-slot" }, h("div", { class: "pm-empty" }, "carregando comparativo…"));
  (async () => {
    let b;
    try { b = await api("/public/benchmarks"); }
    catch (_) { slot.replaceChildren(h("p", { class: "bx-small bx-muted" }, "Comparativo indisponível: os dados de mercado ainda não foram carregados (o admin cadastra a chave da Artificial Analysis em Pagamentos e comparativo).")); return; }
    const metric = label && (b.domains || []).includes(label) ? label : null;  // senão, inteligência geral
    const val = (m) => (metric ? (m.domains || {})[metric] : m.intelligence);
    const seen = new Set(), top = [];
    for (const m of (b.market || []).filter((m) => val(m) != null).sort((a, c) => val(c) - val(a))) {
      const fam = (m.name || "").replace(/\s*\(.*?\)\s*$/, "").toLowerCase();
      if (seen.has(fam)) continue;
      seen.add(fam); top.push(m);
      if (top.length >= 6) break;
    }
    const reports = ev.flatMap((e) => [...e.test_reports, ...e.eval_reports]);
    const okN = reports.filter((r) => r.passed).length;
    const evalPct = reports.length ? Math.round((100 * okN) / reports.length) : null;
    const mm = v.status && v.status.model;
    const max = Math.max(1, ...top.map(val));
    const scope = metric ? `capacidade geral em ${metric}` : "inteligência geral";
    slot.replaceChildren(
      h("p", { class: "bx-small bx-muted" },
        `O mercado são modelos generalistas, medidos pela Artificial Analysis (${scope}, índice 0–100). `
        + "Sua IA foi feita e provada para uma tarefa só — a régua não é a mesma, por isso mostramos lado a lado, não numa barra só."),
      h("div", { class: "ia-cmp" },
        h("div", {},
          h("h3", { class: "bx-h3" }, "Mercado generalista"),
          top.length ? top.map((m) => bar(`${m.name}${m.creator ? " · " + m.creator : ""}`, val(m), max,
            [m.tps ? `${fmt(m.tps)} tok/s` : null, m.price_out != null ? `US$ ${fmt(m.price_out, 2)}/1M saída` : null].filter(Boolean).join(" · ") || null,
            { soft: true, right: fmt(val(m), 1) }))
            : h("p", { class: "bx-small bx-muted" }, "Sem dados de mercado para este foco ainda.")),
        h("div", {},
          h("h3", { class: "bx-h3" }, "Sua IA, na tarefa dela"),
          h("div", { class: "pm-stgrid" },
            h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Prova na tarefa"), h("b", {}, evalPct != null ? `${evalPct}% verdes` : "sem provas ainda")),
            h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Foco"), h("b", {}, metric || "tarefa específica")),
            h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Onde roda"), h("b", {}, "sua infra (Binary)")),
            h("div", { class: "pm-stcell" }, h("div", { class: "bx-small bx-muted" }, "Modelo"), h("b", {}, mm ? "próprio (Forja)" : "modelo da Binary"))),
          mm && mm.metrics && Object.keys(mm.metrics).length
            ? h("div", { class: "bx-tags" }, Object.entries(mm.metrics).map(([k, x]) => h("span", { class: "bx-tag" }, `${k}: ${typeof x === "number" ? fmt(x, 2) : x}`)))
            : null,
          h("p", { class: "bx-small bx-muted" },
            "Generalistas acertam um pouco de tudo e você paga por token a terceiros. Sua IA é afinada e provada só no que você pediu, e roda na sua infraestrutura."))),
      h("p", { class: "bx-small bx-muted" },
        b.fetched_at ? `Dados de mercado: Artificial Analysis — atualizado em ${when(new Date(b.fetched_at * 1000).toISOString())}.` : "Dados de mercado: Artificial Analysis."));
  })();
  return iaSection("Comparativo", "A tarefa para a qual esta IA foi criada, lado a lado com os modelos de mercado.", slot);
}

// ---------------------------------------------------------------- provas de mercado
// Os mesmos testes públicos usados para medir outras IAs, rodados nesta IA: mesmas perguntas e mesma correção
// para a IA e para os modelos de referência. Refazer usa as mesmas perguntas (recomparar); novo sorteio troca.
let IA_MARKET = null;
const iaMarket = () => (IA_MARKET ||= api("/public/benchmarks").catch(() => ({ market: [] })));
const BENCH_RUNNING = ["na fila", "baixando perguntas", "rodando"];
const pctTxt = (r) => `${fmt(r.score, 1)}%`;

function iaBenchSuite(sx, market) {
  const ia = sx.results.find((r) => r.who === "ia");
  const ours = sx.results.map((r) => ({ label: r.who === "ia" ? `Sua IA${r.model ? ` · responde com ${r.model}` : ""}` : `${r.model} · referência no motor`,
    score: r.score, note: `${r.correct}/${r.n} certas · margem 95%: ${fmt(r.ci[0], 1)}–${fmt(r.ci[1], 1)}%${r.errors ? ` · ${r.errors} sem resposta` : ""}${r.ms_avg >= 100 ? ` · ${fmt(r.ms_avg / 1000, 1)} s/pergunta` : ""}`,
    mine: r.who === "ia" }));
  const seen = new Set(), mkt = [];
  if (sx.aa_key) for (const m of (market.market || []).filter((m) => m.evals && m.evals[sx.aa_key] != null).sort((a, c) => c.evals[sx.aa_key] - a.evals[sx.aa_key])) {
    const fam = (m.name || "").replace(/\s*\(.*?\)\s*$/, "").toLowerCase();
    if (seen.has(fam)) continue;
    seen.add(fam); mkt.push(m);
    if (mkt.length >= 5) break;
  }
  const subset = sx.subset ? ` · recorte: ${sx.subset.join(", ")}` : "";
  return h("div", { class: "ia-bench__suite" },
    h("div", { class: "bx-hstack" }, h("h3", { class: "bx-h3" }, sx.name),
      h("span", { class: "bx-small bx-muted" }, `${ia ? ia.n : 0} perguntas · ${sx.lang}${subset} · chute: ${fmt(sx.chance, 1)}%`),
      h("a", { class: "bx-link bx-small", href: sx.source.url, target: "_blank", rel: "noopener" }, `${sx.source.ref} (${sx.source.license})`)),
    ours.sort((a, b) => b.score - a.score).map((o) => h("div", { class: o.mine ? "ia-bench__mine" : "" },
      bar(o.label, o.score, 100, o.note, { soft: !o.mine, right: `${fmt(o.score, 1)}%` }))),
    mkt.length ? h("details", { class: "ia-bench__mkt" },
      h("summary", { class: "bx-small" }, `Mercado nesta prova (Artificial Analysis, ${mkt.length} modelos)`),
      h("p", { class: "bx-small bx-muted" }, "Nota publicada pela AA na prova inteira; a nossa é numa amostra sorteada (veja a margem). Serve de referência, não de placar exato."),
      mkt.map((m) => bar(`${m.name}${m.creator ? " · " + m.creator : ""}`, m.evals[sx.aa_key], 100, null, { soft: true, right: `${fmt(m.evals[sx.aa_key], 1)}%` })))
      : null,
    ia && ia.wrong && ia.wrong.length ? h("details", {}, h("summary", { class: "bx-small" }, `Questões que a IA errou (${ia.wrong.length})`),
      h("p", { class: "bx-small bx-muted" }, ia.wrong.map((w) => `${w.id}: certa ${w.expected}, respondeu ${w.got || "—"}`).join(" · "))) : null);
}

function iaBenchHistory(runs) {
  const done = runs.filter((r) => r.state === "pronto");
  if (done.length < 1) return null;
  const ids = [...new Set(done.flatMap((r) => r.suites.map((x) => x.id)))];
  const names = Object.fromEntries(done.flatMap((r) => r.suites.map((x) => [x.id, x.name])));
  const iaScore = (r, id) => { const x = r.suites.find((y) => y.id === id); const ia = x && x.results.find((z) => z.who === "ia"); return ia ? ia.score : null; };
  const rows = done.map((r, i) => {
    const prev = done[i + 1];
    return h("tr", {}, h("td", {}, when(new Date(r.started_at * 1000).toISOString())), h("td", {}, `iteração ${r.version}`),
      h("td", {}, r.trigger), ...ids.map((id) => {
        const v = iaScore(r, id), pv = prev ? iaScore(prev, id) : null;
        const d = v != null && pv != null ? v - pv : null;
        return h("td", { class: "pm-num" }, v == null ? "—" : `${fmt(v, 1)}%`,
          d ? h("span", { class: `bx-small ${d > 0 ? "ia-up" : "ia-down"}` }, ` ${d > 0 ? "+" : ""}${fmt(d, 1)}`) : null);
      }));
  });
  return h("details", { open: done.length > 1 }, h("summary", { class: "bx-small" }, `Histórico (${done.length} rodada${done.length > 1 ? "s" : ""})`),
    h("table", { class: "pm-table" }, h("thead", {}, h("tr", {}, h("th", {}, "quando"), h("th", {}, "versão"), h("th", {}, "motivo"),
      ...ids.map((id) => h("th", { class: "pm-num" }, `Sua IA · ${names[id]}`)))), h("tbody", {}, rows)));
}

function iaBench(pid) {
  const slot = h("div", { class: "ia-slot" }, h("div", { class: "pm-empty" }, "carregando provas…"));
  let timer = null;
  const draw = async () => {
    clearTimeout(timer);
    if (!slot.isConnected && slot.dataset.drawn) return;  // saiu da página: para de acompanhar
    slot.dataset.drawn = "1";
    let b, market;
    try { [b, market] = await Promise.all([api(`/os/ai/${pid}/bench`), iaMarket()]); }
    catch (err) { slot.replaceChildren(h("p", { class: "bx-small bx-muted" }, err.message)); return; }
    const running = b.runs.find((r) => BENCH_RUNNING.includes(r.state));
    const last = b.runs.find((r) => r.state === "pronto");
    const failed = b.runs[0] && b.runs[0].state === "erro" ? b.runs[0] : null;
    const canRun = S.meRole === "admin" || S.meRole === "operator";
    const suites = b.suites.map((sx) => ({ sx, el: h("input", { type: "checkbox", checked: b.default_suites.includes(sx.id) }) }));
    const refs = b.models.map((m) => ({ m, el: h("input", { type: "checkbox", checked: b.default_refs.includes(m) }) }));
    const n = h("select", { class: "bx-input", style: "max-width:200px", "aria-label": "perguntas por prova" }, [10, 30, 60, 100].map((x) => h("option", { value: x, selected: x === ((last && last.n) || 30) }, `${x} perguntas`)));
    const go = (resample) => async () => {
      const body = { suites: suites.filter((x) => x.el.checked).map((x) => x.sx.id), refs: refs.filter((x) => x.el.checked).map((x) => x.m), n: Number(n.value), resample };
      try { await post(`/os/ai/${pid}/bench`, body); toast(resample ? "Novo sorteio: rodando as provas." : "Refazendo as provas com as mesmas perguntas."); draw(); }
      catch (err) { toast(err.message, true); }
    };
    const controls = canRun ? h("details", { class: "ia-bench__ctl", open: !last && !running },
      h("summary", { class: "bx-small" }, "Escolher provas e refazer"),
      h("div", { class: "ia-bench__opts" },
        h("div", {}, h("div", { class: "bx-small bx-muted" }, "Provas"), suites.map(({ sx, el }) => h("label", { class: "bx-small ia-bench__opt", title: sx.about },
          el, ` ${sx.name}`, h("span", { class: "bx-muted" }, ` · ${sx.lang}${sx.gated ? " · precisa de token do Hugging Face" : ""}`)))),
        h("div", {}, h("div", { class: "bx-small bx-muted" }, "Referências no motor (mesmas perguntas)"),
          refs.length ? refs.map(({ m, el }) => h("label", { class: "bx-small ia-bench__opt" }, el, ` ${m}`)) : h("p", { class: "bx-small bx-muted" }, "motor sem modelos listados agora"))),
      h("div", { class: "bx-hstack" }, n,
        h("button", { class: "bx-btn bx-btn--sm", type: "button", disabled: !!running, onclick: go(false) }, "Refazer e recomparar"),
        h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", disabled: !!running, onclick: go(true) }, "Novo sorteio"))) : null;
    slot.replaceChildren(...[
      h("p", { class: "bx-small bx-muted" },
        `Foco detectado: ${b.domain || "geral"}. As provas são públicas e as mesmas usadas para medir outros modelos; a IA e as referências respondem às mesmas perguntas, com a mesma correção. `
        + (b.auto ? "Roda sozinha quando uma versão nova vai ao ar." : "")),
      running ? h("div", {}, bar(`Rodando: ${running.message || running.state}`, running.progress.done, Math.max(1, running.progress.total),
        `${running.progress.done} de ${running.progress.total} respostas`, { right: `${Math.round((100 * running.progress.done) / Math.max(1, running.progress.total))}%` })) : null,
      failed ? h("p", { class: "bx-small" }, h("span", { class: "bx-tag bx-tag--bad" }, "erro"), ` ${failed.message}`) : null,
      last ? h("div", { class: "ia-bench" },
        h("p", { class: "bx-small bx-muted" }, `Última rodada: ${when(new Date(last.started_at * 1000).toISOString())} · iteração ${last.version} · ${last.trigger}`),
        last.suites.map((sx) => iaBenchSuite(sx, market)),
        (last.skipped || []).map((x) => h("p", { class: "bx-small bx-muted" }, `${x.name} ficou de fora: ${x.reason}`)))
        : running ? null : h("p", { class: "bx-small bx-muted" }, "Ainda sem provas para esta IA."),
      iaBenchHistory(b.runs), controls].filter(Boolean));
    if (running) timer = setTimeout(draw, 3000);
  };
  draw();
  return iaSection("Provas de mercado", "Os testes usados para medir outras IAs, na tarefa desta. Refazer recompara com as mesmas perguntas.", slot);
}

VIEWS.ia = async (pid) => {
  if (IA.pid === pid && IA.root) return IA.root;  // re-render de fundo (WS/poll) não reconstrói: preserva rolagem, conversa e arquivo aberto
  if (IA.pid !== pid) IA.file = null;
  IA.pid = pid;
  const v = await api(`/os/ai/${pid}`);
  IA.latest = v.chain[v.chain.length - 1];
  const [p, files, ev, live] = await Promise.all([api(`/os/pipelines/${IA.latest}`), api(`/os/pipelines/${IA.latest}/files`).catch(() => []),
    api(`/os/evidence/${IA.latest}`).catch(() => []), api(`/os/pipelines/${IA.latest}/live`).catch(() => ({ events: [] }))]);
  const st = v.status;
  const app = st.app.state;
  const relig = h("button", { class: "bx-btn bx-btn--sm", type: "button", onclick: async () => {
    relig.disabled = true; relig.textContent = "religando…";
    try { await post(`/os/ai/${pid}/republish`, {}); toast("App religado."); IA.reloadAll(); }
    catch (err) { toast(err.message, true); relig.disabled = false; relig.textContent = "Religar app"; }
  } }, "Religar app");
  const hero = section("bx-cream bx-section--tight",
    h("div", { class: "bx-hstack" }, h("a", { class: "bx-link bx-small", href: "#/pipelines" }, "← Pipelines"),
      h("a", { class: "bx-link bx-small", href: `#/polimata/${IA.latest}` }, "sessão ao vivo do time →"),
      h("a", { class: "bx-link bx-small", href: `#/pipelines/${IA.latest}` }, "evidências e orçamento →")),
    pagehead(st.title, p.idea && p.idea.text ? `“${p.idea.text}”` : ""),
    h("div", { class: "bx-hstack ia-hero" }, pmaiTag(st.overall), h("span", { class: "bx-small bx-muted" }, `app: ${app}`),
      p.stage !== "MONITOR" ? h("span", { class: "bx-tag" }, `versão nova em ${STAGE_PT[p.stage] || p.stage}`) : null,
      app === "fora do ar" ? relig : null,
      v.docs_public ? h("a", { class: "bx-btn bx-btn--sm bx-btn--ghost", href: v.docs_url, target: "_blank", rel: "noopener" }, "Documentação pública") : null),
    app === "fora do ar" ? h("p", { class: "bx-small bx-muted" }, "O app desta versão não está rodando (por exemplo, depois de um reinício do servidor). A conversa e a API seguem respondendo com o modelo; religue para os endpoints do app voltarem.") : null);
  const [use, data, chans] = await Promise.all([iaSlot(pmAiUse), iaSlot(pmAiData), iaSlot(pmAiChannels)]);
  const body = section("bx-sage bx-section--tight",
    h("div", { class: "ia-grid" },
      h("div", { class: "ia-col" }, iaSection("Usar: status, conversa, endpoints e documentação", "Tudo que alguém precisa para usar a IA hoje.", use)),
      h("div", { class: "ia-col" }, iaImprove(live.events), iaDeliverables(files, ev, v))));
  const more = section("bx-cream bx-section--tight",
    iaCompare(p, v, ev),
    iaBench(pid),
    h("div", { class: "ia-grid" },
      h("div", { class: "ia-col" }, iaSection("Canais e ferramentas", "Plugue a IA no WhatsApp, Telegram, Slack, e-mail ou num webhook, e dê a ela APIs e servidores MCP para chamar.", chans)),
      h("div", { class: "ia-col" }, iaSection("Dados de treino", "Arquivos em massa com peso; a Forja ensina um modelo próprio com eles.", data))));
  IA.root = [hero, body, more];
  return IA.root;
};
IA.reloadAll = () => { if (location.hash.startsWith("#/ia/")) { IA.root = null; render(); } };
window.addEventListener("hashchange", () => { if (!location.hash.startsWith("#/ia/")) IA.root = null; });

ROUTES.unshift([/^#\/ia\/(pl_[a-f0-9]+)$/, "ia", "#/pipelines"]);
