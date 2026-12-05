"""Rótulos fixos do painel, idênticos ao design do Binary AI OS (GIF de referência)."""

from __future__ import annotations

from . import NAME, TAGLINE

BADGE = "MULTIMODAL"

SECTIONS = {
    "in_a_word": "EM UMA PALAVRA",
    "does_the_work_of": "FAZ O TRABALHO DE",
    "engine": "O MOTOR",
    "pipeline": "PIPELINE DE CONSTRUÇÃO DE AI APPS",
    "apps": "AI APPS QUE ELE CONSTRÓI A PARTIR DE APPS DE REFERÊNCIA",
}

# As três camadas empilhadas de "O motor".
ENGINE_LAYERS = [
    {"id": "data_training", "label": "Dados + Ensinar"},
    {"id": "evals_safety", "label": "Provas + Segurança"},
    {"id": "live_production", "label": "Teste + Produção"},
]

ENGINE_INPUTS = ["texto", "imagem", "áudio", "vídeo"]
ENGINE_OUTPUT_LABEL = "Especialista pronto"
ENGINE_OUTPUTS = ["API", "Ferramentas", "Canais", "Agentes"]

# Os 5 passos visíveis do pipeline e os estados internos do Polimata que cada um agrupa.
PIPELINE_STEPS = [
    {"n": 1, "label": "Ideia", "sub": "você descreve", "stages": ["IDEA", "SPEC"]},
    {"n": 2, "label": "App base", "sub": "escolhe a referência", "stages": ["BLUEPRINT"]},
    {"n": 3, "label": "Montagem", "sub": "modelos, dados e telas", "stages": ["PLAN", "BUILD"]},
    {"n": 4, "label": "Provas", "sub": "qualidade e segurança", "stages": ["EVALS", "APPROVAL"]},
    {"n": 5, "label": "No ar", "sub": "publicado e monitorado", "stages": ["LIVE", "MONITOR"]},
]

# Ordem dos 12 apps de referência, como no design.
APPS_ORDER = [
    "avatar_video", "synthetic_voice", "conversational_analytics", "data_intelligence",
    "image_editing", "visual_storefront", "autonomous_accounting", "financial_assistant",
    "llm_gateway", "ai_observability", "model_infrastructure", "local_llm",
]


def app_rank(app_id: str) -> int:
    return APPS_ORDER.index(app_id) if app_id in APPS_ORDER else len(APPS_ORDER)


def step_for_stage(stage: str) -> int | None:
    for step in PIPELINE_STEPS:
        if stage in step["stages"]:
            return step["n"]
    return None


def meta() -> dict:
    return {
        "name": NAME,
        "badge": BADGE,
        "tagline": TAGLINE,
        "sections": SECTIONS,
        "engine": {
            "layers": ENGINE_LAYERS,
            "inputs": ENGINE_INPUTS,
            "output_label": ENGINE_OUTPUT_LABEL,
            "outputs": ENGINE_OUTPUTS,
        },
        "pipeline_steps": PIPELINE_STEPS,
    }
