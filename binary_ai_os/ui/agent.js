"use strict";
// Agente contínuo do Polímata: dá um objetivo e o cérebro próprio do OS trabalha sozinho,
// passo a passo, até concluir. Consome /os/agente (SSE). Usa h(), section(), pagehead(), KEY, toast()
// e o roteador de app.js. Mesmo núcleo do agente do Abliterated (binary_ai_os/agent.py).

VIEWS.agent = () => {
  const brainOff = !(S.factory && S.factory.brain);
  const obj = h("textarea", { class: "bx-textarea", id: "ag-obj", maxlength: 8000, rows: 5,
    placeholder: "Descreva a tarefa. Ex.: levante os riscos do plano, organize em tópicos e escreva um resumo final." });
  const steps = h("input", { class: "bx-input", type: "number", min: 1, max: 20, value: 6, id: "ag-steps", "aria-label": "Máximo de passos" });
  const toks = h("input", { class: "bx-input", type: "number", min: 1, max: 8192, value: 1024, id: "ag-toks", "aria-label": "Máximo de tokens por passo" });
  const log = h("div", {});
  const meta = h("div", { class: "bx-small bx-muted" });
  const note = () => h("p", { class: "bx-muted" }, "Os passos do agente aparecem aqui conforme ele trabalha.");
  log.append(note());
  const stepCard = (ev) => h("div", { class: "bx-mt-4" },
    h("div", { class: "bx-hstack" }, h("span", { class: `bx-tag${ev.concluido ? " bx-tag--ok" : ""}` }, `Passo ${ev.passo}`),
      ev.tokens ? h("span", { class: "bx-small bx-muted" }, `${ev.tokens} tokens`) : null,
      ev.concluido ? h("span", { class: "bx-small" }, "concluído") : null),
    h("pre", { class: "bx-pre bx-mt-3" }, ev.texto || ""));
  const errCard = (msg) => h("div", { class: "bx-mt-4" },
    h("span", { class: "bx-tag bx-tag--wait" }, "erro"), h("p", { class: "bx-prose bx-mt-3" }, msg));
  const run = h("button", { class: "bx-btn", type: "submit", disabled: brainOff || undefined }, "Rodar agente");
  const form = h("form", { class: "bx-stack-v" },
    h("div", { class: "bx-field" }, h("label", { for: "ag-obj" }, "Objetivo"), obj),
    h("div", { class: "bx-field" }, h("label", { for: "ag-steps" }, "Máximo de passos"), steps),
    h("div", { class: "bx-field" }, h("label", { for: "ag-toks" }, "Máximo de tokens por passo"), toks),
    h("div", { class: "bx-hstack" }, run, meta),
    h("p", { class: "bx-small bx-muted" }, "O agente decide e segue sozinho. Para ao concluir (marca CONCLUÍDO:) ou ao atingir o limite de passos."));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const objetivo = obj.value.trim();
    if (!objetivo) { toast("Descreva a tarefa.", true); return; }
    run.disabled = true;
    log.replaceChildren();
    meta.textContent = "o agente está trabalhando… cada passo pode levar de alguns segundos a minutos";
    let passos = 0, concluido = false, fim = null, erro = false;
    try {
      const r = await fetch("/os/agente", { method: "POST",
        headers: { "x-api-key": KEY, "content-type": "application/json" },
        body: JSON.stringify({ objetivo, max_passos: +steps.value, max_tokens: +toks.value }) });
      if (!r.ok) {
        let msg = r.statusText;
        try { const j = await r.json(); msg = (j.detail && (j.detail.message || (typeof j.detail === "string" && j.detail))) || msg; } catch (_) { /* */ }
        throw new Error(msg);
      }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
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
          if (ev.erro) { erro = true; log.append(errCard(ev.erro)); continue; }
          if (ev.fim) { fim = ev; continue; }
          if (ev.passo) { passos = ev.passo; concluido = !!ev.concluido; log.append(stepCard(ev)); }
        }
      }
      if (!log.children.length) log.append(note());
      meta.textContent = erro ? "" : fim
        ? `${passos} passo(s) · ${fim.tokens_total} tokens · ${concluido ? "tarefa concluída" : "parou no limite de passos"}`
        : "O agente foi interrompido antes de terminar.";
    } catch (err) { meta.textContent = ""; toast(err.message, true); }
    finally { run.disabled = brainOff || false; }
  });
  return [
    section("bx-deep pm-start", h("div", { class: "bx-wrap" },
      h("span", { class: "bx-badge" }, "AGENTE CONTÍNUO"),
      h("h1", { class: "bx-display bx-mt-5" }, "Trabalho autônomo"),
      h("p", { class: "bx-prose bx-mt-4" }, "Dê um objetivo e o agente trabalha sozinho, passo a passo, lendo o que já fez, até concluir — ou até o limite de passos. Usa o cérebro próprio do OS (os mesmos modelos da Binary), sem API de terceiros."))),
    section("bx-sage bx-section--tight",
      brainOff ? h("p", { class: "bx-prose" }, "Nenhum modelo próprio configurado: o agente não pode rodar até o cérebro do OS estar no ar.") : null,
      h("div", { class: "bx-panel" },
        h("div", { class: "bx-panel__main" }, h("div", { class: "bx-label" }, "Passos"), log),
        h("div", { class: "bx-panel__aside" }, form))),
  ];
};

ROUTES.unshift([/^#\/agente$/, "agent", "#/agente"]);
