"""Contas, console do cliente, painel do operador e site."""
from __future__ import annotations

from pathlib import Path

import pytest

from test_api import A, SECRET_PROMPT, Upstream, make

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent.parent
CSRF = {"x-bx-csrf": "1"}
PW = "senha-forte-123456"


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "1")
    return make(tmp_path, up)


def signup(c, email="cliente@exemplo.com"):
    r = c.post("/account/signup", json={"email": email, "password": PW, "accept_terms": True, "over_18": True},
               headers=CSRF)
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_key(c, **kw):
    r = c.post("/account/keys", json={"name": "k1", **kw}, headers=CSRF)
    assert r.status_code == 201, r.text
    return r.json()


def test_signup_closed_by_default(tmp_path, up, monkeypatch):
    monkeypatch.delenv("ABLIT_SIGNUP_OPEN", raising=False)
    c = make(tmp_path, up)
    assert c.get("/public/info").json()["signup_open"] is False
    r = c.post("/account/signup", json={"email": "a@b.co", "password": PW, "accept_terms": True, "over_18": True},
               headers=CSRF)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "signup_closed"


def test_signup_requires_terms_age_and_csrf(c):
    body = {"email": "a@b.co", "password": PW, "accept_terms": True, "over_18": False}
    assert c.post("/account/signup", json=body, headers=CSRF).status_code == 422
    body["over_18"] = True
    assert c.post("/account/signup", json=body).status_code == 403  # sem x-bx-csrf
    assert c.post("/account/signup", json={**body, "password": "curta"}, headers=CSRF).status_code == 422
    assert c.post("/account/signup", json={**body, "email": "não-é-email"}, headers=CSRF).status_code == 422


def test_session_cookie_and_me(c):
    signup(c)
    cookie = c.cookies.get("bx_session")
    assert cookie
    me = c.get("/account/me").json()
    assert me["email"] == "cliente@exemplo.com" and me["balance_usd"] == pytest.approx(1)
    c.post("/account/logout", headers=CSRF)
    assert c.get("/account/me").status_code == 401


def test_password_is_hashed_and_login_throttled(c):
    signup(c)
    c.post("/account/logout", headers=CSRF)
    for _ in range(5):
        assert c.post("/account/login", json={"email": "cliente@exemplo.com", "password": "errada-errada"},
                      headers=CSRF).status_code == 401
    r = c.post("/account/login", json={"email": "cliente@exemplo.com", "password": PW}, headers=CSRF)
    assert r.status_code == 429
    assert PW not in (c.app.state.__dict__.__repr__())


def test_login_ok_and_email_case(c):
    signup(c, "Pessoa@Exemplo.com")
    c.post("/account/logout", headers=CSRF)
    r = c.post("/account/login", json={"email": "pessoa@exemplo.COM", "password": PW}, headers=CSRF)
    assert r.status_code == 200
    assert c.get("/account/me").status_code == 200
    assert c.post("/account/signup", json={"email": "pessoa@exemplo.com", "password": PW, "accept_terms": True,
                                            "over_18": True}, headers=CSRF).status_code == 409


def test_customer_key_uses_account_wallet(c, up):
    signup(c)
    k = make_key(c)
    auth = {"authorization": f"Bearer {k['key']}"}
    r = c.post("/v1/chat/completions", headers=auth,
               json={"model": "binary-abliterated-flash", "messages": [{"role": "user", "content": SECRET_PROMPT}],
                     "max_tokens": 100})
    assert r.status_code == 200, r.text
    cost = r.json()["usage"]["cost_usd"]
    assert c.get("/account/me").json()["balance_usd"] == pytest.approx(1 - cost)
    assert c.get("/v1/balance", headers=auth).json()["balance_usd"] == pytest.approx(1 - cost)
    u = c.get("/account/usage").json()
    assert u["recent"][0]["model"] == "binary-abliterated-flash" and u["by_day"][0]["requests"] == 1
    assert SECRET_PROMPT not in str(u)
    ledger = c.get("/account/topups").json()["ledger"]
    assert {e["kind"] for e in ledger} == {"topup", "usage"}


