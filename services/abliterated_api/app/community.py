"""Modelos da comunidade: IAs criadas na Forja, com dono, publicação e parte da receita.

Fluxo: a Forja registra a IA e mostra um código de posse ao criador (o registro guarda só o
hash). O criador cola o código em "Minhas IAs" e passa a ser o dono: só as chaves dele usam a
IA. Ao publicar, ela entra na aba Comunidade para todos, e cada uso por outra conta credita ao
criador a parte configurada do valor cobrado (o débito e o crédito acontecem em main.run_chat).
"""

from __future__ import annotations

import hashlib
import time

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

MICRO = 1_000_000
SOURCE_KEYS = ("name", "source", "ref", "url", "license", "commercial", "weight")


def data_license(sources: list | None) -> str:
    """liberada: todos os dados permitem uso comercial; não comercial: algum proíbe; a confirmar: alguma desconhecida."""
    vals = [s.get("commercial") for s in sources or [] if isinstance(s, dict)]
    if False in vals:
        return "não comercial"
    return "a confirmar" if None in vals else "liberada"


class ClaimIn(BaseModel):
    code: str = Field(min_length=8, max_length=80)


class PublishIn(BaseModel):
    published: bool
    title: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=600)


class ShareIn(BaseModel):
    share: float = Field(ge=0, le=0.95)


class OwnerIn(BaseModel):
    account_id: str = Field(min_length=4, max_length=40)


