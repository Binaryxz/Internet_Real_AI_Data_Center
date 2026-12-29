"""Catálogo de modelos, roteador do cérebro, kimi-k3-in-c e spec de inferência no Flux."""

from __future__ import annotations

import subprocess
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from binary_ai_os import brain as brain_mod
from binary_ai_os.api import Settings, create_app
from binary_ai_os.brain import BrainUnavailable, RouterBrain, brain_from_env, k3c_complete
from binary_ai_os.models import (FLUX_MAX_HDD_GB, ModelCatalog, flux_estimate_usd, flux_inference_spec,
                                 ollama_pull)

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "models" / "catalog.yaml"
ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"


def cat(env=None):
    return ModelCatalog(CATALOG, env or {})


def test_catalog_is_valid_and_pinned():
    c = cat()
    assert c.problems == []
    assert {"kimi-k3", "ergo-1.0", "kimi-k3-c"} <= set(c.models)
    for m in c.models.values():
        if m.abliterated:
            assert m.hf_revision and len(m.hf_revision) == 40 and m.base_model


def test_flux_fit_follows_flux_limits():
    c = cat()
    fit = {m.id: m.flux_fit() for m in c.models.values()}
    assert fit["kimi-k3"] is None and fit["ergo-1.0"] is None          # via API
    assert fit["kimi-k3-c"] is False                                     # 1,67 TB > 820 GB de disco
    assert c.models["kimi-k3-c"].disk_gb > FLUX_MAX_HDD_GB
    assert fit["qwen3.6-35b-a3b-abliterated"] is True
    assert fit["deepseek-v4-flash-abliterated"] is False


def test_policy_rejects_unpinned_abliterated_and_safety_role(tmp_path):
    raw = yaml.safe_load(CATALOG.read_text())
    raw["models"].append({"id": "x-uncensored", "label": "x", "endpoint": "ollama", "model": "x-uncensored"})
    raw["routing"]["qa_safety"] = ["qwen3.6-35b-a3b-abliterated"]
    p = tmp_path / "c.yaml"
    p.write_text(yaml.safe_dump(raw))
    probs = " | ".join(ModelCatalog(p, {}).problems)
    assert "x-uncensored: nome indica modelo obliterado" in probs
    assert "papel de segurança não pode usá-lo" in probs


def test_dynamic_refs():
    c = cat()
    m = c.resolve("hf:huihui-ai/Some-Model-abliterated-GGUF:Q4_K_M")
    assert m.endpoint == "ollama" and m.model == "hf.co/huihui-ai/Some-Model-abliterated-GGUF:Q4_K_M"
    assert m.abliterated and m.dynamic and m.verification == "unverified"
    assert c.resolve("ollama:llama3.2:3b").model == "llama3.2:3b"
    assert c.resolve("hf-router:Qwen/Qwen3-8B").endpoint == "hf_router"
    for bad in ("foo:bar", "hf:", "ollama:a b", "hf:x;rm -rf"):
        with pytest.raises(KeyError):
            c.resolve(bad)


def test_endpoints_need_credentials_or_opt_in():
    assert not cat().configured(cat().models["kimi-k3"])
    env = {"AWS_BEARER_TOKEN_BEDROCK": "t", "BAIOS_OLLAMA_URL": "http://ollama:11434"}
    c = cat(env)
    assert c.configured(c.models["kimi-k3"]) and c.configured(c.models["qwen3.6-35b-a3b-abliterated"])
    assert c.endpoints["bedrock"].url(env) == "https://bedrock-runtime.us-west-2.amazonaws.com/openai/v1"
    assert c.endpoints["bedrock"].url({**env, "AWS_REGION": "us-east-1"}).startswith("https://bedrock-runtime.us-east-1")


def test_router_falls_back_and_records_model():
    env = {"AWS_BEARER_TOKEN_BEDROCK": "tok", "BAIOS_OLLAMA_URL": "http://ollama:11434"}
    calls = []
    first = "hf.co/huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF:Q4_K"

    def post(url, headers, json, timeout):
        calls.append((url, json["model"], headers.get("authorization")))
        if json["model"] == first:
            return httpx.Response(503, request=httpx.Request("POST", url))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 7}},
                              request=httpx.Request("POST", url))

    r = RouterBrain(cat(env), "polimata", post=post)
    assert r.complete("s", "p") == ("ok", 7)
    assert r.last_model == "qwen3.8-27b-abliterated"
    assert calls[0] == ("http://ollama:11434/v1/chat/completions", first, None)
    assert calls[1][1] == "hf.co/huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF:UD-IQ4_XS"
    assert [a["ok"] for a in r.attempts] == [False, True]


