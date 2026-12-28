"use strict";
// Volta da janela de autorização (MCP por OAuth ou Composio): conclui, avisa a aba do app e fecha.
(async () => {
  const q = new URLSearchParams(location.search);
  history.replaceState(null, "", location.pathname); // o código não fica na barra nem no histórico
  const $ = (id) => document.getElementById(id);
  const done = (ok, title, msg) => {
    $("title").textContent = title;
    $("msg").textContent = msg;
    $("back").hidden = false;
    const ch = new BroadcastChannel("bx-connect");
    ch.postMessage({ ok, msg });
    if (ok) setTimeout(() => window.close(), 900);
  };
  if (q.get("via") === "composio") {
    const st = (q.get("status") || "success").toLowerCase();
    if (st === "success" || st === "active") done(true, "Conectado", "Pode voltar para o app.");
    else done(false, "Não conectou", "O serviço não concluiu a autorização. Tente de novo.");
    return;
  }
  if (q.get("error") || !q.get("code") || !q.get("state")) {
    done(false, "Não conectou", q.get("error") === "access_denied" ? "Você cancelou a autorização." : "O serviço não concluiu a autorização. Tente de novo.");
    return;
  }
  try {
    const r = await fetch("/account/connectors/oauth/finish", { method: "POST", credentials: "same-origin",
      headers: { "content-type": "application/json", "x-bx-csrf": "1" },
      body: JSON.stringify({ code: q.get("code"), state: q.get("state"), iss: q.get("iss") }) });
    const data = await r.json();
    if (!r.ok) throw new Error((data.detail && data.detail.message) || "Não foi possível concluir. Tente de novo.");
    done(true, "Conectado", `${data.name}: ${data.tools.length} ferramenta(s) para o agente.`);
  } catch (e) { done(false, "Não conectou", e.message); }
})();
