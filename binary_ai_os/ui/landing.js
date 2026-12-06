"use strict";
// Página de entrada do Binary AI OS (antes da chave de API): o que é, como funciona, módulos e demonstrações.
// Usa h(), section() e icon() de app.js; só texto estático, sem dados do servidor.

const LANDING_STAGES = [
  ["Ideia", "Texto, áudio, imagem ou vídeo descrevendo o que a equipe precisa."],
  ["Spec", "O Polímata transforma a ideia em requisitos, métricas e critérios de aceite."],
  ["App base", "Escolhe o app de referência mais próximo entre os blueprints do catálogo."],
  ["Plano", "Divide o trabalho entre os papéis do time e lista os arquivos que vão nascer."],
  ["Montagem", "O engenheiro de LLM monta o app em sandbox, com cada comando registrado."],
  ["Provas", "QA e segurança rodam os testes e as avaliações; tudo vira prova assinada."],
  ["Aprovação", "Nada vai ao ar sem uma pessoa aprovar, com as provas na mesa."],
  ["No ar", "Publicação canária com rollback automático se as métricas caírem."],
  ["Monitor", "Custo, latência e qualidade acompanhados; kill switch a um clique."],
];

const LANDING_MODULES = [
  ["play", "Polímata", "Converse com a IA e veja o time trabalhando e o app sendo construído em tempo real."],
  ["stack", "Pipelines", "Cada ideia vira um pipeline auditável, da spec ao monitoramento, com histórico completo."],
  ["bars", "Aprovações", "Fila do que espera decisão humana: publicar, estourar orçamento ou rejeitar."],
  ["wave", "Time", "Quatro papéis de IA (Polímata, engenheiro de LLM, MLOps, QA e segurança), cada um com suas ferramentas."],
  ["stack", "Apps", "Catálogo de blueprints prontos: gateway de LLMs, analytics conversacional, observabilidade de IA."],
  ["bars", "Modelos e motor", "Roteador de modelos (abertos, proprietários e locais) com orçamento e políticas por time."],
  ["wave", "Auditoria", "Toda ação assinada e encadeada: quem pediu, quem aprovou, o que rodou e o que mudou."],
  ["play", "Abliterated", "Módulo de modelos do OS: API compatível com OpenAI para modelos abliterated, com chaves e políticas."],
];

const LANDING_GIFS = [
  ["polimata.gif", "Polímata ao vivo", "A ideia entra na conversa e o time monta, testa e pede aprovação."],
  ["chaves.gif", "Chaves de API", "Crie chaves por cliente e acompanhe o uso de cada uma."],
  ["playground.gif", "Playground de modelos", "Teste os modelos do Abliterated direto no navegador."],
  ["politicas.gif", "Chaves e políticas", "Limites, orçamento e regras por chave de API."],
];