def test_router_turns_thinking_off_for_own_models():
    seen = []

    def post(url, headers, json, timeout):
        seen.append((json, timeout))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]}, request=httpx.Request("POST", url))

    RouterBrain(cat({"BAIOS_OLLAMA_URL": "http://o:11434"}), "polimata", post=post).complete("s", "p")
    body, timeout = seen[0]
    assert body["enable_thinking"] is False and body["chat_template_kwargs"] == {"enable_thinking": False}
    assert timeout == 3600


def test_routing_uses_only_own_models():
    c = cat()
    for role, chain in c.routing.items():
        for mid in chain:
            assert c.endpoints[c.models[mid].endpoint].where == "self_hosted", (role, mid)
    assert not any(c.models[m].abliterated for m in c.routing["qa_safety"])


def test_router_without_anything_configured():
    assert brain_from_env(env={}) is None
    r = RouterBrain(cat({}), "polimata")
    with pytest.raises(BrainUnavailable):
        r.complete("s", "p")


def test_brain_from_env_builds_router():
    assert brain_from_env("polimata", env={"AWS_BEARER_TOKEN_BEDROCK": "t"}) is None   # só API de terceiros: não liga
    b = brain_from_env("polimata", env={"BAIOS_OLLAMA_URL": "http://ollama:11434"})
    assert isinstance(b, RouterBrain) and b.name.startswith("polimata: qwen3.6-35b-a3b-abliterated → qwen3.8-27b-abliterated")


def test_k3c_invokes_binary_and_cleans_up(tmp_path):
    seen = {}

    def run(cmd, capture_output, text, timeout):
        seen["cmd"] = cmd
        seen["prompt"] = Path(cmd[cmd.index("--prompt-file") + 1]).read_text()
        return subprocess.CompletedProcess(cmd, 0, stdout="resposta", stderr="")

    env = {"BAIOS_K3C_BIN": "/opt/k3/bin/k3", "BAIOS_K3C_MODEL": "/m", "BAIOS_K3C_TRUNK": "/t",
           "BAIOS_K3C_PRESET": "workstation"}
    assert k3c_complete(env, "sistema", "pergunta", 2000, run=run) == ("resposta", 512)
    cmd = seen["cmd"]
    assert cmd[:2] == ["/opt/k3/bin/k3", "/m"] and cmd[cmd.index("--preset") + 1] == "workstation"
    assert cmd[cmd.index("--gen") + 1] == "512" and seen["prompt"] == "sistema\n\npergunta"
    assert not Path(cmd[cmd.index("--prompt-file") + 1]).exists()
    with pytest.raises(ValueError):
        k3c_complete({"BAIOS_K3C_BIN": "x"}, "s", "p", 10, run=run)
    fail = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 4, "", "")  # noqa: E731
    with pytest.raises(ValueError, match="código 4"):
        k3c_complete(env, "s", "p", 10, run=fail)


def test_flux_spec_and_estimate():
    c = cat()
    spec = flux_inference_spec([c.models["kimi-k3-distill-9b"], c.models["qwen3.6-35b-a3b-abliterated"]])
    comp = spec["compose"][0]
    assert comp["ports"] == [] and comp["repotag"].startswith("ollama/ollama:") and ":latest" not in comp["repotag"]
    assert comp["ram"] % 100 == 0 and comp["ram"] >= 21.7 * 1000 and comp["ram"] <= 59000
    assert spec["x_baios"]["pull"][1].endswith(":Q4_K")
    with pytest.raises(ValueError, match="não cabem"):
        flux_inference_spec([c.models["kimi-k3-c"]])
    with pytest.raises(ValueError):
        flux_inference_spec([])
    # a fórmula bate com os exemplos que o próprio Flux devolveu
    mk = lambda cpu, ram, hdd: {"compose": [{"cpu": cpu, "ram": ram, "hdd": hdd}], "instances": 3}  # noqa: E731
    assert [flux_estimate_usd(mk(*a))["usd_per_month"] for a in
            [(0.3, 300, 3), (1, 1000, 10), (2, 4000, 40), (4, 8000, 100)]] == [0.99, 1.78, 4.66, 10.8]


