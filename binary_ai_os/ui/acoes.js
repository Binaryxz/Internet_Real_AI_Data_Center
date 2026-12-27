"use strict";
// Ações no mundo real: fila de propostas do agente (contratar humano, enviar cripto, gastar no
// cartão, escalar instâncias). O agente PROPÕE; o dono (admin) APROVA ou REJEITA. Nada gasta sozinho.
// Usa h(), section(), VIEWS, ROUTES, api(), post(), toast(), render(), S.meRole.

const ACAO_STATUS = {
  pending: ["Pendente", "#d9a441"],
  approved: ["Aprovada", "#2fb37a"],
  rejected: ["Rejeitada", "#e06666"],
  done: ["Concluída", "#2fb37a"],
};
const BETWEEN = "display:flex;align-items:center;justify-content:space-between;gap:1rem";

function acaoCard(a, admin) {
  const [rot, cor] = ACAO_STATUS[a.status] || [a.status, "#9aa"];
  const params = Object.entries(a.params || {}).map(([k, v]) =>
    h("div", { class: "bx-micro", style: "margin-top:.25rem" }, h("strong", {}, k + ": "), String(v)));
  const foot = [h("span", { class: "bx-micro" }, `${a.id} · proposta por ${a.proposta_por || "?"}`)];
  if (a.pipeline_id) foot.push(h("a", { class: "bx-micro", href: `#/pipelines/${a.pipeline_id}` }, `pipeline ${a.pipeline_id}`));
  if (a.decidida_por) foot.push(h("span", { class: "bx-micro" }, `${rot.toLowerCase()} por ${a.decidida_por}`));
  if (a.motivo) foot.push(h("span", { class: "bx-micro" }, `motivo: ${a.motivo}`));

  const acts = [];
  if (admin && a.status === "pending") {
    const decide = async (ok) => {
      try {
        await post(`/os/actions/${a.id}/${ok ? "approve" : "reject"}`, {});
        toast(ok ? "Ação aprovada." : "Ação rejeitada.");
        render();
      } catch (err) { toast(err.message, true); }
    };
    const enviarLink = async () => {
      try {
        const r = await post(`/os/actions/${a.id}/send-link`, {});
        toast(r.sent ? `Link enviado por ${r.channel}.` : `Não enviou: ${r.reason || "configure as notificações abaixo"}`, !r.sent);
      } catch (err) { toast(err.message, true); }
    };
    acts.push(
      h("button", { class: "bx-btn bx-btn--sm", type: "button", onclick: () => decide(true) }, "Aprovar"),
      h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: () => decide(false) }, "Rejeitar"),
      h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: enviarLink }, "Enviar link"));
  }

  const body = [
    h("div", { style: BETWEEN },
      h("div", { class: "bx-label" }, a.rotulo || a.kind),
      h("span", { class: "bx-chip", style: `border-color:${cor};color:${cor}` }, rot)),
    params.length ? h("div", { class: "bx-mt-3" }, ...params) : null,
    h("div", { class: "bx-mt-3", style: "display:flex;gap:.75rem 1.25rem;flex-wrap:wrap" }, ...foot),
    acts.length ? h("div", { class: "bx-mt-4", style: "display:flex;gap:.5rem" }, ...acts) : null,
  ].filter(Boolean);
  return h("div", { class: "bx-panel bx-panel--single" }, h("div", { class: "bx-panel__main" }, ...body));
}

function field(label, name, val, type) {
  const inp = h("input", { class: "bx-input", name, type: type || "text", value: val == null ? "" : String(val) });
  return h("label", { class: "bx-field" }, h("span", { class: "bx-micro" }, label), inp);
}

