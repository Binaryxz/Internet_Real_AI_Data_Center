import httpx
import pytest

from tests.test_api import A, chat, make, new_key


@pytest.mark.parametrize("stream", [False, True])
def test_modelo_baixando_avisa_e_nao_cobra(tmp_path, stream):
    def up(req):
        return httpx.Response(503, json={"error": {"type": "model_loading", "message": "modelo binary-x ainda está subindo (baixando 42% a 30 MB/s); tente"}})
    c = make(tmp_path, up)
    kid, auth = new_key(c)
    r = chat(c, auth, stream=stream)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "model_loading"
    assert r.json()["detail"]["message"].startswith("qwen3.6-binary-35b-a3b: baixando 42% a 30 MB/s.")
    assert c.get("/v1/balance", headers=auth).json()["balance_usd"] == 10


def test_status_do_admin_mostra_o_motor(tmp_path):
    served = "hf.co/huihui-ai/Huihui-Qwen3.6-35B-A3B-abliterated-MTP-GGUF:Q4_K"

    def up(req):
        if req.url.path == "/motor/status":
            return httpx.Response(200, json={"models": [{"aliases": [served], "state": "baixando", "detail": "42%"}]})
        return httpx.Response(200, json={"models": []})
    s = {m["model"]: m for m in make(tmp_path, up).get("/admin/models/status", headers=A).json()}
    assert s["qwen3.6-binary-35b-a3b"]["motor"] == "baixando 42%"


def test_quem_desiste_avisa_o_motor_e_nao_paga(tmp_path, monkeypatch):
    """Resposta sem stream: o cliente fecha a conexão no meio da espera."""
    import threading
    import time

    import app.main as main
    monkeypatch.setattr(main, "JSON_WAIT", 0.05)
    monkeypatch.setattr(main, "KEEPALIVE_EVERY", 0.05)
    solta, visto = threading.Event(), {}

    def up(req):
        if "/motor/cancelar/" in req.url.path:
            visto["cancelado"] = req.url.path.rsplit("/", 1)[1]
            solta.set()
            return httpx.Response(200, json={})
        visto["pedido"] = req.headers["x-bx-pedido"]
        solta.wait(5)
        return httpx.Response(200, json={"choices": [{"message": {"content": "tarde demais"}}], "usage": {"prompt_tokens": 1000, "completion_tokens": 1000}})
    c = make(tmp_path, up)
    _, auth = new_key(c)
    rota = next(r for r in c.app.routes if getattr(r, "path", "") == "/v1/chat/completions")
    key = {"id": c.get("/admin/usage", headers=A).json()["keys"][0]["id"], "credits": 10_000_000, "rpm": 60, "models": None, "owner": None,
           "name": "x", "project": "default"}
    key["wallet"] = ("keys", key["id"])
    resp = rota.endpoint(main.ChatRequest(model="qwen3.6-binary-35b-a3b", messages=[{"role": "user", "content": "oi"}]), None, key)

    async def ler_e_sair():
        it = resp.body_iterator
        await it.__anext__()
        await it.__anext__()
        await it.aclose()
    import asyncio
    asyncio.run(ler_e_sair())
    del resp
    assert solta.wait(3), "o motor não foi avisado"
    time.sleep(0.3)
    assert visto["cancelado"] == visto["pedido"]
    assert c.get("/v1/balance", headers=auth).json()["balance_usd"] == 10
