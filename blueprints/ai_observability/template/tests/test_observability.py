from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app, normalize, redact

KEY = "obs-test-key-0123456789"
H = {"x-api-key": KEY}


def span(i, model="mock-small", tin=100, tout=50, dur=100.0, **attrs):
    return {"trace_id": f"t{i // 3}", "span_id": f"s{i}", "name": "chat", "start_ms": 0, "end_ms": dur,
            "attributes": {"gen_ai.request.model": model, "gen_ai.usage.input_tokens": tin,
                           "gen_ai.usage.output_tokens": tout, "gen_ai.operation.name": "chat", **attrs}}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path, api_key=KEY))


def test_health_and_auth(client, tmp_path):
    assert client.get("/health").json()["capture_content"] is False
    assert client.get("/v1/summary").status_code == 401
    assert TestClient(create_app(tmp_path / "b", api_key="")).get("/v1/summary").status_code == 503


def test_summary_aggregates_and_costs(client):
    spans = [span(i) for i in range(4)] + [span(9, model="mock-large", tin=1000, tout=0, dur=300, **{"error.type": "timeout"})]
    assert client.post("/v1/traces", json={"spans": spans}, headers=H).json() == {"accepted": 5}
    s = {m["model"]: m for m in client.get("/v1/summary", headers=H).json()["models"]}
    assert s["mock-small"]["calls"] == 4 and s["mock-small"]["input_tokens"] == 400
    assert s["mock-small"]["cost_usd"] == pytest.approx((400 * 0.10 + 200 * 0.40) / 1e6)
    assert s["mock-large"]["errors"] == 1 and s["mock-large"]["p95_ms"] == 300


def test_unpriced_model(client):
    client.post("/v1/traces", json={"spans": [span(1, model="novo")]}, headers=H)
    m = client.get("/v1/summary", headers=H).json()["models"][0]
    assert m["priced"] is False and m["cost_usd"] is None


def test_legacy_attribute_names_are_mapped():
    a = normalize({"gen_ai.system": "x", "gen_ai.usage.prompt_tokens": 3, "gen_ai.usage.completion_tokens": 4})
    assert a == {"gen_ai.provider.name": "x", "gen_ai.usage.input_tokens": 3, "gen_ai.usage.output_tokens": 4}


def test_content_dropped_by_default(client, tmp_path):
    client.post("/v1/traces", json={"spans": [span(1, **{"gen_ai.prompt": "segredo do cliente"})]}, headers=H)
    assert b"segredo do cliente" not in (tmp_path / "traces.db").read_bytes()
    t = client.get("/v1/traces/t0", headers=H).json()
    assert "gen_ai.prompt" not in t["spans"][0]["attributes"]


def test_content_captured_with_redaction(tmp_path):
    c = TestClient(create_app(tmp_path, api_key=KEY, capture_content=True))
    c.post("/v1/traces", json={"spans": [span(1, **{"gen_ai.prompt": "meu cpf 123.456.789-00, email a@b.com"})]},
           headers=H)
    attrs = c.get("/v1/traces/t0", headers=H).json()["spans"][0]["attributes"]
    assert attrs["gen_ai.prompt"] == "meu cpf [cpf], email [email]"


def test_validation(client):
    bad = span(1)
    bad["end_ms"] = -1
    assert client.post("/v1/traces", json={"spans": [bad]}, headers=H).status_code == 422
    assert client.post("/v1/traces", json={"spans": []}, headers=H).status_code == 422
    assert client.get("/v1/traces/nada", headers=H).status_code == 404


def test_redact():
    assert redact("cartão 4111 1111 1111 1111 tel (11) 98765-4321") == "cartão [cartao] tel [telefone]"
