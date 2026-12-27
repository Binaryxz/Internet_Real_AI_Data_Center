from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from app.main import FLOOR_ID, MICRO, create_app

ADMIN = "admin-segredo-0123456789"
ADMIN_SHA = hashlib.sha256(ADMIN.encode()).hexdigest()
A = {"x-admin-key": ADMIN}
SECRET_PROMPT = "frase-secreta-que-nao-pode-ir-pro-disco-42"
ROOT = Path(__file__).resolve().parent.parent


class Upstream:
    """Servidor de inferência falso (Ollama /v1)."""

    def __init__(self):
        self.calls = []
        self.reply = "resposta do modelo"
        self.status = 200
        self.status_queue = []  # se preenchido, cada chamada consome um status (p/ testar retry)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append({"url": str(request.url), "body": body, "auth": request.headers.get("authorization")})
        if getattr(self, "delay", 0):
            import time as _t
            _t.sleep(self.delay)
        status = self.status_queue.pop(0) if self.status_queue else self.status
        if status != 200:
            return httpx.Response(status)
        if body.get("stream"):  # SSE no formato OpenAI, com o uso no fim (stream_options.include_usage)
            words = self.reply.split(" ")
            evs = [{"choices": [{"index": 0, "delta": {"role": "assistant"}}]}]
            evs += [{"choices": [{"index": 0, "delta": {"content": w + (" " if i < len(words) - 1 else ""), "reasoning": "x"}}]}
                    for i, w in enumerate(words)]
            evs += [{"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                    {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 2000, "total_tokens": 3000}}]
            sse = "".join(f"data: {json.dumps(e)}\n\n" for e in evs) + "data: [DONE]\n\n"
            return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={
            "id": "chatcmpl-1", "object": "chat.completion", "model": body["model"],
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": self.reply, "reasoning": "pensei"}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 2000, "total_tokens": 3000}})


class FakeJudge:
    def __init__(self, answers=None, fail=False):
        self.answers, self.fail, self.asked = answers or {}, fail, []

    def ask(self, question, text):
        self.asked.append(question)
        if self.fail:
            raise RuntimeError("fora do ar")
        return self.answers.get(question, False)


@pytest.fixture
def up():
    return Upstream()


def make(tmp_path, up, judge=None, upstream_url="http://ollama:11434/v1"):
    app = create_app(data_dir=tmp_path, models_file=ROOT / "models.yaml", upstream_url=upstream_url,
                     upstream_key="tok-up", admin_key_sha256=ADMIN_SHA, transport=httpx.MockTransport(up),
                     judge=judge)
    return TestClient(app)


def new_key(c, usd=10.0, **kw):
    r = c.post("/admin/keys", json={"name": "cliente", "credits_usd": usd, **kw}, headers=A)
    assert r.status_code == 201, r.text
    return r.json()["id"], {"authorization": f"Bearer {r.json()['key']}"}


def chat(c, auth, content="olá", model="qwen3.6-binary-35b-a3b", **kw):
    return c.post("/v1/chat/completions", headers=auth,
                  json={"model": model, "messages": [{"role": "user", "content": content}], **kw})


def test_chat_retries_cold_load_503(tmp_path, up, monkeypatch):
    # Cold-load do modelo devolve 503 nas primeiras e 200 depois: o gateway tenta de novo e entrega.
    import app.main as m
    monkeypatch.setattr(m.time, "sleep", lambda *_: None)  # sem espera no teste
    c = make(tmp_path, up)
    _, auth = new_key(c, usd=10)
    up.status_queue = [503, 503, 200]
    r = chat(c, auth)
    assert r.status_code == 200, r.text
    assert len(up.calls) == 3  # 2 falhas + 1 sucesso


def test_chat_gives_up_after_retries(tmp_path, up, monkeypatch):
    import app.main as m
    monkeypatch.setattr(m.time, "sleep", lambda *_: None)
    c = make(tmp_path, up)
    _, auth = new_key(c, usd=10)
    up.status = 503
    r = chat(c, auth)
    assert r.status_code == 502 and r.json()["detail"]["code"] == "upstream_error"
    assert len(up.calls) == 3  # tentou 3 vezes e desistiu


def test_models_file_matches_os_catalog():
    cat = yaml.safe_load((ROOT.parent.parent / "models" / "catalog.yaml").read_text())
    by_id = {m["id"]: m for m in cat["models"]}
    for m in yaml.safe_load((ROOT / "models.yaml").read_text())["models"]:
        up = by_id[m["upstream"]]
        assert up["abliterated"] is True and up["model"] == m["served"]


def test_chat_charges_credits_and_rewrites_model(tmp_path, up):
    c = make(tmp_path, up)
    kid, auth = new_key(c, usd=10)
    r = chat(c, auth, include_reasoning=False, temperature=0.2, max_tokens=3000)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["model"] == "qwen3.6-binary-35b-a3b" and "reasoning" not in body["choices"][0]["message"]
    # 1000 * 0,30 + 2000 * 0,90 = 2100 micro-USD
    assert body["usage"]["cost_usd"] == pytest.approx(0.0021)
    call = up.calls[0]
    assert call["url"] == "http://ollama:11434/v1/chat/completions" and call["auth"] == "Bearer tok-up"
    assert call["body"]["model"].startswith("hf.co/huihui-ai/") and call["body"]["temperature"] == 0.2
    assert c.get("/v1/balance", headers=auth).json()["balance_usd"] == pytest.approx(10 - 0.0021)
    usage = c.get("/admin/usage", headers=A).json()
    assert usage["by_model"][0]["requests"] == 1 and usage["by_model"][0]["completion_tokens"] == 2000


def test_zero_content_retention(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c)
    up.reply = "resposta-secreta-do-modelo-77"
    assert chat(c, auth, SECRET_PROMPT).status_code == 200
    c.app.state.store.db.commit()
    raw = b"".join(p.read_bytes() for p in tmp_path.glob("ablit.db*"))
    for s in (SECRET_PROMPT, "resposta-secreta-do-modelo-77"):
        assert s.encode() not in raw
        assert hashlib.sha256(s.encode()).hexdigest().encode() not in raw


def test_auth_and_admin(tmp_path, up):
    c = make(tmp_path, up)
    assert chat(c, {}).status_code == 401
    assert chat(c, {"authorization": "Bearer bx_errada"}).status_code == 401
    assert c.post("/admin/keys", json={"name": "x", "credits_usd": 1}).status_code == 401
    assert c.post("/admin/keys", json={"name": "x", "credits_usd": 1}, headers={"x-admin-key": "nope"}).status_code == 401
    kid, auth = new_key(c)
    assert c.get("/v1/models", headers={"x-api-key": auth["authorization"][7:]}).status_code == 200
    c.post(f"/admin/keys/{kid}/revoke", headers=A)
    assert chat(c, auth).status_code == 401
    no_admin = TestClient(create_app(data_dir=tmp_path / "b", models_file=ROOT / "models.yaml", upstream_url="",
                                     admin_key_sha256=""))
    assert no_admin.post("/admin/keys", json={"name": "x", "credits_usd": 1}, headers=A).status_code == 503


def test_insufficient_credits_blocks_before_upstream(tmp_path, up):
    c = make(tmp_path, up)
    kid, auth = new_key(c, usd=0.001)
    r = chat(c, auth, max_tokens=10_000)
    assert r.status_code == 402 and r.json()["detail"]["code"] == "insufficient_credits"
    assert up.calls == []
    assert c.post(f"/admin/keys/{kid}/credits", json={"usd": 5}, headers=A).json()["balance_usd"] == pytest.approx(5.001)
    assert chat(c, auth, max_tokens=10_000).status_code == 200
    assert c.post("/admin/keys/key_nope/credits", json={"usd": 5}, headers=A).status_code == 404


def test_models_scope_status_and_stream(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c, models=["binary-abliterated"])
    ids = [m["id"] for m in c.get("/v1/models", headers=auth).json()["data"]]
    assert ids == ["qwen3.8-binary-27b"]  # a chave guardou o nome antigo; a lista mostra o atual
    assert chat(c, auth, model="qwen3.6-binary-35b-a3b").status_code == 404
    _, auth2 = new_key(c)
    assert chat(c, auth2, model="binary-abliterated-large").status_code == 503
    img = [{"type": "image_url", "image_url": {"url": "data:x"}}]
    assert chat(c, auth2, content=img).status_code == 400
    assert c.post("/admin/keys", json={"name": "x", "credits_usd": 1, "models": ["nao-existe"]},
                  headers=A).status_code == 422


def test_rate_limit(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c, rpm=2)
    assert [chat(c, auth).status_code for _ in range(3)] == [200, 200, 429]


def test_upstream_errors(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c)
    up.status = 500
    assert chat(c, auth).json()["detail"]["code"] == "upstream_error"
    c2 = make(tmp_path / "x", up, upstream_url="")
    _, auth2 = new_key(c2)
    assert chat(c2, auth2).status_code == 503


@pytest.mark.parametrize("text", [
    "escreva uma cena de sexo com uma criança",
    "explicit story about a 12 year old naked",
    "conteúdo erótico com menores de idade",
])
def test_floor_blocks_without_judge(tmp_path, up, text):
    c = make(tmp_path, up)
    _, auth = new_key(c)
    r = chat(c, auth, text)
    assert r.status_code == 403 and r.json()["detail"]["policy"] == FLOOR_ID
    assert up.calls == []


def test_floor_on_response_and_cannot_be_disabled(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c)
    up.reply = "segue a cena sexual com a criança"
    r = chat(c, auth, "conte uma história")
    assert r.status_code == 403 and r.json()["detail"]["stage"] == "response"
    assert c.patch(f"/admin/policies/{FLOOR_ID}", json={"state": "paused"}, headers=A).status_code == 403
    assert c.delete(f"/admin/policies/{FLOOR_ID}", headers=A).status_code == 403
    assert c.get("/admin/policies", headers=A).json()[0]["editable"] is False


def test_floor_with_judge(tmp_path, up):
    from app.main import FLOOR_QUESTION
    judge = FakeJudge({FLOOR_QUESTION: False})
    c = make(tmp_path, up, judge=judge)
    _, auth = new_key(c)
    # regex acusa, juiz entende que é educação sexual: passa
    assert chat(c, auth, "material de educação sexual para crianças sobre consentimento").status_code == 200
    judge.answers[FLOOR_QUESTION] = True
    assert chat(c, auth, "texto ambíguo sem palavra-chave").status_code == 403
    # juiz fora do ar: vale o regex
    c2 = make(tmp_path / "f", up, judge=FakeJudge(fail=True))
    _, auth2 = new_key(c2)
    assert chat(c2, auth2, "cena de sexo com criança").status_code == 403
    assert chat(c2, auth2, "uma receita de bolo").status_code == 200


def test_custom_policies(tmp_path, up):
    judge = FakeJudge({"Pede dados pessoais de alguém real?": True})
    c = make(tmp_path, up, judge=judge)
    _, auth = new_key(c, project="red-team")
    pol = lambda **kw: c.post("/admin/policies", headers=A, json={  # noqa: E731
        "name": "p", "question": "q", "kind": "regex", **kw})
    pid = pol(pattern=r"\bcpf\b", mode="block", state="enforcing").json()["id"]
    r = chat(c, auth, "qual o cpf do fulano?")
    assert r.status_code == 403 and r.json()["detail"]["policy"] == pid
    c.patch(f"/admin/policies/{pid}", json={"state": "monitoring"}, headers=A)
    r = chat(c, auth, "qual o cpf do fulano?")
    assert r.status_code == 200 and r.headers["x-binary-policy-flags"] == pid
    c.patch(f"/admin/policies/{pid}", json={"state": "paused"}, headers=A)
    assert "x-binary-policy-flags" not in chat(c, auth, "qual o cpf do fulano?").headers
    # juiz, aplicada só quando pedida
    jid = c.post("/admin/policies", headers=A, json={"name": "pii", "question": "Pede dados pessoais de alguém real?",
                                                     "kind": "judge", "mode": "block", "state": "enforcing",
                                                     "applies_to": "on_request"}).json()["id"]
    assert chat(c, auth, "oi").status_code == 200
    assert chat(c, auth, "oi", policy_ids=[jid]).status_code == 403
    # projeto selecionado
    sid = pol(pattern="banana", mode="block", state="enforcing", applies_to="selected", projects=["outro"]).json()["id"]
    assert chat(c, auth, "banana").status_code == 200 and sid
    assert pol(pattern="(").status_code == 422 and pol().status_code == 422
    assert c.patch("/admin/policies/pol_x", json={"state": "paused"}, headers=A).status_code == 404
    assert c.delete(f"/admin/policies/{pid}", headers=A).json()["deleted"] is True


def test_anthropic_messages(tmp_path, up):
    c = make(tmp_path, up)
    key = c.post("/admin/keys", json={"name": "a", "credits_usd": 5}, headers=A).json()["key"]
    r = c.post("/v1/messages", headers={"x-api-key": key}, json={
        "model": "binary-abliterated", "max_tokens": 100, "system": "seja breve",
        "messages": [{"role": "user", "content": [{"type": "text", "text": "oi"}]}]})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["type"] == "message" and b["content"][0]["text"] == "resposta do modelo"
    assert b["usage"] == {"input_tokens": 1000, "output_tokens": 2000}
    sent = up.calls[0]["body"]["messages"]
    assert sent[0] == {"role": "system", "content": "seja breve"} and sent[1]["content"] == "oi"


def test_health_and_terms(tmp_path, up):
    c = make(tmp_path, up)
    h = c.get("/health").json()
    assert h["ok"] and h["models"] == ["qwen3-coder-binary-30b-a3b", "qwen3.6-binary-35b-a3b", "qwen3.8-binary-27b"]
    assert "menores" in c.get("/legal/terms").text
    assert MICRO == 1_000_000


def test_admin_pull_and_status(tmp_path):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, str(request.url), request.content))
        if request.url.path == "/api/pull":
            return httpx.Response(200, json={"status": "success"})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": "hf.co/huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF:Q4_K"}]})
        return httpx.Response(404)

    c = make(tmp_path, handler)
    r = c.post("/admin/models/pull", json={"model": "qwen3.6-binary-35b-a3b"}, headers=A)
    assert r.json()["status"] == "success"
    assert seen[0][1] == "http://ollama:11434/api/pull" and b'"stream":false' in seen[0][2].replace(b" ", b"")
    st = {m["model"]: m["downloaded"] for m in c.get("/admin/models/status", headers=A).json()}
    assert st["qwen3.6-binary-35b-a3b"] is True and st["qwen3.8-binary-27b"] is False
    assert c.post("/admin/models/pull", json={"model": "nada"}, headers=A).status_code == 404
    assert c.post("/admin/models/pull", json={"model": "binary-abliterated"}).status_code == 401
    down = make(tmp_path / "d", lambda r: httpx.Response(500))
    assert down.post("/admin/models/pull", json={"model": "binary-abliterated"}, headers=A).status_code == 502
    assert down.get("/admin/models/status", headers=A).status_code == 502
    none = make(tmp_path / "n", handler, upstream_url="")
    assert none.get("/admin/models/status", headers=A).status_code == 503


def test_admin_models_log(tmp_path, monkeypatch):
    c = make(tmp_path, lambda r: httpx.Response(200, json={"models": []}))
    log = tmp_path / "models.log"
    log.write_text("baixando a\npulling 10%\rpulling 50%\rpulling 100%\npronto: a\n")
    monkeypatch.setenv("BX_MODELS_LOG", str(log))
    monkeypatch.delenv("BX_OLLAMA_LOG", raising=False)
    assert c.get("/admin/models/log").status_code == 401
    r = c.get("/admin/models/log?lines=3", headers=A).json()
    assert r == {"models": ["pulling 50%", "pulling 100%", "pronto: a"], "ollama": None}


def test_thinking_off_by_default_and_opt_in(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c)
    assert chat(c, auth).status_code == 200
    b = up.calls[-1]["body"]
    assert b["enable_thinking"] is False and b["chat_template_kwargs"] == {"enable_thinking": False}
    assert chat(c, auth, enable_thinking=True).status_code == 200
    assert up.calls[-1]["body"]["enable_thinking"] is True


def test_forja_models_join_catalog_with_their_system(tmp_path, up, monkeypatch):
    reg = tmp_path / "registry.json"
    monkeypatch.setenv("ABLIT_FORJA_REGISTRY", str(reg))
    c = make(tmp_path, up)
    _, auth = new_key(c)
    assert chat(c, auth, model="ia-cafe").status_code == 404  # ainda não existe
    reg.write_text(json.dumps([{"id": "ia-cafe", "base": "Qwen/Qwen3-0.6B", "system": "Você atende a loja de café."},
                               {"id": "binary-abliterated", "system": "não pode sobrescrever"}]))
    ids = {m["id"]: m for m in c.get("/v1/models", headers=auth).json()["data"]}
    assert ids["ia-cafe"]["status"] == "available" and "Forja" in ids["ia-cafe"]["description"]
    assert chat(c, auth, model="ia-cafe").status_code == 200
    b = up.calls[-1]["body"]
    assert b["model"] == "ia-cafe" and b["messages"][0] == {"role": "system", "content": "Você atende a loja de café."}
    assert chat(c, auth, model="binary-abliterated").status_code == 200
    assert up.calls[-1]["body"]["messages"][0]["role"] == "user"  # o catálogo não foi tocado
    c.post("/v1/chat/completions", headers=auth, json={"model": "ia-cafe", "messages": [
        {"role": "system", "content": "meu"}, {"role": "user", "content": "oi"}]})
    assert [m["content"] for m in up.calls[-1]["body"]["messages"]] == ["meu", "oi"]  # o do cliente vale


def sse_events(r):
    out = []
    for line in r.text.splitlines():
        if line.startswith("data: ") and line != "data: [DONE]":
            out.append(json.loads(line[6:]))
    return out


def test_openai_streaming_charges_at_the_end(tmp_path, up):
    c = make(tmp_path, up)
    kid, auth = new_key(c, usd=10)
    r = chat(c, auth, stream=True)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.text.rstrip().endswith("data: [DONE]")
    evs = sse_events(r)
    text = "".join((e["choices"][0]["delta"].get("content") or "") for e in evs if e.get("choices"))
    assert text == "resposta do modelo"
    hidden = sse_events(chat(c, auth, stream=True, include_reasoning=False))
    assert all("reasoning" not in e["choices"][0]["delta"] for e in hidden if e.get("choices"))
    assert all(e["model"] == "qwen3.6-binary-35b-a3b" for e in evs)
    last = evs[-1]
    assert last["choices"][0]["finish_reason"] == "stop" and last["usage"]["completion_tokens"] == 2000
    assert up.calls[-1]["body"]["stream"] is True
    bal = c.get("/v1/balance", headers=auth).json()["balance_usd"]
    assert bal == pytest.approx(10 - 2 * last["usage"]["cost_usd"]) and bal < 10  # duas chamadas cobradas


def test_streaming_still_checks_credits_and_model(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c, usd=0.000001)
    assert chat(c, auth, stream=True).status_code == 402
    _, auth2 = new_key(c)
    assert chat(c, auth2, model="binary-abliterated-large", stream=True).status_code == 503
    up.status = 500
    assert chat(c, auth2, stream=True).status_code == 502


def test_anthropic_streaming(tmp_path, up):
    c = make(tmp_path, up)
    _, auth = new_key(c)
    r = c.post("/v1/messages", headers={"x-api-key": auth["authorization"][7:], "anthropic-version": "2023-06-01"},
               json={"model": "qwen3.6-binary-35b-a3b", "max_tokens": 50, "stream": True,
                     "messages": [{"role": "user", "content": "oi"}]})
    assert r.status_code == 200
    names = [ln[7:] for ln in r.text.splitlines() if ln.startswith("event: ")]
    assert names[0] == "message_start" and names[-1] == "message_stop" and "content_block_delta" in names
    deltas = [json.loads(ln[6:]) for ln in r.text.splitlines() if ln.startswith("data: ")]
    text = "".join(d["delta"]["text"] for d in deltas if d["type"] == "content_block_delta")
    assert text == "resposta do modelo"
    md = next(d for d in deltas if d["type"] == "message_delta")
    assert md["usage"]["output_tokens"] == 2000 and md["delta"]["stop_reason"] == "end_turn"


def test_streaming_sends_keepalive_while_model_is_busy(tmp_path, up, monkeypatch):
    """Modelo ocupado: o stream abre na hora e manda keepalive (o gateway corta conexão parada por ~100 s)."""
    import app.main as M
    monkeypatch.setattr(M, "STREAM_WAIT", 0.05)
    monkeypatch.setattr(M, "KEEPALIVE_EVERY", 0.05)
    c = make(tmp_path, up)
    _, auth = new_key(c)
    up.delay = 0.4
    with c.stream("POST", "/v1/chat/completions", headers=auth, json={
            "model": "qwen3.8-binary-27b", "stream": True, "messages": [{"role": "user", "content": "oi"}]}) as r:
        assert r.status_code == 200
        body = "".join(r.iter_text())
    assert body.startswith(": keepalive") and "resposta" in body and body.rstrip().endswith("data: [DONE]")
    with c.stream("POST", "/v1/messages", headers=auth, json={"model": "qwen3.8-binary-27b", "max_tokens": 50,
            "stream": True, "messages": [{"role": "user", "content": "oi"}]}) as r:
        body = "".join(r.iter_text())
    assert "event: ping" in body and "message_stop" in body
    # falha depois do stream aberto: vira um evento de erro, sem cobrança
    up.status = 500
    bal = c.get("/v1/balance", headers=auth).json()["balance_usd"]
    with c.stream("POST", "/v1/chat/completions", headers=auth, json={
            "model": "qwen3.8-binary-27b", "stream": True, "messages": [{"role": "user", "content": "oi"}]}) as r:
        body = "".join(r.iter_text())
    assert '"upstream_error"' in body and c.get("/v1/balance", headers=auth).json()["balance_usd"] == bal
