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