async function notifyPanel() {
  let cfg = { channel: "off", whatsapp: {}, email: {}, base_url: "" };
  try { cfg = await api("/os/notify"); } catch (_) { /* */ }
  const wa = cfg.whatsapp || {}, em = cfg.email || {};
  const sel = h("select", { class: "bx-input" },
    ...["off", "whatsapp", "email"].map((v) => h("option", { value: v, selected: cfg.channel === v ? "" : null },
      v === "off" ? "Desligado" : v === "whatsapp" ? "WhatsApp" : "E-mail")));
  const fWa = [field("phone_number_id", "phone_number_id", wa.phone_number_id), field("access_token", "access_token", wa.access_token, "password"), field("Seu número (to)", "to", wa.to)];
  const fEm = [field("smtp_host", "smtp_host", em.smtp_host), field("porta", "smtp_port", em.smtp_port || 465), field("usuário", "username", em.username), field("senha", "password", em.password, "password"), field("de (from)", "from", em.from), field("seu e-mail (to)", "to", em.to)];
  const waBox = h("div", { class: "bx-stack-v", style: "gap:8px" }, ...fWa);
  const emBox = h("div", { class: "bx-stack-v", style: "gap:8px" }, ...fEm);
  const sync = () => { waBox.style.display = sel.value === "whatsapp" ? "" : "none"; emBox.style.display = sel.value === "email" ? "" : "none"; };
  sel.addEventListener("change", sync);

  const val = (box, n) => { const el = box.querySelector(`[name="${n}"]`); return el ? el.value.trim() : ""; };
  const salvar = async () => {
    const body = { channel: sel.value, base_url: location.origin };
    if (sel.value === "whatsapp") body.whatsapp = { phone_number_id: val(waBox, "phone_number_id"), access_token: val(waBox, "access_token"), to: val(waBox, "to") };
    if (sel.value === "email") body.email = { smtp_host: val(emBox, "smtp_host"), smtp_port: val(emBox, "smtp_port"), username: val(emBox, "username"), password: val(emBox, "password"), from: val(emBox, "from"), to: val(emBox, "to") };
    try { await api("/os/notify", { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }); toast("Notificações salvas."); }
    catch (err) { toast(err.message, true); }
  };
  const testar = async () => { try { const r = await post("/os/notify/test", {}); toast(`Teste enviado por ${r.channel}.`); } catch (err) { toast(err.message, true); } };

  setTimeout(sync, 0);
  return h("div", { class: "bx-panel bx-panel--single" }, h("div", { class: "bx-panel__main" },
    h("div", { class: "bx-label" }, "Notificações do dono"),
    h("p", { class: "bx-micro", style: "margin:.25rem 0 .75rem" }, "Receba o link de aprovação/assinatura no WhatsApp ou e-mail. Os segredos ficam só no servidor, nunca no git."),
    h("label", { class: "bx-field" }, h("span", { class: "bx-micro" }, "Canal"), sel),
    h("div", { class: "bx-mt-3" }, waBox, emBox),
    h("div", { class: "bx-mt-4", style: "display:flex;gap:.5rem" },
      h("button", { class: "bx-btn bx-btn--sm", type: "button", onclick: salvar }, "Salvar"),
      h("button", { class: "bx-btn bx-btn--sm bx-btn--ghost", type: "button", onclick: testar }, "Enviar teste"))));
}

VIEWS.acoes = async () => {
  const admin = S.meRole === "admin";
  let data = { actions: [] };
  try { data = await api("/os/actions"); } catch (_) { /* mostra vazio */ }
  const list = data.actions || [];
  const pend = list.filter((a) => a.status === "pending");
  const rest = list.filter((a) => a.status !== "pending");
  const painel = admin ? await notifyPanel() : null;

  const out = [
    section("bx-deep pm-start", h("div", { class: "bx-wrap" },
      h("span", { class: "bx-badge" }, "AÇÕES NO MUNDO REAL"),
      h("h1", { class: "bx-display bx-mt-5" }, "O agente propõe, você decide"),
      h("p", { class: "bx-prose bx-mt-4" }, "Contratar um humano, enviar pagamento em cripto, gastar no " +
        "cartão ou escalar a hospedagem: o agente só cria a proposta. Nada sai para o mundo real nem " +
        "gasta um centavo até você aprovar aqui. Tudo fica no audit log."))),

    section("bx-sage bx-section--tight",
      h("div", { style: BETWEEN },
        h("h2", { class: "bx-h2" }, "Pendentes de aprovação"),
        h("span", { class: "bx-chip", style: pend.length ? "border-color:#d9a441;color:#d9a441" : "" }, String(pend.length))),
      !admin ? h("p", { class: "bx-prose bx-mt-3" }, "Para aprovar ou rejeitar, entre com a sua chave de " +
        "admin do OS (começa com bxos_) no topo. Com a chave de operador você só visualiza.") : null,
      pend.length
        ? h("div", { class: "bx-mt-4" }, ...pend.map((a) => acaoCard(a, admin)))
        : h("p", { class: "bx-prose bx-mt-4" }, "Nada pendente. Quando o agente propuser algo, aparece aqui.")),

    rest.length ? section("bx-cream bx-section--tight",
      h("h2", { class: "bx-h2" }, "Histórico"),
      h("div", { class: "bx-mt-4" }, ...rest.map((a) => acaoCard(a, admin)))) : null,

    painel ? section("bx-deep bx-section--tight",
      h("h2", { class: "bx-h2" }, "Avisos por WhatsApp / e-mail"),
      h("div", { class: "bx-mt-4" }, painel)) : null,
  ];
  return out.filter(Boolean);
};

ROUTES.unshift([/^#\/acoes$/, "acoes", "#/acoes"]);
