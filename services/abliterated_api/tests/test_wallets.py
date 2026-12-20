"""Carteira: gerar (sem guardar chave), MetaMask, e o agente PROPONDO gastos que o dono aprova."""
from __future__ import annotations

import pytest

from app import wallets
from test_accounts import CSRF, make_key, signup
from test_api import Upstream, make

ETH = "0x" + "a" * 40


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "5")
    return make(tmp_path, up)


def test_generate_returns_key_once_and_stores_only_address(c):
    signup(c)
    r = c.post("/account/wallets/generate", json={"label": "minha"}, headers=CSRF)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["private_key"].startswith("0x") and len(body["private_key"]) == 66
    assert body["address"].startswith("0x")
    # a listagem NÃO devolve chave privada
    rows = c.get("/account/wallets").json()
    gen = next(w for w in rows if w["kind"] == "generated")
    assert gen["address"] == body["address"]
    assert "private_key" not in gen
    # e a tabela não tem sequer uma coluna de chave privada
    store = c.app.state.store
    cols = {r[1].lower() for r in store.q("PRAGMA table_info(account_wallets)")}
    assert not any("priv" in col or "secret" in col for col in cols)


def test_metamask_connect_validates_address(c):
    signup(c)
    assert c.post("/account/wallets/metamask", json={"address": "nope"}, headers=CSRF).status_code == 422
    r = c.post("/account/wallets/metamask", json={"address": ETH}, headers=CSRF)
    assert r.status_code == 201 and r.json()["kind"] == "metamask"


def test_agent_tools_propose_send_and_card_pending(c):
    uid = signup(c)
    store = c.app.state.store
    tools, call = wallets.account_wallet_tools(store, uid)
    assert {t["nome"] for t in tools} == {"carteira_listar", "carteira_enviar", "cartao_gastar"}
    assert "Nenhuma" in call("carteira_listar", {})
    # propor envio cripto
    out = call("carteira_enviar", {"moeda": "ETH", "para": ETH, "valor": 0.5, "nota": "teste"})
    assert "AGUARDANDO APROVAÇÃO" in out
    # endereço inválido não cria pedido
    assert "inválido" in call("carteira_enviar", {"moeda": "ETH", "para": "x", "valor": 1})
    # propor compra no cartão
    assert "AGUARDANDO APROVAÇÃO" in call("cartao_gastar", {"valor": 30, "estabelecimento": "Loja X"})
    reqs = c.get("/account/wallet/requests").json()
    assert len(reqs) == 2
    assert {r["type"] for r in reqs} == {"send", "card"}
    assert all(r["status"] == "pending" and r["source"] == "agent" for r in reqs)


def test_owner_approves_and_rejects(c):
    uid = signup(c)
    store = c.app.state.store
    _, call = wallets.account_wallet_tools(store, uid)
    call("cartao_gastar", {"valor": 10, "estabelecimento": "A"})
    call("cartao_gastar", {"valor": 20, "estabelecimento": "B"})
    reqs = c.get("/account/wallet/requests").json()
    a, b = reqs[0]["id"], reqs[1]["id"]
    assert c.post(f"/account/wallet/requests/{a}/approve", json={"tx_hash": "0xabc"}, headers=CSRF).status_code == 200
    assert c.post(f"/account/wallet/requests/{b}/reject", json={}, headers=CSRF).status_code == 200
    # aprovar de novo → 409 (já decidido)
    assert c.post(f"/account/wallet/requests/{a}/approve", json={}, headers=CSRF).status_code == 409
    after = {r["id"]: r for r in c.get("/account/wallet/requests").json()}
    assert after[a]["status"] == "approved" and after[a]["tx_hash"] == "0xabc"
    assert after[b]["status"] == "rejected"


def test_api_send_and_card_propose_pending(c):
    signup(c)
    k = make_key(c, credits_usd=5)
    auth = {"authorization": f"Bearer {k['key']}"}
    r = c.post("/v1/wallet/send", json={"coin": "ETH", "to": ETH, "amount": 1.0}, headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "pending"
    r2 = c.post("/v1/card/charge", json={"amount": 5, "merchant": "SaaS"}, headers=auth)
    assert r2.status_code == 200 and r2.json()["status"] == "pending"
    # endereço inválido é barrado
    assert c.post("/v1/wallet/send", json={"coin": "ETH", "to": "x", "amount": 1}, headers=auth).status_code == 422
    assert len(c.get("/account/wallet/requests").json()) == 2


def test_card_config_roundtrip(c):
    signup(c)
    assert c.get("/account/card").json()["configured"] is False
    c.post("/account/card", json={"provider": "Holyheld", "note": "cartão do agente"}, headers=CSRF)
    got = c.get("/account/card").json()
    assert got["provider"] == "Holyheld" and got["configured"] is True
