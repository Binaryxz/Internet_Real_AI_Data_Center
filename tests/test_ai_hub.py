"""Hub de cada IA: usar, API pública com chave, docs e status, dados com peso, canais e ferramentas."""
from __future__ import annotations

import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient

from binary_ai_os.api import Settings, create_app
from binary_ai_os.ai_hub import parse_tool_call

ADMIN, OPER, VIEW, OPER2 = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789", "oper2-key-012345678"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW},bia:operator:{OPER2}"
H = lambda k: {"x-api-key": k}  # noqa: E731


class FakeBrain:
    name = "fake"
    last_model = "qwen3.8-binary-27b"

    def __init__(self):
        self.calls = []

    def complete(self, system, prompt, max_tokens=1024):
        self.calls.append((system, prompt))
        if "ferramentas" in system and "RESULTADO DA FERRAMENTA" not in prompt:
            return '{"tool": "clima", "args": {"cidade": "Recife"}}', 5
        if "RESULTADO DA FERRAMENTA" in prompt:
            return "Em Recife faz 30 graus.", 5
        return "Olá! Sou a IA de teste.", 5

    def stream(self, system, prompt, max_tokens=1024):
        text, _ = self.complete(system, prompt, max_tokens)
        yield "<think>rascunho interno</think>"  # raciocínio deve sumir no fluxo
        for word in text.split(" "):
            yield word + " "


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    app = create_app(Settings(data_dir=tmp_path_factory.mktemp("d") / "data", api_keys=KEYS))
    brain = FakeBrain()
    app.state.factory.brain = brain
    with TestClient(app) as c:
        pid = c.post("/os/ideas", data={"text": "Observabilidade de traces e custo por modelo"},
                     headers=H(OPER)).json()["idea_id"]
        c.post(f"/os/pipelines/{pid}/run", json={}, headers=H(OPER))
        wait_stage(c, pid, {"APPROVAL"})
        aid = next(a["id"] for a in c.get(f"/os/pipelines/{pid}", headers=H(VIEW)).json()["approvals"]
                   if a["status"] == "pending")
        c.post(f"/os/pipelines/{pid}/approve", json={"approval_id": aid}, headers=H(OPER2))
        c.post(f"/os/pipelines/{pid}/run", json={}, headers=H(OPER))
        wait_stage(c, pid, {"MONITOR"})
        yield c, app, pid, brain


def wait_stage(c, pid, stages, timeout=180):
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = c.get(f"/os/pipelines/{pid}", headers=H(VIEW)).json()
        if d["stage"] in stages and not c.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()["running"]:
            return d
        assert d["stage"] not in ("FAILED", "ROLLED_BACK"), d["failure_reason"]
        time.sleep(0.2)
    raise AssertionError(f"não chegou em {stages}")


def test_status_chat_and_keys(env):
    c, app, pid, brain = env
    v = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()
    assert v["root"] == pid and v["status"]["app"]["state"] == "operacional" and v["status"]["overall"] == "operacional"
    assert "/health" in v["app_paths"] and v["base_url"].endswith(f"/ai/{pid}")
    # conversa direta pelo console
    r = c.post(f"/os/ai/{pid}/chat", json={"messages": [{"role": "user", "content": "oi"}]}, headers=H(OPER)).json()
    assert r["content"] == "Olá! Sou a IA de teste." and r["via"] == "qwen3.8-binary-27b"
    assert "Observabilidade de traces" in brain.calls[-1][0]  # a persona vem da ideia
    assert c.post(f"/os/ai/{pid}/chat", json={"messages": [{"role": "user", "content": "oi"}]},
                  headers=H(VIEW)).status_code == 403
    # API pública com chave aik_
    body = {"messages": [{"role": "user", "content": "oi"}]}
    assert c.post(f"/ai/{pid}/v1/chat/completions", json=body).status_code == 401
    k = c.post(f"/os/ai/{pid}/keys", json={"name": "loja"}, headers=H(OPER)).json()
    assert k["key"].startswith("aik_")
    auth = {"authorization": f"Bearer {k['key']}"}
    r = c.post(f"/ai/{pid}/v1/chat/completions", json=body, headers=auth)
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "Olá! Sou a IA de teste."
    assert c.get(f"/ai/{pid}/v1/models", headers=auth).json()["data"][0]["id"] == pid
    # proxy para os endpoints do próprio app no ar
    assert c.get(f"/ai/{pid}/app/health", headers=auth).json()["ok"] is True
    assert c.get(f"/ai/{pid}/app/health").status_code == 401
    keys = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["keys"]
    assert keys[0]["prefix"] == k["key"][:10] and "sha256" not in keys[0] and "key" not in keys[0]
    c.post(f"/os/ai/{pid}/keys/{k['id']}/revoke", headers=H(OPER))
    assert c.post(f"/ai/{pid}/v1/chat/completions", json=body, headers=auth).status_code == 401


