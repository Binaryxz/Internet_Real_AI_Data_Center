"""Contas sem email (número) e pagamentos por cartão, Bitcoin e Monero, com provedores falsos."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

from app.payments import Stripe, btc_address, parse_xpub
from test_api import A, Upstream, make

CSRF = {"x-bx-csrf": "1"}
TERMS = {"accept_terms": True, "over_18": True}
# vetor oficial do BIP84 (mnemônico "abandon ... about")
ZPUB = "zpub6rFR7y4Q2AijBEqTUquhVz398htDFrtymD9xYYfG1m4wAcvPhXNfE3EfH1r1ADqtfSdVCToUG868RvUUkgDKf31mGDtKsAYz2oz2AGutZYs"
XMR_ADDR = "4" + "4" * 94
XMR_VIEW = "ab" * 32


@pytest.fixture
def c(tmp_path):
    return make(tmp_path, Upstream())


def create(c):
    r = c.post("/account/create", json=TERMS, headers=CSRF)
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ conta por número
def test_account_number_signup_and_login(c):
    assert c.get("/public/info").json()["anon_signup"] is True
    acc = create(c)
    digits = acc["account"].replace(" ", "")
    assert len(digits) == 16 and digits.isdigit() and acc["account"].count(" ") == 3
    me = c.get("/account/me").json()
    assert me["email"] is None and me["account_hint"] == f"•••• {digits[-4:]}"
    c.post("/account/logout", headers=CSRF)
    assert c.get("/account/me").status_code == 401
    assert c.post("/account/login", json={"account": "0000 0000 0000 0000"}, headers=CSRF).status_code == 401
    r = c.post("/account/login", json={"account": acc["account"]}, headers=CSRF)  # com espaços
    assert r.status_code == 200 and r.json()["id"] == acc["id"]
    assert c.get("/account/me").json()["id"] == acc["id"]
    # chaves e saldo funcionam como em qualquer conta
    assert c.post("/account/keys", json={"name": "k"}, headers=CSRF).status_code == 201


def test_account_number_is_not_stored_in_clear(c, tmp_path):
    acc = create(c)
    digits = acc["account"].replace(" ", "")
    raw = (tmp_path / "ablit.db").read_bytes()
    assert digits.encode() not in raw and hashlib.sha256(digits.encode()).hexdigest().encode() not in raw


def test_account_create_rules(c, tmp_path, monkeypatch):
    assert c.post("/account/create", json=TERMS).status_code == 403  # sem CSRF
    assert c.post("/account/create", json={**TERMS, "over_18": False}, headers=CSRF).status_code == 422
    for _ in range(10):
        create(c)
    r = c.post("/account/create", json=TERMS, headers=CSRF)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "too_many_accounts"
    monkeypatch.setenv("ABLIT_ANON_SIGNUP", "0")
    c2 = make(tmp_path / "x", Upstream())
    assert c2.post("/account/create", json=TERMS, headers=CSRF).status_code == 403


def test_login_by_number_is_throttled(c):
    for _ in range(5):
        assert c.post("/account/login", json={"account": "1234123412341234"}, headers=CSRF).status_code == 401
    assert c.post("/account/login", json={"account": "1234123412341234"}, headers=CSRF).status_code == 429


# ------------------------------------------------------------------ Bitcoin: derivação
def test_btc_bip84_vectors_and_rejections():
    assert btc_address(ZPUB, 0) == "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu"
    assert btc_address(ZPUB, 1) == "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"
    with pytest.raises(ValueError):
        parse_xpub(ZPUB[:-1] + "t")  # checksum
    with pytest.raises(ValueError, match="privada"):
        # zprv do mesmo vetor: chave privada nunca é aceita
        parse_xpub("zprvAdG4iTXWBoARxkkzNpNh8r6Qag3irQB8PzEMkAFeTRXxHpbF9z4QgEvBRmfvqWvGp42t42nvgGpNgYSJA9iefm1yYNZKEm7z6qUWCroSQnE")


def test_stripe_signature():
    secret, body = "whsec_teste", b'{"type":"x"}'
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert Stripe.verify(body, f"t={ts},v1={sig}", secret)["type"] == "x"
    with pytest.raises(ValueError):
        Stripe.verify(body, f"t={ts},v1={'0' * 64}", secret)
    with pytest.raises(ValueError):
        Stripe.verify(body, f"t={int(ts) - 1000},v1={sig}", secret)


# ------------------------------------------------------------------ faturas
class FakePrices:
    def __init__(self):
        self.p = {"bitcoin": 50_000.0, "monero": 200.0}

    def usd(self, m):
        return self.p[m]


class FakeChain:
    def __init__(self):
        self.by = {}

    def received(self, addr, min_conf):
        return self.by.get(addr, (0, 0))


class FakeStripe:
    def __init__(self):
        self.paid = {}

    def create(self, secret, usd, iid, success, cancel):
        assert secret == "sk_test_x" and success.endswith("/abliterated#/console/creditos")
        return f"cs_{iid}", f"https://checkout.stripe.com/c/{iid}"

    def paid_cents(self, secret, sid):
        return self.paid.get(sid, 0)


class FakeWallet:
    def __init__(self):
        self.n, self.by, self.cfg = 0, {}, {}

    def configure(self, cfg):
        self.cfg = cfg

    def ensure(self):
        pass

    def new_address(self, label):
        self.n += 1
        return f"8sub{self.n}", self.n

    def received(self, index, min_conf):
        return self.by.get(index, (0, 0))

    def status(self):
        return {"state": "no ar"}


@pytest.fixture
def pay(c):
    p = c.app.state.payments
    p.prices, p.chain, p.stripe, p.wallet = FakePrices(), FakeChain(), FakeStripe(), FakeWallet()
    r = c.post("/admin/payments", headers=A, json={
        "stripe_secret": "sk_test_x", "stripe_webhook_secret": "whsec_y", "btc_xpub": ZPUB,
        "xmr_address": XMR_ADDR, "xmr_view_key": XMR_VIEW, "btc_confirmations": 1})
    assert r.status_code == 200, r.text
    return p


def balance(c):
    return c.get("/account/me").json()["balance_usd"]


def test_admin_config_never_returns_secrets(c, pay):
    cfg = c.get("/admin/payments", headers=A).json()
    assert cfg["enabled"] == {"card": True, "bitcoin": True, "monero": True}
    text = json.dumps(cfg)
    assert "sk_test_x" not in text and "whsec_y" not in text and XMR_VIEW not in text
    assert cfg["stripe_secret"] == "configurado" and cfg["btc_xpub"] == ZPUB
    assert c.get("/admin/payments").status_code == 401
    bad = c.post("/admin/payments", headers=A, json={"btc_xpub": "xpubquebrada"})
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "bad_xpub"
    assert c.get("/public/payments").json()["methods"]["monero"] is True


def test_method_disabled_without_config(c):
    create(c)
    assert c.get("/public/payments").json()["methods"] == {"card": False, "bitcoin": False, "monero": False}
    r = c.post("/account/invoices", json={"method": "bitcoin", "usd": 10}, headers=CSRF)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "method_disabled"


def test_bitcoin_invoice_flow(c, pay):
    create(c)
    inv = c.post("/account/invoices", json={"method": "bitcoin", "usd": 25}, headers=CSRF).json()
    assert inv["address"] == "bc1qcr8te4kr609gcawutmrza0j4xv80jy8z306fyu" and inv["coin"] == "BTC"
    assert inv["amount"] == "0.0005" and inv["uri"] == f"bitcoin:{inv['address']}?amount=0.0005"
    svg = base64.b64decode(inv["qr"].split(",", 1)[1]).decode()  # QR do pagamento com o logo da rede
    assert inv["qr"].startswith("data:image/svg+xml;base64,") and "#F7931A" in svg
    second = c.post("/account/invoices", json={"method": "bitcoin", "usd": 10}, headers=CSRF).json()
    assert second["address"] == "bc1qnjg0jd8228aq7egyzacy8cys3knf9xvrerkf9g"  # endereço novo por fatura
    pay.chain.by[inv["address"]] = (0, 50_000)  # no mempool
    assert c.get(f"/account/invoices/{inv['id']}").json()["status"] == "detected" and balance(c) == 0
    pay.chain.by[inv["address"]] = (50_000, 0)  # confirmou
    got = c.get(f"/account/invoices/{inv['id']}").json()
    assert got["status"] == "paid" and got["credited_usd"] == 25 and balance(c) == 25
    c.get(f"/account/invoices/{inv['id']}")  # conferir de novo não credita duas vezes
    assert balance(c) == 25
    pay.chain.by[inv["address"]] = (60_000, 0)  # mandou mais depois: entra pela cotação travada
    c.get(f"/account/invoices/{inv['id']}")
    assert balance(c) == pytest.approx(30)
    ledger = c.get("/account/topups").json()["ledger"]
    assert any(e["ref"] == f"BTC {inv['id']}" for e in ledger)


def test_plans_catalog_is_public(c):
    plans = {p["id"]: p for p in c.get("/public/plans").json()["plans"]}
    assert plans["passe_dia"]["price_usd"] == 10 and plans["passe_dia"]["credit_usd"] == 12
    assert plans["dev_mes"]["price_usd"] == 20 and plans["dev_mes"]["credit_usd"] == 25
    assert plans["dev_mes"]["bonus_usd"] == 5


def test_plan_bundle_credits_price_plus_bonus_once(c, pay):
    create(c)
    # pacote Dev: paga US$ 20 (o usd é forçado pro preço do plano) e recebe US$ 25 em crédito
    inv = c.post("/account/invoices", json={"method": "bitcoin", "usd": 999, "plan": "dev_mes"}, headers=CSRF).json()
    assert inv["usd"] == 20  # preço do pacote, não o que o cliente mandou
    pay.chain.by[inv["address"]] = (40_000, 0)  # US$ 20 a US$ 50k/BTC = 40 000 sats, confirmado
    got = c.get(f"/account/invoices/{inv['id']}").json()
    assert got["status"] == "paid" and balance(c) == pytest.approx(25)  # 20 pagos + 5 de bônus
    c.get(f"/account/invoices/{inv['id']}")  # conferir de novo não credita o bônus duas vezes
    assert balance(c) == pytest.approx(25)
    assert c.post("/account/invoices", json={"method": "bitcoin", "usd": 10, "plan": "inexistente"},
                  headers=CSRF).status_code == 422


def test_bitcoin_partial_after_expiry_and_late_rate(c, pay):
    create(c)
    inv = c.post("/account/invoices", json={"method": "bitcoin", "usd": 20}, headers=CSRF).json()  # 40 000 sats
    pay.chain.by[inv["address"]] = (20_000, 0)
    c.get(f"/account/invoices/{inv['id']}")
    assert balance(c) == 0  # parcial dentro do prazo: espera o resto
    pay.store.q("UPDATE invoices SET expires=? WHERE id=?", (time.time() - 1, inv["id"]))
    got = c.get(f"/account/invoices/{inv['id']}").json()
    assert got["status"] == "partial" and balance(c) == pytest.approx(10)  # visto no prazo: cotação travada
    # outra fatura paga só depois de vencer: cotação do momento
    late = c.post("/account/invoices", json={"method": "bitcoin", "usd": 20}, headers=CSRF).json()
    pay.store.q("UPDATE invoices SET expires=? WHERE id=?", (time.time() - 1, late["id"]))
    assert c.get(f"/account/invoices/{late['id']}").json()["status"] == "expired"
    pay.prices.p["bitcoin"] = 100_000.0
    pay.chain.by[late["address"]] = (40_000, 0)
    c.get(f"/account/invoices/{late['id']}")
    assert balance(c) == pytest.approx(10 + 40)


def test_monero_invoice_flow(c, pay):
    create(c)
    inv = c.post("/account/invoices", json={"method": "monero", "usd": 50}, headers=CSRF).json()
    assert inv["coin"] == "XMR" and inv["amount"] == "0.25" and inv["address"] == "8sub1"
    assert inv["uri"] == "monero:8sub1?tx_amount=0.25"
    assert "#FF6600" in base64.b64decode(inv["qr"].split(",", 1)[1]).decode()
    pay.wallet.by[1] = (250_000_000_000, 0)
    assert c.get(f"/account/invoices/{inv['id']}").json()["status"] == "paid" and balance(c) == 50


def test_card_invoice_and_webhook(c, pay):
    create(c)
    inv = c.post("/account/invoices", json={"method": "card", "usd": 15}, headers=CSRF).json()
    assert inv["url"].startswith("https://checkout.stripe.com/") and inv["status"] == "open"
    assert c.get(f"/account/invoices/{inv['id']}").json()["status"] == "open"
    pay.stripe.paid[f"cs_{inv['id']}"] = 1500
    body = json.dumps({"type": "checkout.session.completed",
                       "data": {"object": {"metadata": {"invoice": inv["id"]}}}}).encode()
    ts = str(int(time.time()))
    sig = hmac.new(b"whsec_y", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert c.post("/payments/stripe/webhook", content=body, headers={"stripe-signature": f"t={ts},v1=bad"}).status_code == 400
    r = c.post("/payments/stripe/webhook", content=body, headers={"stripe-signature": f"t={ts},v1={sig}"})
    assert r.status_code == 200 and balance(c) == 15
    c.post("/payments/stripe/webhook", content=body, headers={"stripe-signature": f"t={ts},v1={sig}"})
    c.get(f"/account/invoices/{inv['id']}")
    assert balance(c) == 15  # webhook repetido e consulta não creditam de novo


def test_invoices_are_private_and_limited(c, pay):
    create(c)
    inv = c.post("/account/invoices", json={"method": "monero", "usd": 10}, headers=CSRF).json()
    for _ in range(4):
        c.post("/account/invoices", json={"method": "monero", "usd": 10}, headers=CSRF)
    r = c.post("/account/invoices", json={"method": "monero", "usd": 10}, headers=CSRF)
    assert r.status_code == 429
    c.post("/account/logout", headers=CSRF)
    create(c)
    assert c.get(f"/account/invoices/{inv['id']}").status_code == 404
    assert c.get("/account/invoices").json() == []
    assert len(c.get("/admin/invoices", headers=A).json()) == 5


def test_poller_credits_without_the_customer_page(c, pay):
    create(c)
    inv = c.post("/account/invoices", json={"method": "bitcoin", "usd": 25}, headers=CSRF).json()
    pay.chain.by[inv["address"]] = (50_000, 0)
    pay.poll_once()
    assert balance(c) == 25


# ------------------------------------------------------------------ endereço fixo
BTC_FIXED = "bc1qrkpn0u74d5dck299aneyuwylmftq8esqha9e87"
XMR_SUB = "8" + "5" * 94


class ExactChain(FakeChain):
    def __init__(self):
        super().__init__()
        self.txs = []  # (txid, address, amount, confirmed)

    def find_exact(self, address, amount, since, min_conf, taken):
        for txid, a, v, ok in self.txs:
            if a == address and v == amount and txid not in taken:
                return (amount, 0, txid) if ok else (0, amount, txid)
        return 0, 0, None


@pytest.fixture
def fixed(c):
    p = c.app.state.payments
    p.prices, p.chain, p.wallet = FakePrices(), ExactChain(), FakeWallet()
    r = c.post("/admin/payments", headers=A, json={"btc_address": BTC_FIXED, "xmr_address": XMR_SUB})
    assert r.status_code == 200, r.text
    assert r.json()["modes"] == {"bitcoin": "static", "monero": "manual"}
    return p


def test_fixed_bitcoin_address_unique_amounts(c, fixed):
    create(c)
    a = c.post("/account/invoices", json={"method": "bitcoin", "usd": 25}, headers=CSRF).json()
    b = c.post("/account/invoices", json={"method": "bitcoin", "usd": 25}, headers=CSRF).json()
    assert a["address"] == b["address"] == BTC_FIXED and a["mode"] == "static"
    sa, sb = round(float(a["amount"]) * 1e8), round(float(b["amount"]) * 1e8)
    assert sa != sb and 50_000 < sa <= 60_000  # 0,0005 BTC + valor único
    fixed.chain.txs.append(("tx_b", BTC_FIXED, sb, False))
    assert c.get(f"/account/invoices/{b['id']}").json()["status"] == "detected"
    assert c.get(f"/account/invoices/{a['id']}").json()["status"] == "open"  # valor de outra fatura não conta
    fixed.chain.txs[0] = ("tx_b", BTC_FIXED, sb, True)
    assert c.get(f"/account/invoices/{b['id']}").json()["status"] == "paid" and balance(c) == pytest.approx(25)


def test_fixed_monero_is_confirmed_by_operator(c, fixed):
    create(c)
    inv = c.post("/account/invoices", json={"method": "monero", "usd": 50}, headers=CSRF).json()
    assert inv["address"] == XMR_SUB and inv["mode"] == "manual" and float(inv["amount"]) > 0.25
    assert c.get(f"/account/invoices/{inv['id']}").json()["status"] == "open" and balance(c) == 0
    fixed.poll_once()
    assert balance(c) == 0
    r = c.post(f"/admin/invoices/{inv['id']}/credit", headers=A, json={})
    assert r.status_code == 200 and r.json()["status"] == "paid" and balance(c) == 50
    assert c.post(f"/admin/invoices/{inv['id']}/credit", headers=A, json={}).status_code == 409
    assert c.post(f"/admin/invoices/{inv['id']}/credit", json={}).status_code == 401


def test_view_key_needs_primary_address(c):
    r = c.post("/admin/payments", headers=A, json={"xmr_address": XMR_SUB, "xmr_view_key": XMR_VIEW})
    assert r.status_code == 422
    assert c.post("/admin/payments", headers=A, json={"btc_address": "nao-e-endereco"}).status_code == 422
