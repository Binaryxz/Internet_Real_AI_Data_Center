"use strict";
// Catálogo de dados: buscar no Hugging Face, no Kaggle e no Google Cloud Storage e importar para a IA.
// Na aba Dados da IA importa na hora; na criação, escolhe agora e importa assim que a IA nasce.
// Credenciais das fontes: só o admin cadastra, e elas nunca voltam pela API.

const MKT = { source: "huggingface", q: "", pt: false, results: null, sources: null, picks: [] };
const MKT_PH = { huggingface: "ex.: português, atendimento, perguntas e respostas", kaggle: "ex.: vendas, clientes, e-commerce",
  gcs: "gs://meu-bucket/pasta" };
const MKT_SRC = { huggingface: "Hugging Face", kaggle: "Kaggle", gcs: "Google Cloud Storage", upload: "enviado por você" };
const MKT_RUNNING = ["na fila", "baixando", "convertendo"];

function mktLicense(r) {
  const kind = r.commercial === true ? "bx-tag--ok" : r.commercial === false ? "bx-tag--bad" : "bx-tag--wait";
  const note = r.commercial === true ? "uso comercial ok" : r.commercial === false ? "não comercial" : "licença a confirmar";
  return h("span", { class: `bx-tag ${kind}`, title: r.license || "" }, `${r.license || "desconhecida"} · ${note}`);
}
const mktBytes = (n) => (!n ? null : n >= 2 ** 30 ? `${fmt(n / 2 ** 30, 1)} GB` : n >= 2 ** 20 ? `${fmt(n / 2 ** 20, 1)} MB` : `${fmt(n / 1024, 0)} KB`);
const mktRows = (s) => (s ? `${s.replace("<n<", "–").replace(/^n</, "até ").replace(/^n>/, "mais de ")} linhas` : null);

async function mktSources(force) {
  if (!MKT.sources || force) MKT.sources = (await api("/os/market/sources")).sources;
  return MKT.sources;
}

// Busca no catálogo. opts.mode: "import" (opts.pid, opts.onStarted) ou "pick" (opts.onPicked).
function mktBrowser(opts) {
  const wrap = h("div", { class: "mkt" });
  const draw = async () => {
    let sources;
    try { sources = await mktSources(); } catch (err) { wrap.replaceChildren(h("p", { class: "bx-small bx-muted" }, err.message)); return; }
    const src = sources.find((s) => s.id === MKT.source) || sources[0];
    const tabs = h("div", { class: "bx-tags" }, sources.map((s) => h("button", {
      class: `bx-tag${s.id === src.id ? " bx-tag--deep" : ""}`, type: "button", style: "border:0;cursor:pointer",
      onclick: () => { MKT.source = s.id; MKT.results = null; draw(); },
    }, `${s.name}${s.connected ? " · conectado" : s.required ? " · precisa conectar" : ""}`)));
    const q = h("input", { class: "bx-input", type: "search", value: MKT.q, placeholder: MKT_PH[src.id], "aria-label": `buscar no ${src.name}` });
    const go = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, "Buscar");
    const pt = h("input", { type: "checkbox", checked: MKT.pt, onchange: () => { MKT.pt = pt.checked; } });
    const form = h("form", { class: "mkt-search" }, q, go,
      src.id === "huggingface" ? h("label", { class: "bx-small mkt-pt" }, pt, " só em português") : null);
    const list = h("div", { class: "mkt-results" });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      MKT.q = q.value.trim();
      go.disabled = true;
      list.replaceChildren(h("div", { class: "pm-empty" }, "buscando…"));
      try {
        const lang = src.id === "huggingface" && MKT.pt ? "&lang=pt" : "";
        MKT.results = (await api(`/os/market/search?source=${src.id}&q=${encodeURIComponent(MKT.q)}&limit=20${lang}`)).results;
        mktResults(list, opts);
      } catch (err) { list.replaceChildren(h("p", { class: "bx-small" }, err.message)); }
      go.disabled = false;
    });
    const blocked = src.required && !src.connected;
    wrap.replaceChildren(tabs, h("p", { class: "bx-small bx-muted" }, src.note || ""),
      blocked ? h("p", { class: "bx-small" }, `O ${src.name} exige conta. ${S.meRole === "admin" ? "Conecte em Conexões (admin), abaixo." : "Peça ao admin para conectar."}`) : form,
      list);
    if (MKT.results && !blocked) mktResults(list, opts);
  };
  draw();
  wrap.redraw = draw;
  return wrap;
}

