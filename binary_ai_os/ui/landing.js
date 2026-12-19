"use strict";
// Página de entrada do Binary AI OS (antes da chave de API): o que é, como funciona, módulos e demonstrações.
// Usa h(), section() e icon() de app.js; só texto estático, sem dados do servidor.

const LANDING_STAGES = [
  ["Ideia", "Texto, áudio, imagem ou vídeo descrevendo a IA que a equipe precisa."],
  ["Spec", "O Polímata transforma a ideia em requisitos, métricas e critérios de aceite."],
  ["AI app base", "Escolhe o AI app de referência mais próximo no catálogo e o modelo próprio que vai rodar nele."],
  ["Plano", "Divide o trabalho entre os papéis do time e lista os arquivos que vão nascer."],
  ["Montagem", "O engenheiro de LLM monta a nova IA em sandbox, com cada comando registrado."],
  ["Provas", "QA e segurança rodam os testes e as avaliações; tudo vira prova assinada."],
  ["Aprovação", "Nada vai ao ar sem uma pessoa aprovar, com as provas na mesa."],
  ["No ar", "A IA entra no ar na infra da Binary, em canário, com rollback automático se as métricas caírem."],
  ["Monitor", "Custo, latência e qualidade acompanhados; kill switch a um clique."],
];

const LANDING_MODULES = [
  ["play", "Polímata", "A IA que cria IAs: converse e veja o time trabalhando e a nova IA sendo construída em tempo real."],
  ["stack", "Pipelines", "Cada ideia vira um pipeline auditável, da spec ao monitoramento, com histórico completo."],
  ["bars", "Aprovações", "Fila do que espera decisão humana: publicar, estourar orçamento ou rejeitar."],
  ["wave", "Time", "Quatro papéis de IA (Polímata, engenheiro de LLM, MLOps, QA e segurança), cada um com suas ferramentas."],
  ["stack", "AI apps", "12 AI apps de referência: analytics por conversa, assistente financeiro, contabilidade, voz sintética, vídeo com avatar, edição de imagem e mais."],
  ["bars", "Modelos e Forja", "Modelos próprios obliterados rodando no Flux, que dão inteligência ao time e às IAs criadas. A Forja é o motor que vai ensinar cada IA com os seus dados."],
  ["wave", "Auditoria", "Toda ação assinada e encadeada: quem pediu, quem aprovou, o que rodou e o que mudou."],
  ["play", "Abliterated", "Módulo de modelos do OS: os modelos obliterados da Binary numa API compatível com OpenAI e Anthropic, com chaves, políticas, prompts salvos, RAG e sem logs: nada do que você manda fica registrado."],
];

const LANDING_GIFS = [
  ["polimata.gif", "Polímata ao vivo", "A IA pedida entra na conversa e o time monta, testa e pede aprovação."],
  ["chaves.gif", "Chaves de API", "Crie chaves por cliente e acompanhe o uso de cada uma."],
  ["playground.gif", "Playground de modelos", "Teste os modelos do Abliterated direto no navegador."],
  ["politicas.gif", "Chaves e políticas", "Limites, orçamento e regras por chave de API."],
];

function landing() {
  const focusKey = () => { const k = $("#apikey"); k.focus(); k.scrollIntoView({ block: "center" }); };
  const hero = section("bx-deep bx-section lp-hero",
    h("div", { class: "lp-hero__grid" },
      h("div", {},
        h("span", { class: "bx-badge" }, "BINARY XZ · POLYMATH"),
        h("h1", { class: "bx-display bx-mt-5" }, "A IA que cria IAs."),
        h("p", { class: "bx-prose bx-mt-5 lp-lead" },
          "O sistema operacional de IA da Binary Tech Operations. Você descreve a IA que precisa e o Polímata, com um time de IA, cria, prova e publica uma IA 100% proprietária: pesos, dados e infraestrutura da Binary, sem depender de API de terceiros. Nada vai ao ar sem sua aprovação."),
        h("div", { class: "bx-actions bx-mt-6" },
          h("button", { class: "bx-btn", type: "button", onclick: focusKey }, "Entrar com chave de API"),
          h("a", { class: "bx-btn bx-btn--ghost", href: "#lp-como" , onclick: (e) => { e.preventDefault(); $("#lp-como").scrollIntoView({ behavior: "smooth" }); } }, "Como funciona"),
          h("a", { class: "bx-btn bx-btn--ghost", href: "/abliterated" }, "Abliterated"))),
      h("figure", { class: "lp-shot" }, h("img", { src: "/ui/media/polimata.gif", alt: "Polímata construindo um app ao vivo", loading: "eager" }))));

  const numbers = section("bx-cream bx-section bx-section--tight",
    h("div", { class: "lp-numbers" },
      ...[["4", "papéis de IA", "Polímata, LLM, MLOps, QA"], ["9", "etapas", "da ideia ao monitoramento"], ["12", "AI apps", "de referência"], ["100%", "assinado", "provas e auditoria"], ["1", "clique", "kill switch e rollback"]]
        .map(([n, t, s]) => h("div", {}, h("div", { class: "bx-numbers__n" }, n), h("h4", {}, t), h("div", { class: "bx-small bx-muted" }, s)))));

  const how = section("bx-sage bx-section",
    h("span", { class: "bx-eyebrow", id: "lp-como" }, "Como funciona"),
    h("h2", { class: "bx-h1 bx-mt-4" }, "Uma IA criando outra IA, etapa por etapa."),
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
    h("h2", { class: "bx-h1 bx-mt-4" }, "Telas reais do Polímata."),
    h("div", { class: "lp-gifs bx-mt-6" },
      ...LANDING_GIFS.map(([f, t, d]) => h("figure", { class: "lp-gif" },
        h("img", { src: `/ui/media/${f}`, alt: t, loading: "lazy" }),
        h("figcaption", {}, h("b", {}, t), h("span", { class: "bx-small bx-muted" }, d))))));

  const trust = section("bx-cream bx-section",
    h("div", { class: "bx-grid bx-grid--3" },
      ...[["Humano no controle", "Publicar, estourar orçamento ou mudar política sempre pede aprovação de uma pessoa."],
        ["Execução isolada", "O código montado roda em sandbox, com limites de tempo e recursos e logs completos."],
        ["100% proprietária", "Pesos, dados e infraestrutura da Binary, na Flux Cloud. Nenhuma IA criada depende de API de terceiros."]]
        .map(([t, d]) => h("div", { class: "bx-tile lp-tile--plain" }, h("div", {}), h("div", { class: "bx-tile__title" }, t), h("div", { class: "bx-tile__body" }, d)))));

  const cta = section("bx-deep bx-section",
    h("h2", { class: "bx-h1" }, "Pronto para criar sua IA?"),
    h("p", { class: "bx-prose bx-mt-4" }, "Informe sua chave de API no topo para abrir o console e pedir ao Polímata a sua primeira IA."),
    h("div", { class: "bx-actions bx-mt-6" },
      h("button", { class: "bx-btn", type: "button", onclick: focusKey }, "Informar chave"),
      h("a", { class: "bx-btn bx-btn--ghost", href: "/abliterated" }, "Conhecer o Abliterated")));

  return [hero, numbers, how, modules, gifs, trust, cta];
}
