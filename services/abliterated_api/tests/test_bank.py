"""Banco do agente: saldo real das carteiras e dos cartões, cartão salvo sem número, emissão no Stripe Issuing."""
from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest

from test_accounts import CSRF, make_key, signup
from test_api import Upstream, make

ETH = "0x" + "a" * 40
BTC = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"
KEY = "rk_test_" + "a" * 24  # chave inventada


class World:
    """Blockchain, cotação e Stripe falsos."""

    def __init__(self):
        self.down, self.calls = set(), []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host, path = req.url.host, req.url.path
        self.calls.append((req.method, host, path, parse_qs(req.content.decode()) if host == "api.stripe.com" else None,
                           dict(req.headers)))
        if host in self.down:
            return httpx.Response(500)
        if "/address/" in path:
            return httpx.Response(200, json={"chain_stats": {"funded_txo_sum": 3_000_000, "spent_txo_sum": 1_000_000},
                                             "mempool_stats": {"funded_txo_sum": 0, "spent_txo_sum": 0}})
        if host == "ethereum-rpc.publicnode.com":
            res = [hex(2 * 10**18), hex(50 * 10**6), "0x0"]
            return httpx.Response(200, json=[{"id": x["id"], "result": res[x["id"]]} for x in json.loads(req.content)])
        if host == "api.coingecko.com":
            return httpx.Response(200, json={"bitcoin": {"usd": 100_000}, "ethereum": {"usd": 3_000}})
        if host == "api.stripe.com":
            if path.endswith("/cardholders"):
                return httpx.Response(200, json={"data": [{"id": "ich_1abc", "name": "Dona Teste"}]})
            if path.endswith("/balance"):
                return httpx.Response(200, json={"issuing": {"available": [{"amount": 12345, "currency": "usd"}]}})
            if path.endswith("/issuing/cards"):
                return httpx.Response(200, json={"id": "ic_1", "brand": "Visa", "last4": "4242", "exp_month": 3,
                                                 "exp_year": 2030, "status": "active"})
            if "/issuing/cards/" in path:
                return httpx.Response(200, json={"id": "ic_1", "status": parse_qs(req.content.decode())["status"][0]})
        return httpx.Response(404, json={})


@pytest.fixture
def world():
    return World()


@pytest.fixture
def c(tmp_path, world, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "5")
    client = make(tmp_path, Upstream())
    bank = client.app.state.bank
    bank.http = bank.prices.http = httpx.Client(transport=httpx.MockTransport(world))
    signup(client)
    return client


def add(c, coin, addr):
    assert c.post("/account/wallets", json={"coin": coin, "address": addr}, headers=CSRF).status_code == 201


def save(c, **kw):
    body = {"nickname": "Nubank", "brand": "mastercard", "last4": "1234", "exp": "08/30", **kw}
    return c.post("/account/cards", json=body, headers=CSRF)


def test_total_is_wallets_plus_cards_not_credits(c):
    assert c.get("/account/bank").json()["total_usd"] == 0  # os US$ 5 de crédito da API não entram
    add(c, "BTC", BTC), add(c, "ETH", ETH), add(c, "ETH", ETH.upper().replace("X", "x", 1))
    save(c, balance_usd=100)
    d = c.get("/account/bank").json()
    # 0,02 BTC + 2 ETH + 50 USDC; o mesmo endereço repetido conta uma vez só
    assert d["crypto_usd"] == pytest.approx(2_000 + 6_000 + 50)
    assert d["cards_usd"] == 100 and d["total_usd"] == pytest.approx(8_150) and d["partial"] == []


def test_failure_and_privacy_are_shown_not_invented(c, world):
    world.down |= {"mempool.space", "blockstream.info"}
    add(c, "BTC", BTC), add(c, "XMR", "4" + "A" * 94), add(c, "ETH", ETH)
    d = c.get("/account/bank").json()
    st = {w["coin"]: w["status"] for w in d["wallets"]}
    assert st == {"BTC": "unavailable", "XMR": "private", "ETH": "ok"}
    assert d["partial"] == ["BTC", "XMR"]


def test_bitcoin_falls_back_to_second_source(c, world):
    world.down.add("mempool.space")
    add(c, "BTC", BTC)
    assert c.get("/account/bank").json()["total_usd"] == pytest.approx(2_000)


def test_saved_card_never_takes_full_number(c):
    assert save(c).status_code == 201
    for bad in ({"number": "4242424242424242"}, {"cvc": "123"}, {"last4": "42424"},
                {"nickname": "4242 4242 4242 4242"}, {"holder": "4242424242424242"}):
        assert save(c, **bad).status_code == 422, bad
    assert "4242424242" not in json.dumps(c.app.state.store.q("SELECT * FROM account_cards"))
    cid = c.get("/account/bank").json()["cards"][0]["id"]
    assert c.patch(f"/account/cards/{cid}", json={"balance_usd": 42}, headers=CSRF).json()["balance_usd"] == 42
    assert c.delete(f"/account/cards/{cid}", headers=CSRF).json()["deleted"] is True


def test_issue_needs_issuer_then_creates_real_card(c, world):
    body = {"nickname": "Agente", "monthly_limit": 50, "request_id": "clique-0001"}
    assert c.post("/account/cards/issue", json=body, headers=CSRF).json()["detail"]["code"] == "issuer_missing"
    r = c.put("/account/card-issuer", json={"secret_key": KEY}, headers=CSRF)
    assert r.status_code == 200 and r.json()["test"] is True and KEY not in r.text
    r = c.post("/account/cards/issue", json=body, headers=CSRF)
    assert r.status_code == 201 and r.json()["last4"] == "4242" and r.json()["exp"] == "03/30"
    sent = next(x for x in world.calls if x[0] == "POST" and x[2].endswith("/issuing/cards"))
    assert sent[3]["spending_controls[spending_limits][0][amount]"] == ["5000"] and sent[3]["type"] == ["virtual"]
    assert sent[4]["idempotency-key"].endswith("clique-0001")
    c.post("/account/cards/issue", json=body, headers=CSRF)  # clique repetido
    d = c.get("/account/bank")
    assert len(d.json()["cards"]) == 1 and KEY not in d.text
    assert d.json()["issuer"]["balance"]["amount"] == 123.45
    assert d.json()["total_usd"] == 0  # chave de teste: dinheiro de mentira não soma no total
    cid = r.json()["id"]
    assert c.post(f"/account/cards/{cid}/freeze", json={"frozen": True}, headers=CSRF).json()["status"] == "inactive"
    assert c.delete("/account/card-issuer", headers=CSRF).status_code == 409
    c.delete(f"/account/cards/{cid}", headers=CSRF)
    assert world.calls[-1][3]["status"] == ["canceled"]


def test_cards_are_per_account(c):
    cid = save(c).json()["id"]
    c.post("/account/logout", headers=CSRF)
    signup(c, "outro@exemplo.com")
    assert c.get("/account/bank").json()["cards"] == []
    assert c.delete(f"/account/cards/{cid}", headers=CSRF).status_code == 404


def test_api_reads_balance_and_cards(c):
    add(c, "ETH", ETH), save(c)
    auth = {"authorization": f"Bearer {make_key(c)['key']}"}
    assert c.get("/v1/wallet/balance", headers=auth).json()["total_usd"] == pytest.approx(6_050)
    assert c.get("/v1/cards", headers=auth).json()["cards"][0]["last4"] == "1234"
    assert "2 ETH" in c.app.state.bank.summary_text(c.get("/account/me").json()["id"])
