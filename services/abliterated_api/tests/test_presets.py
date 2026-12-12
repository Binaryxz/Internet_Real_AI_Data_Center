"""Presets prontos: instalar cria o prompt e a base de RAG na conta."""
from __future__ import annotations

from test_api import A, new_key
from test_accounts import CSRF, signup

import pytest


@pytest.fixture
def up():
    from test_api import Upstream
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "1")
    from test_api import make
    return make(tmp_path, up)


def test_catalog_lists_pentester(c):
    _, auth = new_key(c)
    cat = c.get("/v1/presets", headers=auth).json()["data"]
    p = next(x for x in cat if x["slug"] == "pentester")
    assert p["variables"] == ["empresa"] and len(p["files"]) >= 3 and "autoriza" in p["note"].lower()


def test_install_creates_prompt_and_rag(c, up):
    _, auth = new_key(c)
    r = c.post("/v1/presets/pentester/install", headers=auth)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["files"] >= 3 and d["prompt"]["variables"] == ["empresa"]
    pid, kb = d["prompt"]["id"], d["collection_id"]
    assert d["prompt"]["collection_ids"] == [kb]
    # o prompt instalado funciona no chat, e a base responde
    r = c.post("/v1/chat/completions", headers=auth, json={
        "model": "qwen3.8-binary-27b", "prompt_id": pid, "variables": {"empresa": "ACME"},
        "messages": [{"role": "user", "content": "comando nmap para varrer a rede"}]})
    assert r.status_code == 200, r.text
    sys_ = up.calls[-1]["body"]["messages"][0]["content"]
    assert sys_.startswith("Você é um assistente de testes de intrusão") and "ACME" in sys_
    assert r.json()["rag_sources"]  # trouxe trechos da base
    # a base é editável pela conta (é dela agora)
    files = c.get(f"/v1/rag/collections/{kb}/files", headers=auth).json()["data"]
    assert any("nmap" in f["filename"] or "ferramentas" in f["filename"] for f in files)


def test_install_from_console_and_unknown_preset(c):
    signup(c)
    assert c.post("/account/presets/pentester/install").status_code == 403  # csrf
    r = c.post("/account/presets/pentester/install", headers=CSRF)
    assert r.status_code == 200 and r.json()["files"] >= 3
    assert c.get("/account/prompts").json()[0]["name"] == "Pentester"
    assert c.post("/account/presets/naoexiste/install", headers=CSRF).status_code == 404