def test_public_docs_and_status(env):
    c, app, pid, _ = env
    for path in ("docs", "openapi.json", "status"):
        assert c.get(f"/ai/{pid}/{path}").status_code == 404  # fechado até o dono publicar
    c.post(f"/os/ai/{pid}/docs", json={"public": True}, headers=H(OPER))
    page = c.get(f"/ai/{pid}/docs")
    assert page.status_code == 200 and "openapi.json" in page.text
    spec = c.get(f"/ai/{pid}/openapi.json").json()
    assert {"/v1/chat/completions", "/v1/models", "/status", "/app/health"} <= set(spec["paths"])
    assert spec["servers"][0]["url"].endswith(f"/ai/{pid}")
    st = c.get(f"/ai/{pid}/status").json()
    assert st["overall"] == "operacional" and st["app"]["state"] == "operacional" and "pipeline" not in st["app"]
    c.post(f"/os/ai/{pid}/docs", json={"public": False}, headers=H(OPER))
    assert c.get(f"/ai/{pid}/status").status_code == 404


def test_restore_after_restart(env):
    c, app, pid, _ = env
    hub = app.state.ai_hub
    app.state.factory.deployer.stop(pid)
    assert c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["status"]["app"]["state"] == "fora do ar"
    assert hub.restore() == [pid]
    assert c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["status"]["app"]["state"] == "operacional"


def test_datasets_with_weights(env):
    c, app, pid, _ = env
    pairs = "\n".join(json.dumps({"pergunta": f"pergunta {i}?", "resposta": f"resposta {i}"}) for i in range(10))
    a = c.post(f"/os/ai/{pid}/datasets", files={"file": ("faq.jsonl", pairs.encode())}, data={"weight": "2"},
               headers=H(OPER))
    assert a.status_code == 201 and a.json()["pairs"] == 10 and a.json()["answered"] == 10
    doc = ("Política de trocas.\n\n" + "A loja aceita trocas em até 30 dias com nota fiscal. " * 30 + "\n\n"
           + "Entregas saem em 2 dias úteis para todo o Brasil. " * 30)
    b = c.post(f"/os/ai/{pid}/datasets", files={"file": ("manual.md", doc.encode())}, data={"weight": "1"},
               headers=H(OPER)).json()
    assert b["chunks"] >= 2 and b["pairs"] == 0
    csv = "question,answer\nQual o horário?,Das 9h às 18h\nTem estacionamento?,Sim\n"
    d = c.post(f"/os/ai/{pid}/datasets", files={"file": ("extra.csv", csv.encode())}, data={"weight": "0.5"},
               headers=H(OPER)).json()
    assert d["pairs"] == 2
    assert c.post(f"/os/ai/{pid}/datasets", files={"file": ("x.exe", b"MZ")}, headers=H(OPER)).status_code == 422
    assert c.post(f"/os/ai/{pid}/datasets", files={"file": ("a.txt", b"x")}, data={"weight": "50"},
                  headers=H(OPER)).status_code == 422
    sample = app.state.ai_hub and __import__("binary_ai_os.ai_data", fromlist=["Datasets"]).Datasets(app.state.ai_hub).sample(pid)
    from_faq = [e for e in sample["examples"] if e["source"] == a.json()["id"]]
    assert len(from_faq) == 20  # peso 2: cada par conta em dobro
    assert len(sample["documents"]) == b["chunks"]
    s = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["datasets_summary"]
    assert s["files"] == 3 and s["pairs"] == 12 and s["weighted_pairs"] == 21
    c.patch(f"/os/ai/{pid}/datasets/{d['id']}", json={"enabled": False}, headers=H(OPER))
    assert c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["datasets_summary"]["files"] == 2
    assert c.delete(f"/os/ai/{pid}/datasets/{d['id']}", headers=H(OPER)).json()["removed"]


