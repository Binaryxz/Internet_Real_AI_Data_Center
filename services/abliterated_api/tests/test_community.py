"""Comunidade: código de posse, IA privada do dono, publicação e parte da receita para o criador."""

import hashlib
import json

import pytest

from test_accounts import CSRF, PW, make_key, signup
from test_api import A, Upstream, make

CODE = "bxc_codigo-de-posse-1"


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps([{"id": "ia-cafe", "base": "Qwen/Qwen3-0.6B", "system": "loja de café",
                                "metrics": {"metric": "rouge_l", "before": 0.26, "after": 0.33},
                                "claim_sha256": hashlib.sha256(CODE.encode()).hexdigest()}]))
    monkeypatch.setenv("ABLIT_FORJA_REGISTRY", str(reg))
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "5")
    return make(tmp_path, up)


def call(c, key):
    return c.post("/v1/chat/completions", headers={"authorization": f"Bearer {key}"},
                  json={"model": "ia-cafe", "messages": [{"role": "user", "content": "oi"}]})


def balance(c):
    return c.get("/account/me").json()["balance_usd"]


def test_claim_private_publish_and_revenue_share(c):
    creator = signup(c, "criadora@exemplo.com")
    kc = make_key(c)["key"]
    # antes de ter dono, nenhum cliente vê a IA
    assert call(c, kc).status_code == 404
    assert c.post("/account/models/claim", json={"code": "bxc_errado-errado"}, headers=CSRF).status_code == 404
    assert c.post("/account/models/claim", json={"code": CODE}, headers=CSRF).json() == {"id": "ia-cafe", "owner": True}
    assert call(c, kc).status_code == 200  # o dono usa a própria IA (sem parte da receita para si mesmo)
    mine = c.get("/account/models").json()
    assert mine["share"] == 0.7 and mine["models"][0]["creator_earned_usd"] == 0
    c.post("/account/logout", headers=CSRF)

    signup(c, "cliente@exemplo.com")
    kb = make_key(c)["key"]
    assert call(c, kb).status_code == 404  # privada: outra conta não vê
    assert "ia-cafe" not in [m["id"] for m in c.get("/v1/models", headers={"authorization": f"Bearer {kb}"}).json()["data"]]
    assert c.post("/account/models/claim", json={"code": CODE}, headers=CSRF).status_code == 409  # já tem dono
    assert c.post("/account/models/ia-cafe/publish", json={"published": True}, headers=CSRF).status_code == 403
    assert c.get("/public/community").json()["models"] == []
    assert c.get("/public/community/ia-cafe").status_code == 404  # privada não tem página
    c.post("/account/logout", headers=CSRF)

    c.post("/account/login", json={"email": "criadora@exemplo.com", "password": PW}, headers=CSRF)
    before = balance(c)
    pub = c.post("/account/models/ia-cafe/publish", json={"published": True, "title": "Barista",
                                                          "description": "Tira dúvidas de café"}, headers=CSRF).json()
    assert pub["published"] and pub["title"] == "Barista"
    com = c.get("/public/community").json()["models"]
    assert [m["title"] for m in com] == ["Barista"] and "creator_earned_usd" not in com[0]
    page = c.get("/public/community/ia-cafe").json()  # página própria, separada do catálogo da casa
    assert page["title"] == "Barista" and page["share"] == 0.7 and "creator_earned_usd" not in page
    assert "ia-cafe" not in [m["id"] for m in c.get("/public/models").json()]
    # cliente usa a IA publicada: paga, e 70% do valor cobrado vira saldo da criadora
    r = call(c, kb)
    assert r.status_code == 200
    cost = r.json()["usage"]["cost_usd"]
    assert balance(c) == pytest.approx(before + int(cost * 1_000_000 * 0.7) / 1_000_000)
    assert c.get("/account/models").json()["models"][0]["creator_earned_usd"] > 0
    # o operador ajusta a parte
    assert c.post("/admin/community/share", json={"share": 0.5}, headers=A).json()["share"] == 0.5
    assert c.get("/admin/community", headers=A).json()["models"][0]["owner_id"] == creator