def mount(app: FastAPI, *, store, models, sync_models, current_user, csrf, require_admin) -> None:
    com = app.state.community
    adm = [Depends(require_admin)]

    def forja_model(mid: str) -> dict:
        sync_models()
        m = models.get(mid)
        if m is None or not m.get("forja"):
            raise HTTPException(404, {"code": "model_not_found"})
        return m

    def stats(mid: str) -> dict:
        r = store.q("SELECT COALESCE(SUM(ok),0), COALESCE(SUM(cost_micro),0) FROM usage_daily WHERE model=?", (mid,))[0]
        earned = store.q("SELECT COALESCE(SUM(micro),0) FROM ledger WHERE kind='revenue_share' AND ref=?", (mid,))[0][0]
        return {"calls": r[0], "revenue_usd": r[1] / MICRO, "creator_earned_usd": earned / MICRO}

    def card(mid: str, row: tuple | None, mine: bool = False) -> dict:
        m = models.get(mid) or {}
        title, desc, published, published_at = (row or (None, None, 0, None))
        out = {"id": mid, "title": title or mid, "description": desc or "", "base": m.get("base"),
               "measured": app.state.bench.measured().get(mid),
               "eval": m.get("metrics"), "pricing_usd_per_mtok": m.get("price"), "published": bool(published),
               "published_at": published_at, **stats(mid),
               "data_sources": [{k: s.get(k) for k in SOURCE_KEYS} for s in m.get("data_sources") or []
                                if isinstance(s, dict)],
               "data_license": data_license(m.get("data_sources"))}
        if mine:
            out["instructions"] = m.get("system") or ""  # as instruções com que a IA foi treinada: só o dono vê
        else:
            out.pop("creator_earned_usd")
        return out

    # -- conta: minhas IAs
    @app.post("/account/models/claim", dependencies=[Depends(csrf)])
    def claim(body: ClaimIn, user: dict = Depends(current_user)):
        sync_models()
        h = hashlib.sha256(body.code.strip().encode()).hexdigest()
        mid = next((k for k, m in models.items() if m.get("forja") and m.get("claim_sha256") == h), None)
        if mid is None:
            raise HTTPException(404, {"code": "claim_not_found"})
        owner, _ = com["row"](mid)
        if owner and owner != user["id"]:
            raise HTTPException(409, {"code": "already_claimed"})
        store.q("INSERT INTO community (model_id, owner_id, claimed) VALUES (?,?,?) "
                "ON CONFLICT(model_id) DO UPDATE SET owner_id=excluded.owner_id", (mid, user["id"], time.time()))
        return {"id": mid, "owner": True}

    @app.get("/account/models")
    def my_models(user: dict = Depends(current_user)):
        sync_models()
        rows = store.q("SELECT model_id, title, description, published, published_at FROM community WHERE owner_id=?",
                       (user["id"],))
        return {"share": com["share"](), "models": [card(r[0], r[1:], mine=True) for r in rows if r[0] in models]}

    @app.post("/account/models/{mid}/publish", dependencies=[Depends(csrf)])
    def publish(mid: str, body: PublishIn, user: dict = Depends(current_user)):
        m = forja_model(mid)
        owner, _ = com["row"](mid)
        if owner != user["id"]:
            raise HTTPException(403, {"code": "not_owner"})
        if body.published and data_license(m.get("data_sources")) == "não comercial":
            bad = [s.get("ref") or s.get("name") for s in m.get("data_sources") or [] if s.get("commercial") is False]
            raise HTTPException(409, {"code": "license_noncommercial",
                                      "message": "esta IA foi treinada com dados de licença não comercial "
                                                 f"({', '.join(map(str, bad))}) e a comunidade tem receita. "
                                                 "Retreine sem esses dados para publicar."})
        store.q("UPDATE community SET published=?, title=COALESCE(?, title), description=COALESCE(?, description), "
                "published_at=CASE WHEN ? THEN COALESCE(published_at, ?) ELSE published_at END WHERE model_id=?",
                (int(body.published), body.title, body.description, int(body.published), time.time(), mid))
        r = store.q("SELECT title, description, published, published_at FROM community WHERE model_id=?", (mid,))[0]
        return card(mid, r, mine=True)

    # -- público: aba Comunidade
    @app.get("/public/community")
    def public_community():
        sync_models()
        rows = store.q("SELECT model_id, title, description, published, published_at FROM community WHERE published=1 "
                       "ORDER BY published_at DESC")
        return {"share": com["share"](), "models": [card(r[0], r[1:]) for r in rows if r[0] in models]}

    @app.get("/public/community/{mid}")
    def public_community_model(mid: str):
        """Página própria de uma IA publicada (separada do catálogo da casa)."""
        sync_models()
        r = store.q("SELECT title, description, published, published_at FROM community WHERE model_id=? AND published=1",
                    (mid,))
        if not r or mid not in models:
            raise HTTPException(404, {"code": "model_not_found"})
        return {"share": com["share"](), **card(mid, r[0])}

    # -- operador
    @app.get("/admin/community", dependencies=adm)
    def admin_community():
        sync_models()
        rows = {r[0]: r for r in store.q("SELECT model_id, owner_id, published FROM community")}
        return {"share": com["share"](), "models": [
            {"id": k, "owner_id": (rows.get(k) or (None, None))[1], "published": bool((rows.get(k) or (0, 0, 0))[2]),
             **stats(k)} for k, m in models.items() if m.get("forja")]}

    @app.post("/admin/community/share", dependencies=adm)
    def admin_share(body: ShareIn):
        store.q("INSERT INTO settings VALUES ('community_share', ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (str(body.share),))
        return {"share": com["share"]()}

    @app.post("/admin/community/{mid}/owner", dependencies=adm)
    def admin_owner(mid: str, body: OwnerIn):
        """Para IAs registradas antes do código de posse existir."""
        forja_model(mid)
        if not store.q("SELECT 1 FROM users WHERE id=?", (body.account_id,)):
            raise HTTPException(404, {"code": "account_not_found"})
        store.q("INSERT INTO community (model_id, owner_id, claimed) VALUES (?,?,?) "
                "ON CONFLICT(model_id) DO UPDATE SET owner_id=excluded.owner_id", (mid, body.account_id, time.time()))
        return {"id": mid, "owner_id": body.account_id}