def test_webhook_channel_and_signatures(env):
    c, app, pid, _ = env
    assert c.post(f"/hooks/{pid}/webhook", json={"text": "oi"}).status_code == 404  # desligado
    r = c.put(f"/os/ai/{pid}/integrations/webhook", json={"enabled": True}, headers=H(OPER)).json()
    secret = r["hook_secret"]
    assert r["webhook_url"].endswith(f"/hooks/{pid}/webhook")
    assert c.post(f"/hooks/{pid}/webhook", json={"text": "oi"}, headers={"x-hook-secret": "errado"}).status_code == 401
    out = c.post(f"/hooks/{pid}/webhook", json={"text": "oi", "session": "cli-1"}, headers={"x-hook-secret": secret})
    assert out.status_code == 200 and out.json()["reply"] == "Olá! Sou a IA de teste."
    ch = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["integrations"]["webhook"]
    assert ch["enabled"] and ch["events"] == 1 and ch["secrets"] == {"hook_secret": True}
    assert secret not in json.dumps(c.get(f"/os/ai/{pid}", headers=H(VIEW)).json())

    # Slack: só aceita com assinatura HMAC certa; o segredo nunca volta pela API
    c.put(f"/os/ai/{pid}/integrations/slack", json={"enabled": True, "config": {"bot_token": "xoxb-1", "signing_secret": "s3cr3t"}},
          headers=H(OPER))
    body = json.dumps({"type": "url_verification", "challenge": "abc"}).encode()
    ts = str(int(time.time()))
    sig = "v0=" + hmac.new(b"s3cr3t", f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    ok = c.post(f"/hooks/{pid}/slack", content=body, headers={"x-slack-request-timestamp": ts, "x-slack-signature": sig})
    assert ok.json() == {"challenge": "abc"}
    bad = c.post(f"/hooks/{pid}/slack", content=body, headers={"x-slack-request-timestamp": ts, "x-slack-signature": "v0=00"})
    assert bad.status_code == 401
    view = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()
    assert "s3cr3t" not in json.dumps(view) and view["integrations"]["slack"]["secrets"] == {"bot_token": True, "signing_secret": True}

    # WhatsApp: verificação do webhook da Meta e assinatura das mensagens
    r = c.put(f"/os/ai/{pid}/integrations/whatsapp", json={"enabled": True, "config": {
        "access_token": "EAAG", "app_secret": "appsec", "phone_number_id": "123"}}, headers=H(OPER)).json()
    vt = r["channel"]["verify_token"]
    q = {"hub.mode": "subscribe", "hub.verify_token": vt, "hub.challenge": "999"}
    assert c.get(f"/hooks/{pid}/whatsapp", params=q).text == "999"
    assert c.get(f"/hooks/{pid}/whatsapp", params={**q, "hub.verify_token": "x"}).status_code == 403
    assert c.post(f"/hooks/{pid}/whatsapp", content=b"{}", headers={"x-hub-signature-256": "sha256=00"}).status_code == 401
    # incompleto não liga
    assert c.put(f"/os/ai/{pid}/integrations/telegram", json={"enabled": True}, headers=H(OPER)).status_code == 422
    c.put(f"/os/ai/{pid}/integrations/telegram", json={"enabled": False, "config": {"bot_token": "1:x"}}, headers=H(OPER))
    assert c.post(f"/hooks/{pid}/telegram", json={}).status_code == 404
    c.delete(f"/os/ai/{pid}/integrations/slack", headers=H(OPER))
    assert "slack" not in json.dumps(app.state.ai_hub.secrets(pid))


def test_tools_are_called_and_internal_urls_refused(env, monkeypatch):
    c, app, pid, brain = env
    assert c.put(f"/os/ai/{pid}/tools/clima", json={"description": "clima da cidade", "url": "http://127.0.0.1:11434/x"},
                 headers=H(OPER)).status_code == 422
    import binary_ai_os.ai_channels as ch

    monkeypatch.setattr(ch, "safe_public_url", lambda url: None)
    t = c.put(f"/os/ai/{pid}/tools/clima", json={"description": "clima da cidade", "url": "https://api.exemplo.com/clima",
                                                  "args": {"cidade": "nome da cidade"},
                                                  "headers_secret": {"x-api-key": "segredo-123"}}, headers=H(OPER))
    assert t.status_code == 200
    seen = {}

    def fake_run(root, tool, args):
        seen.update(tool=tool["name"], args=args)
        return {"status": 200, "body": {"temp": 30}}

    monkeypatch.setattr(app.state.ai_hub, "run_tool", fake_run)
    r = c.post(f"/os/ai/{pid}/chat", json={"messages": [{"role": "user", "content": "clima em Recife?"}]},
               headers=H(OPER)).json()
    assert r["content"] == "Em Recife faz 30 graus." and r["tools_used"] == [{"tool": "clima", "ok": True}]
    assert seen == {"tool": "clima", "args": {"cidade": "Recife"}}
    v = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()
    assert v["tools"][0]["has_secret_headers"] and "segredo-123" not in json.dumps(v)
    c.delete(f"/os/ai/{pid}/tools/clima", headers=H(OPER))
    assert c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["tools"] == []


def sse_events(text):
    """Extrai os objetos JSON dos quadros `data:` de uma resposta SSE (ignora [DONE])."""
    out = []
    for frame in text.split("\n\n"):
        line = next((ln for ln in frame.split("\n") if ln.startswith("data:")), None)
        if not line:
            continue
        payload = line[5:].strip()
        if payload and payload != "[DONE]":
            out.append(json.loads(payload))
    return out


def test_think_filter_streams_without_reasoning():
    from binary_ai_os.ai_hub import _ThinkFilter

    flt = _ThinkFilter()
    # tag partida entre pedaços: nada do bloco think pode vazar
    pieces = ["Oi ", "<thi", "nk>seg", "redo</thi", "nk> tudo", " certo"]
    out = "".join(flt.feed(p) for p in pieces) + flt.flush()
    assert out == "Oi  tudo certo" and "think" not in out and "segredo" not in out


def test_console_chat_stream_sse(env):
    c, app, pid, _ = env
    body = {"messages": [{"role": "user", "content": "oi"}]}
    r = c.post(f"/os/ai/{pid}/chat/stream", json=body, headers=H(OPER))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = sse_events(r.text)
    deltas = [e["text"] for e in evs if e["type"] == "delta"]
    done = next(e for e in evs if e["type"] == "done")
    assert len(deltas) > 1  # chegou em pedaços, não de uma vez
    full = "".join(deltas)
    assert "Olá! Sou a IA de teste." in full and "think" not in full and "rascunho" not in full
    assert done["content"].strip() == full.strip() and "latency_ms" in done
    assert c.post(f"/os/ai/{pid}/chat/stream", json=body, headers=H(VIEW)).status_code == 403


def test_public_completions_stream(env):
    c, app, pid, _ = env
    k = c.post(f"/os/ai/{pid}/keys", json={"name": "stream"}, headers=H(OPER)).json()
    auth = {"authorization": f"Bearer {k['key']}"}
    body = {"messages": [{"role": "user", "content": "oi"}], "stream": True}
    r = c.post(f"/ai/{pid}/v1/chat/completions", json=body, headers=auth)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.text.rstrip().endswith("data: [DONE]")
    evs = sse_events(r.text)
    assert all(e["object"] == "chat.completion.chunk" for e in evs)
    content = "".join((e["choices"][0]["delta"].get("content") or "") for e in evs)
    assert "Olá! Sou a IA de teste." in content and "think" not in content
    assert evs[-1]["choices"][0]["finish_reason"] == "stop"
    # sem chave continua barrado
    assert c.post(f"/ai/{pid}/v1/chat/completions", json=body).status_code == 401


def test_parse_tool_call_and_chat_route(env, monkeypatch):
    assert parse_tool_call('{"tool": "x", "args": {}}') == {"tool": "x", "args": {}}
    assert parse_tool_call("Resposta normal com {chaves} no meio de um texto bem comprido que não é ferramenta") is None
    c, app, pid, _ = env
    hub = app.state.ai_hub
    spec = {"paths": {"/ask": {"post": {"requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Ask"}}}}}}},
            "components": {"schemas": {"Ask": {"properties": {"question": {"type": "string"}}, "required": ["question"]}}}}
    monkeypatch.setattr(hub, "openapi", lambda root: spec)
    assert hub.chat_route(pid) == ("/ask", "question")


def test_app_that_declines_falls_back_to_the_model(env, monkeypatch):
    c, app, pid, _ = env
    hub = app.state.ai_hub

    class Resp:
        def __init__(self, code, body):
            self.status_code, self._b = code, body

        def json(self):
            return self._b

    monkeypatch.setattr(hub, "chat_route", lambda root: ("/ask", "question"))
    monkeypatch.setattr(hub, "app_url", lambda root: "http://app.local")
    monkeypatch.setattr(hub.http, "post", lambda *a, **k: Resp(400, {"detail": "Não entendi a pergunta."}))
    out = hub.reply(hub.root(pid), [{"role": "user", "content": "oi, tudo certo?"}], use_tools=False)
    assert not out["via"].startswith("app") and "Não entendi" not in out["content"]
    monkeypatch.setattr(hub.http, "post", lambda *a, **k: Resp(200, {"answer": "faturamento: 10"}))
    out = hub.reply(hub.root(pid), [{"role": "user", "content": "faturamento por região"}], use_tools=False)
    assert out == {"content": "faturamento: 10", "via": "app /ask"}