function mktResults(list, opts) {
  const rs = MKT.results || [];
  list.replaceChildren(...(rs.length ? rs.map((r) => mktItem(r, opts)) : [h("p", { class: "bx-small bx-muted" }, "Nada encontrado.")]));
}

function mktItem(r, opts) {
  const more = h("div", { class: "mkt-act", hidden: true });
  const meta = [mktRows(r.size), mktBytes(r.size_bytes), r.downloads != null ? `${fmt(r.downloads)} downloads` : null,
    (r.languages || []).length ? `idiomas: ${r.languages.join(", ")}` : null, r.gated ? "fechado: precisa do token" : null].filter(Boolean).join(" · ");
  const open = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: () => {
    more.hidden = !more.hidden;
    if (!more.hidden && !more.childNodes.length) mktImportForm(more, r, opts);
  } }, opts.mode === "pick" ? "Escolher…" : "Importar…");
  return h("div", { class: "mkt-item" },
    h("div", { class: "mkt-item__head" }, h("a", { class: "bx-link", href: r.url, target: "_blank", rel: "noopener" }, r.title), mktLicense(r)),
    r.description ? h("div", { class: "bx-small bx-muted" }, r.description) : null,
    meta ? h("div", { class: "bx-small bx-muted" }, meta) : null,
    h("div", {}, open), more);
}

function mktImportForm(box, r, opts) {
  const part = h("select", { class: "bx-input" }, h("option", { value: "" }, r.source === "kaggle" ? "maior arquivo aceito" : "padrão"));
  if (r.source !== "gcs") {
    api(`/os/market/files?source=${r.source}&ref=${encodeURIComponent(r.ref)}`).then((d) => {
      for (const f of d.files) part.append(h("option", { value: f.name, disabled: f.supported === false },
        `${f.name}${f.size_bytes ? ` · ${mktBytes(f.size_bytes)}` : ""}${f.supported === false ? " (formato não aceito)" : ""}`));
    }).catch(() => { /* fica no automático */ });
  }
  const weight = h("input", { class: "bx-input", type: "number", min: "0.1", max: "10", step: "0.1", value: "1" });
  const rows = h("input", { class: "bx-input", type: "number", min: "10", max: "20000", step: "10", value: "2000" });
  const go = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, opts.mode === "pick" ? "Usar na IA" : "Importar");
  const form = h("form", { class: "pm-upform" },
    r.source !== "gcs" ? h("div", { class: "bx-field" }, h("label", {}, r.source === "kaggle" ? "Arquivo" : "Parte"), part) : null,
    h("div", { class: "bx-field pm-w" }, h("label", {}, "Peso"), weight),
    h("div", { class: "bx-field pm-w" }, h("label", {}, "Linhas"), rows), go);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { source: r.source, ref: r.ref, file: part.value || null, weight: +weight.value || 1, max_rows: +rows.value || 2000 };
    if (opts.mode === "pick") {
      MKT.picks.push({ ...body, title: r.title, license: r.license, commercial: r.commercial });
      box.hidden = true;
      if (opts.onPicked) opts.onPicked();
      return;
    }
    go.disabled = true;
    try {
      await post(`/os/ai/${opts.pid}/datasets/import`, body);
      toast("Importação começou: acompanhe logo abaixo.");
      box.hidden = true;
      if (opts.onStarted) opts.onStarted();
    } catch (err) { toast(err.message, true); }
    go.disabled = false;
  });
  box.replaceChildren(form,
    r.commercial === false ? h("p", { class: "bx-small" }, "Licença não comercial: a IA treinada com este conjunto não poderá ser publicada na Comunidade do Abliterated (que tem receita).")
      : r.commercial == null ? h("p", { class: "bx-small bx-muted" }, "Licença a confirmar: leia os termos na página do conjunto antes de vender a IA.") : null,
    h("p", { class: "bx-small bx-muted" }, "Sorteamos as linhas espalhadas pelo conjunto inteiro (até 20.000). Tabela sem pergunta e resposta vira conhecimento: a Forja cria as perguntas e responde com base nela."));
}

