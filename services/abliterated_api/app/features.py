"""Liga/desliga de features por conta — plug-and-play, editável por API e pelo console.

Cada conta liga/desliga as capacidades do agente contínuo: carteira, documentos (RAG), conectores (MCP)
e navegador de leitura. O agente só usa uma feature se a conta a tiver LIGADA (e o pedido também pedir).
Assim o cliente controla, sem mexer em código, o que o agente pode fazer — tudo ligado por padrão.
"""
from __future__ import annotations

from fastapi import Depends, FastAPI
from pydantic import BaseModel

FEATURES = ("carteira", "documentos", "conectores", "navegador")
LABELS = {
    "carteira": "Carteira — o agente propõe envios/compras (você aprova)",
    "documentos": "Documentos (RAG) — o agente consulta suas bases de conhecimento",
    "conectores": "Conectores (MCP) — o agente usa as ferramentas que você ligou",
    "navegador": "Navegador de leitura — o agente abre e lê páginas da web",
}


def _ensure(store) -> None:
    store.q("CREATE TABLE IF NOT EXISTS account_features ("
            "user_id TEXT, feature TEXT, enabled INTEGER, PRIMARY KEY (user_id, feature))")


def get(store, owner: str) -> dict:
    """Flags da conta; padrão: tudo ligado."""
    _ensure(store)
    rows = store.q("SELECT feature, enabled FROM account_features WHERE user_id=?", (owner,)) if owner else []
    on = {r[0]: bool(r[1]) for r in rows}
    return {f: on.get(f, True) for f in FEATURES}


def enabled(store, owner: str, feature: str) -> bool:
    if not owner:
        return True
    return bool(get(store, owner).get(feature, True))


def set_many(store, owner: str, changes: dict) -> dict:
    _ensure(store)
    for f, v in (changes or {}).items():
        if f in FEATURES and v is not None:
            store.q("INSERT INTO account_features (user_id, feature, enabled) VALUES (?,?,?) "
                    "ON CONFLICT(user_id, feature) DO UPDATE SET enabled=excluded.enabled",
                    (owner, f, 1 if v else 0))
    return get(store, owner)


class FeaturesIn(BaseModel):
    carteira: bool | None = None
    documentos: bool | None = None
    conectores: bool | None = None
    navegador: bool | None = None


def _public(flags: dict) -> dict:
    return {"features": flags, "labels": LABELS}


def mount(app: FastAPI, *, store, current_user, csrf, require_key, owner_of) -> None:
    @app.get("/account/features")
    def a_get(user: dict = Depends(current_user)):
        return _public(get(store, user["id"]))

    @app.put("/account/features", dependencies=[Depends(csrf)])
    def a_set(body: FeaturesIn, user: dict = Depends(current_user)):
        return _public(set_many(store, user["id"], body.model_dump(exclude_none=True)))

    @app.get("/v1/features")
    def k_get(key: dict = Depends(require_key)):
        return _public(get(store, owner_of(key)))

    @app.put("/v1/features")
    def k_set(body: FeaturesIn, key: dict = Depends(require_key)):
        return _public(set_many(store, owner_of(key), body.model_dump(exclude_none=True)))
