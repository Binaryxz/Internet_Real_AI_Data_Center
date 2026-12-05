from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app, estimate_tokens

ADMIN = "admin-test-key-0123456789"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path, admin_key=ADMIN))


def new_key(client, **kw):
    body = {"name": "time-a", "budget_tokens": 10_000, "rpm": 60, "models": ["mock-small"], **kw}
    r = client.post("/admin/keys", json=body, headers={"x-admin-key": ADMIN})
    assert r.status_code == 201, r.text
    return r.json()


def chat(client, key, content="olá", model="mock-small", max_tokens=16):
    return client.post("/v1/chat/completions", headers={"authorization": f"Bearer {key}"},
                       json={"model": model, "max_tokens": max_tokens, "messages": [{"role": "user", "content": content}]})


def test_health(client):
    assert client.get("/health").json()["models"] == ["mock-small"]


def test_admin_protection(client, tmp_path):
    assert client.post("/admin/keys", json={}, headers={"x-admin-key": "errada"}).status_code == 401
    disabled = TestClient(create_app(tmp_path / "x", admin_key=""))
    assert disabled.get("/admin/usage").status_code == 503


def test_unknown_model_on_key_creation(client):
    r = client.post("/admin/keys", json={"name": "x", "budget_tokens": 1, "models": ["gpt-9"]},
                    headers={"x-admin-key": ADMIN})
    assert r.status_code == 422


def test_auth_required(client):
    assert client.get("/v1/models").status_code == 401
    assert chat(client, "vk-invalida").status_code == 401


def test_chat_and_usage_accounting(client):
    k = new_key(client)
    r = chat(client, k["key"])
    assert r.status_code == 200
    tokens = r.json()["usage"]["total_tokens"]
    usage = client.get("/admin/usage", headers={"x-admin-key": ADMIN}).json()[0]
    assert usage["used_tokens"] == tokens


def test_model_not_allowed_and_unknown(client):
    k = new_key(client)
    assert chat(client, k["key"], model="nao-existe").status_code == 404


def test_budget_enforced_before_upstream(client):
    k = new_key(client, budget_tokens=20)
    r = chat(client, k["key"], content="x" * 400, max_tokens=10)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "budget_exceeded"


def test_rate_limit(client):
    k = new_key(client, rpm=2)
    assert chat(client, k["key"]).status_code == 200
    assert chat(client, k["key"]).status_code == 200
    assert chat(client, k["key"]).status_code == 429


def test_revoke(client):
    k = new_key(client)
    client.post(f"/admin/keys/{k['id']}/revoke", headers={"x-admin-key": ADMIN})
    assert chat(client, k["key"]).status_code == 401


def test_no_plaintext_key_or_content_stored(client, tmp_path):
    k = new_key(client)
    secret_text = "CPF 123.456.789-00 do cliente"
    chat(client, k["key"], content=secret_text)
    raw = (tmp_path / "gateway.db").read_bytes()
    assert k["key"].encode() not in raw
    assert b"123.456.789-00" not in raw


def test_openai_compatible_upstream(tmp_path):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "oi"}}],
                                         "usage": {"total_tokens": 7}})

    models = {"pro": {"provider": "openai_compatible", "base_url": "http://upstream", "upstream_model": "modelo-real"}}
    c = TestClient(create_app(tmp_path, models=models, admin_key=ADMIN, transport=httpx.MockTransport(handler)))
    k = c.post("/admin/keys", json={"name": "a", "budget_tokens": 1000, "models": ["pro"]},
               headers={"x-admin-key": ADMIN}).json()
    r = chat(c, k["key"], model="pro")
    assert r.status_code == 200 and r.json()["x_gateway"]["tokens"] == 7 and not r.json()["x_gateway"]["estimated"]
    assert seen["body"]["model"] == "modelo-real"
    assert seen["auth"] is None  # a chave virtual do cliente nunca vai para o provedor


def test_upstream_error_maps_to_502(tmp_path):
    models = {"pro": {"provider": "openai_compatible", "base_url": "http://upstream"}}
    c = TestClient(create_app(tmp_path, models=models, admin_key=ADMIN,
                              transport=httpx.MockTransport(lambda r: httpx.Response(500))))
    k = c.post("/admin/keys", json={"name": "a", "budget_tokens": 1000, "models": ["pro"]},
               headers={"x-admin-key": ADMIN}).json()
    assert chat(c, k["key"], model="pro").status_code == 502


def test_estimate_tokens():
    assert estimate_tokens([{"content": "a" * 40}]) == 14