// Importações em andamento: atualiza sozinho e recarrega os dados quando termina.
function mktImports(pid, jobs) {
  const box = h("div", { class: "mkt-imports" });
  const running = (js) => js.some((j) => MKT_RUNNING.includes(j.state));
  const paint = (js) => box.replaceChildren(...(js.length ? [h("div", { class: "bx-small bx-muted" }, "Importações recentes"),
    ...js.slice(0, 6).map((j) => h("div", { class: "mkt-job" },
      h("span", { class: `bx-tag ${j.state === "pronto" ? "bx-tag--ok" : j.state === "erro" ? "bx-tag--bad" : "bx-tag--wait"}` }, j.state),
      h("span", { class: "bx-small" }, h("b", {}, `${MKT_SRC[j.source] || j.source} · ${j.ref}`), j.file ? ` · ${j.file}` : ""),
      h("span", { class: "bx-small bx-muted" }, j.message || "")))] : []));
  paint(jobs);
  if (running(jobs)) {
    const t = setInterval(async () => {
      if (!document.body.contains(box)) { clearInterval(t); return; }
      try {
        const js = await api(`/os/ai/${pid}/datasets/imports`);
        paint(js);
        if (!running(js)) {
          clearInterval(t);
          const last = js[0];
          toast(last && last.state === "erro" ? `Importação falhou: ${last.message}` : "Importação concluída.", last && last.state === "erro");
          pmAiReload();
        }
      } catch (_) { /* tenta de novo na próxima volta */ }
    }, 2500);
  }
  return box;
}

// Conexões das fontes (só admin). Valem para todas as IAs.
function mktConnections(onChange) {
  if (S.meRole !== "admin") return null;
  const body = h("div", { class: "bx-stack-v" });
  const box = h("details", { class: "mkt-conn" }, h("summary", { class: "bx-small" }, "Conexões (admin): Kaggle, Hugging Face, Google Cloud"), body);
  const draw = async () => {
    const ss = await mktSources(true).catch(() => []);
    const st = Object.fromEntries(ss.map((s) => [s.id, s]));
    const pw = (ph) => h("input", { class: "bx-input", type: "password", autocomplete: "off", placeholder: ph });
    const row = (id, title, fields, toConfig, connectedNote) => {
      const on = st[id] && st[id].connected;
      const save = h("button", { class: "bx-btn bx-btn--sm", type: "submit" }, on ? "Trocar" : "Conectar");
      const off = on ? h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: async () => {
        try { await api(`/os/market/connections/${id}`, { method: "DELETE" }); toast("Desconectado."); await draw(); if (onChange) onChange(); }
        catch (err) { toast(err.message, true); }
      } }, "Desconectar") : null;
      const f = h("form", { class: "pm-upform" }, ...fields.map(([label, el]) => h("div", { class: "bx-field" }, h("label", {}, label), el)), save, off);
      f.addEventListener("submit", async (e) => {
        e.preventDefault();
        save.disabled = true;
        try {
          await api(`/os/market/connections/${id}`, { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ config: toConfig() }) });
          toast(`${title} conectado.`);
          await draw();
          if (onChange) onChange();
        } catch (err) { toast(err.message, true); save.disabled = false; }
      });
      return h("div", { class: "bx-stack-v" }, h("div", { class: "bx-hstack" }, h("b", {}, title),
        h("span", { class: `bx-tag ${on ? "bx-tag--ok" : ""}` }, on ? connectedNote(st[id]) || "conectado" : "não conectado")), f);
    };
    const ku = h("input", { class: "bx-input", autocomplete: "off", spellcheck: "false", placeholder: "username" });
    const kk = pw("key do kaggle.json");
    const ht = pw("hf_…");
    const sa = h("textarea", { class: "bx-textarea", rows: 3, autocomplete: "off", spellcheck: "false", placeholder: '{"type": "service_account", "client_email": …, "private_key": …}' });
    body.replaceChildren(
      h("p", { class: "bx-small bx-muted" }, "As credenciais ficam só no servidor (arquivo protegido), nunca voltam pela API nem aparecem na tela, e valem para todas as IAs. Kaggle: Settings → API → Create New Token (kaggle.json). Google: conta de serviço só com Storage Object Viewer."),
      row("kaggle", "Kaggle", [["Usuário", ku], ["Chave", kk]], () => ({ username: ku.value.trim(), key: kk.value.trim() }),
        (s) => (s.username ? `conectado como ${s.username}` : null)),
      row("huggingface", "Hugging Face (opcional: conjuntos fechados)", [["Token", ht]], () => ({ token: ht.value.trim() }), () => null),
      row("gcs", "Google Cloud Storage (opcional: bucket privado)", [["JSON da conta de serviço", sa]], () => ({ service_account: sa.value.trim() }),
        (s) => (s.client_email ? `conta ${s.client_email}` : null)));
  };
  box.addEventListener("toggle", () => { if (box.open && !body.childNodes.length) draw(); });
  return box;
}