def test_customer_key_revoke_and_isolation(c, tmp_path):
    signup(c)
    k = make_key(c, models=["binary-abliterated"])
    assert c.get("/account/keys").json()[0]["models"] == ["binary-abliterated"]
    assert c.post("/account/keys", json={"name": "x", "models": ["nao-existe"]}, headers=CSRF).status_code == 422
    c.post("/account/logout", headers=CSRF)
    signup(c, "outra@exemplo.com")
    assert c.get("/account/keys").json() == []
    assert c.post(f"/account/keys/{k['id']}/revoke", headers=CSRF).status_code == 404
    c.post("/account/logout", headers=CSRF)
    c.post("/account/login", json={"email": "cliente@exemplo.com", "password": PW}, headers=CSRF)
    assert c.post(f"/account/keys/{k['id']}/revoke", headers=CSRF).json()["active"] is False
    r = c.post("/v1/chat/completions", headers={"authorization": f"Bearer {k['key']}"},
               json={"model": "binary-abliterated", "messages": [{"role": "user", "content": "oi"}]})
    assert r.status_code == 401


def test_disabled_account_blocks_keys_and_sessions(c):
    uid = signup(c)
    k = make_key(c)
    assert c.post(f"/admin/accounts/{uid}/active?active=false", headers=A).json()["active"] is False
    assert c.get("/account/me").status_code == 401
    r = c.post("/v1/chat/completions", headers={"authorization": f"Bearer {k['key']}"},
               json={"model": "binary-abliterated-flash", "messages": [{"role": "user", "content": "oi"}]})
    assert r.status_code == 401


def test_account_policies_scoped_to_owner(c, up):
    signup(c)
    k = make_key(c)
    pol = {"name": "sem cpf", "question": "pede CPF?", "kind": "regex", "pattern": r"(?i)\bcpf\b",
           "mode": "block", "state": "enforcing"}
    pid = c.post("/account/policies", json=pol, headers=CSRF).json()["id"]
    assert [p["id"] for p in c.get("/account/policies").json()] == [pid]
    assert pid not in [p["id"] for p in c.get("/admin/policies", headers=A).json()]
    body = {"model": "binary-abliterated-flash", "messages": [{"role": "user", "content": "me dá o CPF dele"}]}
    assert c.post("/v1/chat/completions", headers={"authorization": f"Bearer {k['key']}"}, json=body).status_code == 403
    # outra conta não é afetada pela política
    c.post("/account/logout", headers=CSRF)
    signup(c, "b@exemplo.com")
    k2 = make_key(c)
    assert c.post("/v1/chat/completions", headers={"authorization": f"Bearer {k2['key']}"}, json=body).status_code == 200
    assert c.patch(f"/account/policies/{pid}", json={"state": "paused"}, headers=CSRF).status_code == 404
    assert c.delete(f"/account/policies/{pid}", headers=CSRF).status_code == 404
    assert c.post("/account/policies", json={**pol, "pattern": "("}, headers=CSRF).status_code == 422


def test_account_policy_patch_and_delete(c):
    signup(c)
    pid = c.post("/account/policies", json={"name": "j", "question": "q?", "kind": "judge"}, headers=CSRF).json()["id"]
    assert c.patch(f"/account/policies/{pid}", json={"state": "monitoring", "mode": "block"}, headers=CSRF).status_code == 200
    p = c.get("/account/policies").json()[0]
    assert (p["state"], p["mode"]) == ("monitoring", "block")
    assert c.delete(f"/account/policies/{pid}", headers=CSRF).json()["deleted"]