def test_ollama_pull():
    def post(url, json, timeout):
        assert url == "http://o:11434/api/pull" and json == {"model": "m", "stream": False}
        return httpx.Response(200, json={"status": "success"}, request=httpx.Request("POST", url))
    assert ollama_pull("http://o:11434/", "m", post=post) == {"status": "success"}


# --------------------------------------------------------------------- API
@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(Settings(data_dir=tmp_path / "d", api_keys=KEYS)))


def test_api_models(client, monkeypatch):
    r = client.get("/os/models", headers={"x-api-key": VIEW})
    assert r.status_code == 200
    body = r.json()
    assert body["problems"] == [] and body["flux_limits"]["ram_mb"] == 59000
    assert all("key" not in e or e.get("key") is None for e in body["endpoints"])
    k3 = next(m for m in body["models"] if m["id"] == "kimi-k3")
    assert k3["roles"] == []  # API de terceiros fica fora do time
    own = next(m for m in body["models"] if m["id"] == "qwen3.6-35b-a3b-abliterated")
    assert set(own["roles"]) == {"polimata", "llm_engineer", "mlops"}

    r = client.post("/os/models/resolve", json={"ref": "hf:a/b-abliterated-GGUF:Q4_K_M"}, headers={"x-api-key": VIEW})
    assert r.json()["abliterated"] is True and r.json()["configured"] is False
    assert client.post("/os/models/resolve", json={"ref": "nope"}, headers={"x-api-key": VIEW}).status_code == 422

    assert client.post("/os/models/flux-spec", json={"models": ["kimi-k3-distill-9b"]},
                       headers={"x-api-key": VIEW}).status_code == 403
    r = client.post("/os/models/flux-spec", json={"models": ["kimi-k3-distill-9b"]}, headers={"x-api-key": OPER})
    assert r.status_code == 200 and r.json()["sent"] is False and r.json()["estimate"]["usd_per_month"] > 0
    assert client.post("/os/models/flux-spec", json={"models": ["kimi-k3"]},
                       headers={"x-api-key": OPER}).status_code == 422

    assert client.post("/os/models/pull", json={"ref": "kimi-k3-distill-9b"},
                       headers={"x-api-key": ADMIN}).status_code == 409


def test_api_pull_with_ollama(tmp_path, monkeypatch):
    monkeypatch.setenv("BAIOS_OLLAMA_URL", "http://o:11434")
    import binary_ai_os.api as api_mod
    monkeypatch.setattr(api_mod, "ollama_pull", lambda base, model: {"status": "success"})
    c = TestClient(create_app(Settings(data_dir=tmp_path / "d", api_keys=KEYS)))
    r = c.post("/os/models/pull", json={"ref": "qwen3.6-35b-a3b-abliterated"}, headers={"x-api-key": ADMIN})
    assert r.json() == {"model": "qwen3.6-35b-a3b-abliterated", "status": "success"}
    entry = [e for e in c.app.state.orchestrator.store.audit_entries("qwen3.6-35b-a3b-abliterated")][-1]
    assert entry["payload"]["abliterated"] is True and len(entry["payload"]["revision"]) == 40

    def boom(base, model):
        raise httpx.ConnectError("x")
    monkeypatch.setattr(api_mod, "ollama_pull", boom)
    assert c.post("/os/models/pull", json={"ref": "ollama:llama3.2:1b"}, headers={"x-api-key": ADMIN}).status_code == 502
    assert c.post("/os/models/pull", json={"ref": "x"}, headers={"x-api-key": OPER}).status_code == 403


def test_spec_falls_back_to_template_when_brain_down(tmp_path):
    from binary_ai_os.polimata import Idea
    from binary_ai_os.factory import Ctx
    import threading
    from test_factory import FEnv

    env = FEnv(tmp_path)
    env.factory.brain = RouterBrain(cat({}), "llm_engineer")
    p = env.orch.create(Idea(text="gateway de LLMs"), actor="h")
    b = env.factory.step_idea(p, Ctx(cancel=threading.Event()))
    text = env.artifacts.get(b.artifacts[0].sha256).decode()
    assert "template determinístico (nenhum modelo respondeu" in text
    assert brain_mod  # módulo importado para monkeypatch em outros testes