// Painel completo para a aba Dados da IA.
function mktPanel(v) {
  const browser = mktBrowser({ mode: "import", pid: PMAI.pid, onStarted: pmAiReload });
  return pmaiCard("Catálogo de dados",
    h("p", { class: "bx-small bx-muted" }, "Busque conjuntos no Hugging Face, no Kaggle ou num bucket do Google Cloud Storage e importe com peso. Cada conjunto guarda origem e licença, que vão junto com o modelo para o Abliterated."),
    browser, mktImports(PMAI.pid, v.imports || []), mktConnections(() => browser.redraw()));
}

// Escolha na criação da IA: os conjuntos são importados assim que a IA nasce.
function mktPicker() {
  MKT.picks = [];
  const chosen = h("div", { class: "bx-tags" });
  const paint = () => chosen.replaceChildren(...MKT.picks.map((p, i) => h("span", { class: `bx-tag ${p.commercial === false ? "bx-tag--bad" : p.commercial == null ? "bx-tag--wait" : "bx-tag--ok"}` },
    `${MKT_SRC[p.source]} · ${p.title}${p.file ? ` · ${p.file}` : ""} · peso ${fmt(p.weight, 1)} `,
    h("button", { type: "button", class: "mkt-x", "aria-label": `tirar ${p.title}`, onclick: () => { MKT.picks.splice(i, 1); paint(); } }, "×"))));
  const body = h("div", { class: "mkt-pick", hidden: true });
  const toggle = h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: () => {
    body.hidden = !body.hidden;
    if (!body.hidden && !body.childNodes.length) body.append(mktBrowser({ mode: "pick", onPicked: paint }));
  } }, "+ dados do catálogo (Hugging Face, Kaggle, Google Cloud)");
  return { node: h("div", { class: "bx-stack-v" }, h("div", { class: "bx-hstack" }, toggle), chosen, body), picks: () => MKT.picks };
}

async function mktImportPicks(pid, picks) {
  let ok = 0;
  for (const p of picks) {
    try { await post(`/os/ai/${pid}/datasets/import`, { source: p.source, ref: p.ref, file: p.file, weight: p.weight, max_rows: p.max_rows }); ok++; }
    catch (err) { toast(`${p.title}: ${err.message}`, true); }
  }
  MKT.picks = [];
  return ok;
}
