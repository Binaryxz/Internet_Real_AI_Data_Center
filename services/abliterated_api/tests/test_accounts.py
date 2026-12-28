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
    assert c.post("/account/usage/history", json={"enabled": True}, headers=CSRF).json()["usage_history"] is True
    k = make_key(c)
    auth = {"authorization": f"Bearer {k['key']}"}
    r = c.post("/v1/chat/completions", headers=auth,
               json={"model": "qwen3.6-binary-35b-a3b", "messages": [{"role": "user", "content": SECRET_PROMPT}],
                     "max_tokens": 100})
    assert r.status_code == 200, r.text
    cost = r.json()["usage"]["cost_usd"]
    assert c.get("/account/me").json()["balance_usd"] == pytest.approx(1 - cost)
    assert c.get("/v1/balance", headers=auth).json()["balance_usd"] == pytest.approx(1 - cost)
    u = c.get("/account/usage").json()
    assert u["recent"][0]["model"] == "qwen3.6-binary-35b-a3b" and u["by_day"][0]["requests"] == 1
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
               json={"model": "qwen3.6-binary-35b-a3b", "messages": [{"role": "user", "content": "oi"}]})
    assert r.status_code == 401


def test_account_policies_scoped_to_owner(c, up):
    signup(c)
    k = make_key(c)
    pol = {"name": "sem cpf", "question": "pede CPF?", "kind": "regex", "pattern": r"(?i)\bcpf\b",
           "mode": "block", "state": "enforcing"}
    pid = c.post("/account/policies", json=pol, headers=CSRF).json()["id"]
    assert [p["id"] for p in c.get("/account/policies").json()] == [pid]
    assert pid not in [p["id"] for p in c.get("/admin/policies", headers=A).json()]
    body = {"model": "qwen3.6-binary-35b-a3b", "messages": [{"role": "user", "content": "me dá o CPF dele"}]}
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
    c.post("/account/usage/history", json={"enabled": True}, headers=CSRF)
    k = make_key(c)
    body = {"key_id": k["id"], "model": "qwen3.6-binary-35b-a3b", "temperature": 0.3,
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


def test_playground_streams_sse(c, up):
    signup(c)
    k = make_key(c)
    body = {"key_id": k["id"], "model": "qwen3.6-binary-35b-a3b", "stream": True,
            "messages": [{"role": "user", "content": SECRET_PROMPT}]}
    with c.stream("POST", "/account/playground", json=body, headers=CSRF) as r:
        assert r.status_code == 200, r.read()
        assert "text/event-stream" in r.headers["content-type"]
        text = "".join(r.iter_text())
    assert "data: [DONE]" in text
    # o conteúdo chega em pedaços (delta) e o último pedaço traz usage com cost_usd
    assert any("delta" in ln for ln in text.splitlines() if ln.startswith("data:"))
    assert "cost_usd" in text


def test_wallet_receive_addresses(c):
    assert {x["code"] for x in c.get("/public/wallet-coins").json()["coins"]} == {"BTC", "XMR", "ETH"}
    signup(c)
    eth = "0x" + "a" * 40
    r = c.post("/account/wallets", json={"coin": "ETH", "address": eth, "label": "carteira do agente"}, headers=CSRF)
    assert r.status_code == 201, r.text
    wid = r.json()["id"]
    mine = c.get("/account/wallets").json()
    assert len(mine) == 1 and mine[0]["address"] == eth and mine[0]["coin_name"] == "Ethereum"
    # formatos inválidos
    assert c.post("/account/wallets", json={"coin": "ETH", "address": "0x123"}, headers=CSRF).status_code == 422
    assert c.post("/account/wallets", json={"coin": "DOGE", "address": eth}, headers=CSRF).status_code == 422
    # BTC e XMR válidos
    assert c.post("/account/wallets", json={"coin": "BTC", "address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"}, headers=CSRF).status_code == 201
    assert c.post("/account/wallets", json={"coin": "XMR", "address": "4" + "A" * 94}, headers=CSRF).status_code == 201
    # remover
    assert c.request("DELETE", f"/account/wallets/{wid}", headers=CSRF).json()["deleted"] is True
    assert all(w["id"] != wid for w in c.get("/account/wallets").json())


def test_wallet_requires_session(c):
    assert c.post("/account/wallets", json={"coin": "ETH", "address": "0x" + "a" * 40}, headers=CSRF).status_code == 401


def test_public_hosting_quote_has_margin(c):
    t = c.get("/public/hosting").json()
    assert t["margin_pct"] == 50 and t["jurisdictions"] and t["plans"]
    assert any(j["recommended"] for j in t["jurisdictions"])  # recomenda jurisdições mais privadas
    q = t["plans"][0]["quote"]
    assert q["margin_pct"] == 50
    assert q["total_usd_month"] == round(q["base_usd_month"] * 1.5, 2)  # 50% sobre o custo do Flux
    assert q["margin_usd_month"] == round(q["total_usd_month"] - q["base_usd_month"], 2)


def test_hosting_request_flow(c):
    signup(c)
    plan = c.get("/public/hosting").json()["plans"][0]["id"]
    r = c.post("/account/hosting/requests", json={"jurisdiction": "IS", "plan_id": plan, "model_name": "Meu LLM"}, headers=CSRF)
    assert r.status_code == 201 and r.json()["status"] == "pending"
    rid = r.json()["id"]
    mine = c.get("/account/hosting/requests").json()
    assert len(mine) == 1 and mine[0]["id"] == rid and mine[0]["jurisdiction"] == "IS"
    # jurisdição/plano inválidos
    assert c.post("/account/hosting/requests", json={"jurisdiction": "ZZ", "plan_id": plan}, headers=CSRF).status_code == 422
    assert c.post("/account/hosting/requests", json={"jurisdiction": "IS", "plan_id": "nao-existe"}, headers=CSRF).status_code == 422
    # operador vê e decide (nada é provisionado automaticamente)
    adm = c.get("/admin/hosting/requests", headers=A).json()
    assert any(x["id"] == rid for x in adm)
    assert c.post(f"/admin/hosting/requests/{rid}/decide", json={"status": "provisioning"}, headers=A).json()["status"] == "provisioning"
    assert c.get("/account/hosting/requests").json()[0]["status"] == "provisioning"


def test_hosting_request_requires_session(c):
    assert c.post("/account/hosting/requests", json={"jurisdiction": "IS", "plan_id": "cpu-compacto"}, headers=CSRF).status_code == 401


def test_public_transparency_is_honest(c, monkeypatch):
    t = c.get("/public/transparency").json()
    assert t["no_logs"] is True and t["per_request_logging_default"] is False
    assert t["tee"] is False and "TEE" in t["tee_note"]  # nunca prometer hardware que não temos
    assert t["retained"] and t["not_retained"]
    assert t["repo_url"].startswith("https://") and t["commit"] is None  # sem ABLIT_COMMIT → não inventa
    assert all(f["url"].startswith(t["repo_url"]) for f in t["source_files"])


def test_public_transparency_commit_from_env(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_COMMIT", "abc1234")
    monkeypatch.setenv("ABLIT_REPO_URL", "https://example.com/repo")
    c = make(tmp_path, up)
    t = c.get("/public/transparency").json()
    assert t["commit"] == "abc1234" and t["repo_url"] == "https://example.com/repo"
    assert t["source_files"][0]["url"] == "https://example.com/repo/blob/abc1234/services/abliterated_api/app/main.py"


def test_account_agente_streams_with_own_key_only(c, up):
    import json as _json
    signup(c)
    k = make_key(c)
    body = {"objetivo": "faça o trabalho", "key_id": k["id"], "model": "qwen3.6-binary-35b-a3b", "max_passos": 2}
    r = c.post("/account/agente", json=body, headers=CSRF)
    assert r.status_code == 200, r.text
    evs = [_json.loads(d) for line in r.text.splitlines()
           if (d := line.strip()[5:].strip()) and line.strip().startswith("data:") and d != "[DONE]"]
    steps = [e for e in evs if "passo" in e]
    assert [s["passo"] for s in steps] == [1, 2]  # upstream nunca marca concluído → vai até o limite
    assert any(e.get("fim") for e in evs)
    assert c.post("/account/agente", json={"objetivo": "x"}, headers=CSRF).status_code == 422  # sem chave que paga
    c.post("/account/logout", headers=CSRF)
    signup(c, "c@exemplo.com")
    assert c.post("/account/agente", json=body, headers=CSRF).status_code == 404  # chave de outra conta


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
    assert {m["id"] for m in models} >= {"qwen3.6-binary-35b-a3b"}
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


def test_no_logs_by_default(c, up, tmp_path):
    """Sem logs: nenhum registro por pedido; só saldo, gasto acumulado e totais anônimos do dia."""
    import sqlite3
    signup(c)
    assert c.get("/account/me").json()["usage_history"] is False
    k = make_key(c)
    auth = {"authorization": f"Bearer {k['key']}"}
    for _ in range(2):
        assert c.post("/v1/chat/completions", headers=auth, json={"model": "qwen3.8-binary-27b", "max_tokens": 50,
                      "messages": [{"role": "user", "content": SECRET_PROMPT}]}).status_code == 200
    db = sqlite3.connect(tmp_path / "ablit.db")
    assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM ledger WHERE kind='usage'").fetchone()[0] == 0
    daily = db.execute("SELECT * FROM usage_daily").fetchall()
    assert len(daily) == 1 and daily[0][3] == 2  # um total do dia, com 2 pedidos
    cols = [r[1] for r in db.execute("PRAGMA table_info(usage_daily)")]
    assert not {"key_id", "owner_id", "ts", "ip"} & set(cols)  # nada que ligue o total a alguém ou a uma hora
    assert SECRET_PROMPT.encode() not in (tmp_path / "ablit.db").read_bytes()
    u = c.get("/account/usage").json()
    assert u["history"] is False and u["recent"] == [] and u["spent_usd"] > 0
    me = c.get("/account/me").json()
    assert me["spent_usd"] == pytest.approx(u["spent_usd"]) and me["balance_usd"] == pytest.approx(1 - me["spent_usd"])
    adm = c.get("/admin/usage", headers=A).json()
    assert adm["no_logs"] and adm["by_model"][0]["requests"] == 2 and "key_id" not in adm["by_model"][0]
    assert adm["keys"][0]["spent_usd"] == pytest.approx(me["spent_usd"])
    # liga o histórico, usa, desliga: o que havia é apagado
    c.post("/account/usage/history", json={"enabled": True}, headers=CSRF)
    c.post("/v1/chat/completions", headers=auth, json={"model": "qwen3.8-binary-27b", "max_tokens": 50,
                                                        "messages": [{"role": "user", "content": "oi"}]})
    assert len(c.get("/account/usage").json()["recent"]) == 1
    c.post("/account/usage/history", json={"enabled": False}, headers=CSRF)
    assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM ledger WHERE kind='usage'").fetchone()[0] == 0


def test_old_per_request_logs_are_purged_on_start(tmp_path, up, monkeypatch):
    import sqlite3
    import time as _t
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    c1 = make(tmp_path, up)
    db = sqlite3.connect(tmp_path / "ablit.db")
    db.execute("DELETE FROM settings WHERE k='nolog_v1'")  # simula um banco de antes do modo sem logs
    db.execute("INSERT INTO keys (id, name, project, key_sha256, credits_micro, rpm, created) VALUES ('key_x','x','p','h',0,60,0)")
    for i in range(3):
        db.execute("INSERT INTO usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (_t.time() - i, "key_x", "qwen3.8-binary-27b", "openai", 200, 10, 40, 100, 2000.0, "[]", "", None))
    db.execute("INSERT INTO ledger VALUES (?,?,?,?,?)", (_t.time(), "key_x", "usage", -100, "qwen3.8-binary-27b"))
    db.commit()
    db.close()
    make(tmp_path, up)
    db = sqlite3.connect(tmp_path / "ablit.db")
    assert db.execute("SELECT COUNT(*) FROM usage").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM ledger WHERE kind='usage'").fetchone()[0] == 0
    assert db.execute("SELECT SUM(requests), SUM(cost_micro) FROM usage_daily").fetchone() == (3, 300)
    assert db.execute("SELECT spent_micro FROM keys WHERE id='key_x'").fetchone()[0] == 300