function landing() {
  const focusKey = () => { const k = $("#apikey"); k.focus(); k.scrollIntoView({ block: "center" }); };
  const hero = section("bx-deep bx-section lp-hero",
    h("div", { class: "lp-hero__grid" },
      h("div", {},
        h("span", { class: "bx-badge" }, "BINARY AI OS"),
        h("h1", { class: "bx-display bx-mt-5" }, "Da ideia ao app no ar, com um time de IA."),
        h("p", { class: "bx-prose bx-mt-5 lp-lead" },
          "O sistema operacional de IA da Binary Tech Operations. Você descreve o que precisa; o Polímata e o time escrevem a spec, montam, provam e publicam, sempre parando para sua aprovação."),
        h("div", { class: "bx-actions bx-mt-6" },
          h("button", { class: "bx-btn", type: "button", onclick: focusKey }, "Entrar com chave de API"),
          h("a", { class: "bx-btn bx-btn--ghost", href: "#lp-como" , onclick: (e) => { e.preventDefault(); $("#lp-como").scrollIntoView({ behavior: "smooth" }); } }, "Como funciona"),
          h("a", { class: "bx-btn bx-btn--ghost", href: "/abliterated" }, "Abliterated"))),
      h("figure", { class: "lp-shot" }, h("img", { src: "/ui/media/polimata.gif", alt: "Polímata construindo um app ao vivo", loading: "eager" }))));

  const numbers = section("bx-cream bx-section bx-section--tight",
    h("div", { class: "lp-numbers" },
      ...[["4", "papéis de IA", "Polímata, LLM, MLOps, QA"], ["9", "etapas", "da ideia ao monitoramento"], ["3", "apps base", "prontos para adaptar"], ["100%", "assinado", "provas e auditoria"], ["1", "clique", "kill switch e rollback"]]
        .map(([n, t, s]) => h("div", {}, h("div", { class: "bx-numbers__n" }, n), h("h4", {}, t), h("div", { class: "bx-small bx-muted" }, s)))));

  const how = section("bx-sage bx-section",
    h("span", { class: "bx-eyebrow", id: "lp-como" }, "Como funciona"),
    h("h2", { class: "bx-h1 bx-mt-4" }, "Um pipeline real, não uma demo."),
    h("p", { class: "bx-prose bx-mt-4" }, "Cada etapa gera artefatos e provas assinadas. Você acompanha tudo ao vivo e decide o que vai ao ar."),
    h("ol", { class: "lp-steps bx-mt-6" },
      ...LANDING_STAGES.map(([t, d], i) => h("li", {}, h("span", { class: "lp-steps__n" }, String(i + 1).padStart(2, "0")), h("b", {}, t), h("span", { class: "bx-small bx-muted" }, d)))));

  const modules = section("bx-cream bx-section",
    h("span", { class: "bx-eyebrow" }, "Módulos"),
    h("h2", { class: "bx-h1 bx-mt-4" }, "Tudo que a operação de IA precisa."),
    h("div", { class: "bx-grid lp-modules bx-mt-6" },
      ...LANDING_MODULES.map(([ic, t, d]) => h("div", { class: "bx-tile" }, icon(ic), h("div", { class: "bx-tile__title" }, t), h("div", { class: "bx-tile__body" }, d)))));

  const gifs = section("bx-sage bx-section",
    h("span", { class: "bx-eyebrow" }, "Veja funcionando"),
    h("h2", { class: "bx-h1 bx-mt-4" }, "Telas reais do Binary AI OS."),
    h("div", { class: "lp-gifs bx-mt-6" },
      ...LANDING_GIFS.map(([f, t, d]) => h("figure", { class: "lp-gif" },
        h("img", { src: `/ui/media/${f}`, alt: t, loading: "lazy" }),
        h("figcaption", {}, h("b", {}, t), h("span", { class: "bx-small bx-muted" }, d))))));

  const trust = section("bx-cream bx-section",
    h("div", { class: "bx-grid bx-grid--3" },
      ...[["Humano no controle", "Publicar, estourar orçamento ou mudar política sempre pede aprovação de uma pessoa."],
        ["Execução isolada", "O código montado roda em sandbox, com limites de tempo e recursos e logs completos."],
        ["Infra descentralizada", "Roda na Flux Cloud, com modelos abertos hospedados pela própria Binary."]]
        .map(([t, d]) => h("div", { class: "bx-tile lp-tile--plain" }, h("div", {}), h("div", { class: "bx-tile__title" }, t), h("div", { class: "bx-tile__body" }, d)))));

  const cta = section("bx-deep bx-section",
    h("h2", { class: "bx-h1" }, "Pronto para construir?"),
    h("p", { class: "bx-prose bx-mt-4" }, "Informe sua chave de API no topo para abrir o console e mandar a primeira ideia ao Polímata."),
    h("div", { class: "bx-actions bx-mt-6" },
      h("button", { class: "bx-btn", type: "button", onclick: focusKey }, "Informar chave"),
      h("a", { class: "bx-btn bx-btn--ghost", href: "/abliterated" }, "Conhecer o Abliterated")));

  return [hero, numbers, how, modules, gifs, trust, cta];
}
