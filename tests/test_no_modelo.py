"""Modelo em máquina própria: site -> motor do site -> no_modelo (outra máquina) -> motor de lá, com servidores de verdade."""
import asyncio
import contextlib
import hashlib
import importlib.util
import json
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def modulo(nome):
    spec = importlib.util.spec_from_file_location(f"{nome}_nm", ROOT / f"deploy/orbit/{nome}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


motor_mod, no_mod = modulo("motor"), modulo("no_modelo")
TOKEN = "token-de-teste"
SHA = hashlib.sha256(TOKEN.encode()).hexdigest()


@contextlib.contextmanager
def servidor(app):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    srv = uvicorn.Server(uvicorn.Config(app, log_level="critical"))
    t = threading.Thread(target=srv.run, kwargs={"sockets": [s]}, daemon=True)
    t.start()
    while not srv.started:
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{s.getsockname()[1]}"
    finally:
        srv.should_exit = srv.force_exit = True
        t.join(5)
        s.close()


@pytest.fixture
def rede(tmp_path):
    """(cliente do motor do site, o que o modelo de lá viu, motor do site)"""
    visto, la = [], FastAPI()

    @la.get("/motor/status")
    def status():
        return {"models": [{"id": "m1", "state": "no ar", "detail": "porta 1"}]}

    @la.post("/motor/cancelar/{rid}")
    def cancelar(rid: str):
        visto.append(("cancelado", rid))
        return {}

    @la.post("/v1/chat/completions")
    async def chat(request: Request):
        b = await request.json()
        visto.append((b["model"], b["messages"]))
        modo = b["messages"]
        if modo == "erro":
            return JSONResponse({"error": {"message": "contexto grande demais"}}, status_code=400)
        if modo in ("lento", "trava"):
            await asyncio.sleep(0.7 if modo == "lento" else 30)
        if b.get("stream"):
            async def g():
                for i in range(3):
                    yield f"data: pedaço {i}\n\n".encode()
                    await asyncio.sleep(0.05)
                    if modo == "cai" and i == 1:
                        raise RuntimeError("caiu")
            return StreamingResponse(g(), media_type="text/event-stream")
        return {"ok": "ação"}

    cfg = {"colibri": {}, "models": [{"id": i, "aliases": [f"apelido-{i}"], "repo": "x", "revision": "r", "file": "f", "sha256": "s",
                                      "size": 1, "ram_gb": 20} for i in ("m1", "m2")]}
    with servidor(la) as url_la, servidor(no_mod.create_app(url_la, SHA, vivo=0.2)) as url_no:
        (tmp_path / "api").mkdir()
        (tmp_path / "api/motores.json").write_text(json.dumps({"m1": {"url": url_no, "token": TOKEN}}))
        m = motor_mod.Motor(tmp_path, cfg, ollama_url="http://127.0.0.1:9", ram_gb=10)
        with servidor(motor_mod.create_app(m)) as url, httpx.Client(base_url=url, timeout=20) as c:
            yield c, visto, m, url_no


def pede(c, modo, **k):
    return c.post("/v1/chat/completions", json={"model": "apelido-m1", "messages": modo, **k.pop("corpo", {})}, **k)


def test_encaminha_normal_stream_e_erro(rede):
    c, visto, m, _ = rede
    assert [x.id for x in m.models] == ["m2"]  # o remoto não ocupa memória aqui
    assert pede(c, "oi").json() == {"ok": "ação"} and visto[-1] == ("m1", "oi")
    r = pede(c, "oi", corpo={"stream": True})
    assert r.text == "data: pedaço 0\n\ndata: pedaço 1\n\ndata: pedaço 2\n\n" and "event-stream" in r.headers["content-type"]
    r = pede(c, "erro")
    assert r.status_code == 400 and "contexto" in r.text
    assert pede(c, "lento").json() == {"ok": "ação"}  # atravessa vários sinais de vida
    m.olhar_remotos()
    st = {x["id"]: x for x in c.get("/motor/status").json()["models"]}
    assert st["m1"]["state"] == "no ar" and st["m1"]["engine"] == "remoto" and TOKEN not in json.dumps(st) + repr(m.remotos)
    assert "apelido-m1" in [x["name"] for x in c.get("/api/tags").json()["models"]]


def test_queda_no_meio_nao_parece_resposta_inteira(rede):
    with pytest.raises(httpx.HTTPError):
        pede(rede[0], "cai", corpo={"stream": True})


@pytest.mark.parametrize("stream", [False, True])
def test_quem_desiste_solta_o_modelo_de_la(rede, stream):
    c, visto, _, _ = rede
    with pytest.raises(httpx.ReadTimeout):
        pede(c, "trava", corpo={"stream": stream}, headers={"x-bx-pedido": "p1"}, timeout=0.6)
    c.post("/motor/cancelar/p1")  # o site avisa assim que o cliente desliga
    fim = time.time() + 5
    while ("cancelado", "p1") not in visto and time.time() < fim:
        time.sleep(0.05)
    assert ("cancelado", "p1") in visto


def test_token_e_maquina_fora_do_ar(rede):
    c, visto, m, url_no = rede
    n = len(visto)
    for h in ({}, {"x-motor-token": "errado"}):
        assert httpx.post(f"{url_no}/v1/chat/completions", json={}, headers=h).status_code == 401
        assert httpx.get(f"{url_no}/motor/status", headers=h).status_code == 401
    assert httpx.get(f"{url_no}/health").json()["ok"] and len(visto) == n
    assert httpx.post(f"{url_no}/v1/outra", json={}, headers={"x-motor-token": TOKEN}).status_code == 404
    m.remotos["m1"].token = "errado"
    assert pede(c, "oi").status_code == 503
    m.olhar_remotos()
    assert m.remotos["m1"].state == "falhou"
    m.remotos["m1"].url = "http://127.0.0.1:9"
    r = pede(c, "oi")
    assert r.status_code == 503 and r.json()["error"]["type"] == "model_not_ready"
    with pytest.raises(RuntimeError):
        no_mod.create_app("http://x", "")


def test_maquina_dedicada_serve_so_o_dela(tmp_path, monkeypatch):
    cfg = json.loads((ROOT / "deploy/orbit/models.json").read_text())
    monkeypatch.setenv("BX_MODELOS", "binary-abliterated-flash")
    assert [x.id for x in motor_mod.Motor(tmp_path, cfg, ram_gb=26).models] == ["binary-abliterated-flash"]
    monkeypatch.setenv("BX_MODELOS", "nao-existe")
    with pytest.raises(ValueError):
        motor_mod.Motor(tmp_path, cfg, ram_gb=26)


def test_trocar_a_lista_sem_reiniciar(tmp_path, monkeypatch):
    cfg = json.loads((ROOT / "deploy/orbit/models.json").read_text())
    m = motor_mod.Motor(tmp_path, cfg, ram_gb=46.9)
    voltou = []
    monkeypatch.setattr(m, "prepare", voltou.append)
    (tmp_path / "api").mkdir()
    f = tmp_path / "api/motores.json"
    f.write_text(json.dumps({"binary-abliterated": {"url": "https://a.b/", "token": "t"}, "desconhecido": {"url": "https://x", "token": "t"}}))
    with TestClient(motor_mod.create_app(m)) as c:
        c.post("/motor/reload")
        assert list(m.remotos) == ["binary-abliterated"] and len(m.models) == 3
        f.write_text("{}")
        c.post("/motor/reload")
    time.sleep(0.1)
    assert not m.remotos and len(m.models) == 4 and [x.id for x in voltou] == ["binary-abliterated"]
