"use strict";
// Fontes de dados: página fixa no menu para conectar Kaggle, Hugging Face e Google Cloud sem
// precisar abrir uma IA. Reaproveita mktConnections() (de market.js) — conexões globais, só admin.
// Usa h(), section(), VIEWS, ROUTES, S.meRole, mktConnections.

VIEWS.data = () => {
  const admin = S.meRole === "admin";
  let panel = null;
  if (admin) {
    panel = mktConnections();           // <details> com os formulários de conexão
    if (panel) { panel.open = true; panel.dispatchEvent(new Event("toggle")); }
  }
  return [
    section("bx-deep pm-start", h("div", { class: "bx-wrap" },
      h("span", { class: "bx-badge" }, "FONTES DE DADOS"),
      h("h1", { class: "bx-display bx-mt-5" }, "Conecte Kaggle, Hugging Face e Google Cloud"),
      h("p", { class: "bx-prose bx-mt-4" }, "Conecte uma vez, como admin, e vale para todas as IAs. " +
        "Hugging Face e Google Cloud Storage públicos já funcionam sem conta; só o Kaggle exige conectar " +
        "a sua conta (a API dele não tem acesso anônimo)."))),
    section("bx-sage bx-section--tight",
      admin
        ? h("div", {}, h("div", { class: "bx-label" }, "Conexões (admin)"),
            panel || h("p", { class: "bx-prose" }, "Painel indisponível."))
        : h("div", { class: "bx-panel" }, h("div", { class: "bx-panel__main" },
            h("div", { class: "bx-label" }, "Acesso de admin necessário"),
            h("p", { class: "bx-prose" }, "Para conectar fontes de dados, entre com a sua chave de " +
              "admin do OS (começa com bxos_) no campo de chave, no topo. A chave de operador não abre " +
              "este painel.")))),
    section("bx-cream bx-section--tight",
      h("h2", { class: "bx-h2" }, "Depois de conectar"),
      h("p", { class: "bx-prose bx-mt-4" }, "Em cada IA, abra a aba Dados → Catálogo: busque conjuntos no " +
        "Hugging Face, Kaggle ou num bucket do Google Cloud e importe com peso. A Forja treina um modelo " +
        "próprio com eles; origem e licença viajam junto com o modelo.")),
  ];
};

ROUTES.unshift([/^#\/dados$/, "data", "#/dados"]);