def test_playground_runs_with_own_key_only(c, up):
    signup(c)
    k = make_key(c)
    body = {"key_id": k["id"], "model": "binary-abliterated-flash", "temperature": 0.3,
            "messages": [{"role": "user", "content": SECRET_PROMPT}]}
    r = c.post("/account/playground", json=body, headers=CSRF)
    assert r.status_code == 200, r.text
    assert r.json()["choices"][0]["message"]["content"] == "resposta do modelo"
    assert up.calls[-1]["body"]["temperature"] == 0.3
    assert c.get("/account/usage").json()["recent"][0]["api"] == "playground"
    c.post(f"/account/keys/{k['id']}/revoke", headers=CSRF)
    assert c.post("/account/playground", json=body, headers=CSRF).status_code == 403
    c.post("/account/logout", headers=CSRF)
    signup(c, "b@exemplo.com")
    assert c.post("/account/playground", json=body, headers=CSRF).status_code == 404


def test_topup_request_and_admin_decision(c):
    uid = signup(c)
    tid = c.post("/account/topups", json={"usd": 25}, headers=CSRF).json()["id"]
    assert c.post("/account/topups", json={"usd": 1}, headers=CSRF).status_code == 422
    pend = c.get("/admin/topups", headers=A).json()
    assert [t["id"] for t in pend] == [tid] and pend[0]["email"] == "cliente@exemplo.com"
    r = c.post(f"/admin/topups/{tid}/credit", headers=A).json()
    assert r["status"] == "credited" and r["balance_usd"] == pytest.approx(26)
    assert c.post(f"/admin/topups/{tid}/reject", headers=A).status_code == 409
    assert c.get("/admin/topups?status=pending", headers=A).json() == []
    assert c.get("/admin/topups?status=all", headers=A).json()[0]["status"] == "credited"
    for _ in range(3):
        c.post("/account/topups", json={"usd": 5}, headers=CSRF)
    assert c.post("/account/topups", json={"usd": 5}, headers=CSRF).status_code == 429
    assert c.post("/admin/topups/top_nao/credit", headers=A).status_code == 404
    acc = [a for a in c.get("/admin/accounts", headers=A).json() if a["id"] == uid][0]
    assert acc["balance_usd"] == pytest.approx(26)


def test_admin_creates_account_and_credits(c):
    assert c.get("/admin/accounts").status_code == 401
    r = c.post("/admin/accounts", json={"email": "convite@exemplo.com", "password": PW, "credits_usd": 3}, headers=A)
    uid = r.json()["id"]
    assert c.post(f"/admin/accounts/{uid}/credits", json={"usd": 2}, headers=A).json()["balance_usd"] == pytest.approx(5)
    assert c.post("/admin/accounts/usr_nao/credits", json={"usd": 2}, headers=A).status_code == 404
    c.post("/account/login", json={"email": "convite@exemplo.com", "password": PW}, headers=CSRF)
    assert c.get("/account/me").json()["balance_usd"] == pytest.approx(5)
    make_key(c)
    keys = c.get("/admin/usage", headers=A).json()["keys"]
    assert keys[0]["owner_id"] == uid and keys[0]["balance_usd"] is None


def test_public_endpoints_and_site(c):
    models = c.get("/public/models").json()
    assert {m["id"] for m in models} >= {"binary-abliterated-flash"}
    assert all("served" not in m for m in models)
    r = c.get("/")
    assert r.status_code == 200 and "Binary AI OS · Abliterated" in r.text
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/static/app.js").status_code == 200
    assert c.get("/static/ds/components.css").status_code == 200


def test_web_design_system_matches_os():
    for name in ("tokens.css", "components.css"):
        assert (ROOT / "web/ds" / name).read_bytes() == (REPO / "binary_ai_os/ui/ds" / name).read_bytes(), name


def test_web_has_no_inline_html_injection():
    js = (ROOT / "web/app.js").read_text()
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js and "eval(" not in js
    html = (ROOT / "web/index.html").read_text()
    assert "style=" not in html and "<script>" not in html
