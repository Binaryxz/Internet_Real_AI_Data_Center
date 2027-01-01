"""Motor de modelos do nó (deploy/orbit/motor.py): download conferido, reaproveitamento do Ollama, RAM e roteamento."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import textwrap
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("motor", ROOT / "deploy/orbit/motor.py")
motor_mod = importlib.util.module_from_spec(spec)
sys.modules["motor"] = motor_mod
spec.loader.exec_module(motor_mod)

BLOB = b"GGUF" + bytes(range(256)) * 300
SHA = hashlib.sha256(BLOB).hexdigest()

FAKE_COLI = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, sys, pathlib
    from http.server import BaseHTTPRequestHandler, HTTPServer
    a = sys.argv[1:]
    if a[0] == "import":
        out = pathlib.Path(a[a.index("--out") + 1]); out.mkdir(parents=True, exist_ok=True)
        (out / "config.json").write_text("{{}}"); sys.exit(0)
    port, mid = int(a[a.index("--port") + 1]), a[a.index("--model-id") + 1]
    class H(BaseHTTPRequestHandler):
        def log_message(self, *x): pass
        def _send(self, obj):
            b = json.dumps(obj).encode(); self.send_response(200)
            self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b)))
            self.end_headers(); self.wfile.write(b)
        def do_GET(self): self._send({{"data": [{{"id": mid}}]}})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            self._send({{"model": body["model"], "choices": [{{"message": {{"content": "oi do colibri"}}}}]}})
    HTTPServer(("127.0.0.1", port), H).serve_forever()
""")


def config(**over):
    m = {"id": "binary-abliterated", "aliases": ["hf.co/x/y:Q4"], "repo": "x/y", "revision": "abc",
         "file": "y.gguf", "sha256": SHA, "size": len(BLOB), "ram_gb": 4, **over}
    return {"colibri": {"repo": "nope", "commit": "nope"}, "models": [m]}


def hf_transport(content=BLOB, fail_first=False, seen=None):
    state = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(str(req.url))
        if "/api/pull" in req.url.path:
            return httpx.Response(500)
        rng = req.headers.get("range")
        start = int(rng.split("=")[1].split("-")[0]) if rng else 0
        state["n"] += 1
        if fail_first and state["n"] == 1:  # corta no meio: a próxima tentativa continua de onde parou
            return httpx.Response(200, content=content[: len(content) // 3])
        return httpx.Response(206 if start else 200, content=content[start:])
    return httpx.Client(transport=httpx.MockTransport(handler))


def make(tmp_path, ram=64, http=None, **over):
    m = motor_mod.Motor(tmp_path, config(**over), ollama_url="http://ollama.invalid", ram_gb=ram,
                        http=http or hf_transport())
    c = tmp_path / "colibri/src/c"
    c.mkdir(parents=True)
    (c / "qwen36").write_text("")
    (c / "coli").write_text(FAKE_COLI)
    (c / "coli").chmod(0o755)
    return m


def wait_state(m, want, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if m.models[0].state == want:
            return
        time.sleep(0.05)
    raise AssertionError(m.models[0])


def test_download_resumes_and_checks_sha(tmp_path):
    seen = []
    m = make(tmp_path, http=hf_transport(fail_first=True, seen=seen))
    path = m.via_hf(m.models[0])
    assert path and path.read_bytes() == BLOB
    assert seen[-1] == "https://huggingface.co/x/y/resolve/abc/y.gguf"
    assert (tmp_path / "gguf/.conferidos" / f"{SHA}.{len(BLOB)}").exists()


def test_wrong_sha_is_refused(tmp_path):
    m = make(tmp_path, http=hf_transport(content=b"x" * len(BLOB)))
    assert m.via_hf(m.models[0]) is None


def test_reuses_ollama_blob_without_downloading(tmp_path):
    seen = []
    m = make(tmp_path, http=hf_transport(seen=seen))
    blob = tmp_path / "ollama/blobs" / f"sha256-{SHA}"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(BLOB)
    path = m.fetch(m.models[0])
    assert path.is_symlink() and path.resolve() == blob and seen == []


def test_needs_ram_is_reported(tmp_path):
    m = make(tmp_path, ram=8, ram_gb=17)
    m.prepare(m.models[0])
    assert m.models[0].state == "falta RAM" and "17 GB" in m.models[0].detail


def test_router_serves_ready_model_and_aliases(tmp_path):
    m = make(tmp_path)
    m.prepare(m.models[0])
    try:
        assert m.models[0].state == "no ar", m.models[0]
        c = TestClient(motor_mod.create_app(m))
        for name in ("binary-abliterated", "hf.co/x/y:Q4"):
            r = c.post("/v1/chat/completions", json={"model": name, "messages": [{"role": "user", "content": "oi"}]})
            assert r.status_code == 200 and r.json()["model"] == "binary-abliterated"
            assert r.json()["choices"][0]["message"]["content"] == "oi do colibri"
        names = {t["name"] for t in c.get("/api/tags").json()["models"]}
        assert {"binary-abliterated", "hf.co/x/y:Q4"} <= names
        assert c.post("/api/pull", json={"model": "hf.co/x/y:Q4", "stream": False}).json() == {"status": "success"}
        assert c.get("/motor/status").json()["models"][0]["state"] == "no ar"
    finally:
        m.stop()


def test_router_says_when_model_is_not_ready(tmp_path):
    m = make(tmp_path, ram=8, ram_gb=17)  # denso de 17 GB não cabe em 8, nem despejando tudo
    c = TestClient(motor_mod.create_app(m))
    # grande demais para caber: o roteador espera, vê que não sobe (falta RAM) e devolve 503 "não pronto".
    r = c.post("/v1/chat/completions", json={"model": "binary-abliterated", "messages": []})
    assert r.status_code == 503 and r.json()["error"]["type"] in ("model_not_ready", "model_loading")
    wait_state(m, "falta RAM")
    r2 = c.post("/v1/chat/completions", json={"model": "binary-abliterated", "messages": []})
    assert r2.status_code == 503 and r2.json()["error"]["type"] == "model_not_ready"


def test_idle_model_is_evicted_to_load_another(tmp_path):
    # dois modelos de 12 GB num contêiner de 24 (margem 4 → 20 úteis): só um cabe por vez.
    cfg = {"colibri": {"repo": "nope", "commit": "nope"}, "models": [
        {"id": "a", "aliases": ["hf.co/x/a:Q4"], "repo": "x/a", "revision": "r", "file": "a.gguf",
         "sha256": SHA, "size": len(BLOB), "ram_gb": 12},
        {"id": "b", "aliases": ["hf.co/x/b:Q4"], "repo": "x/b", "revision": "r", "file": "b.gguf",
         "sha256": SHA, "size": len(BLOB), "ram_gb": 12}]}
    m = motor_mod.Motor(tmp_path, cfg, ollama_url="http://ollama.invalid", ram_gb=24, http=hf_transport())
    c = tmp_path / "colibri/src/c"
    c.mkdir(parents=True)
    (c / "qwen36").write_text("")
    (c / "coli").write_text(FAKE_COLI)
    (c / "coli").chmod(0o755)
    cl = TestClient(motor_mod.create_app(m))
    try:
        m.prepare(m.models[0])  # o primeiro sobe (12 ≤ 20)
        assert m.models[0].state == "no ar"
        m.prepare(m.models[1])  # o segundo não cabe junto
        assert m.models[1].state == "falta RAM"
        for _ in range(200):  # pedir o segundo: descarrega o primeiro (ocioso) e sobe o segundo
            r = cl.post("/v1/chat/completions", json={"model": "b", "messages": []})
            if r.status_code == 200:
                break
            time.sleep(0.05)
        assert m.models[1].state == "no ar", (m.models[0], m.models[1])
        assert m.models[0].state == "em espera"  # o primeiro foi descarregado
        assert m.used_ram() == 12  # só um residente
    finally:
        m.stop()


def test_models_json_matches_catalog():
    import yaml
    cfg = json.loads((ROOT / "deploy/orbit/models.json").read_text())
    cat = {m["model"]: m for m in yaml.safe_load((ROOT / "models/catalog.yaml").read_text())["models"]}
    for m in cfg["models"]:
        assert m["aliases"][0] in cat, m["id"]
        assert cat[m["aliases"][0]]["hf_revision"] == m["revision"], m["id"]
        assert len(m["sha256"]) == 64 and m["size"] > 1e9


def test_forja_registry_models_are_served(tmp_path):
    m = make(tmp_path)
    g = tmp_path / "os/forja/fj_1/out/ia-cafe.gguf"
    g.parent.mkdir(parents=True)
    g.write_bytes(BLOB)
    (tmp_path / "os/forja/registry.json").write_text(json.dumps([
        {"id": "ia-cafe", "file": str(g), "sha256": SHA, "size": len(BLOB), "ram_gb": 2, "job": "fj_1"},
        {"id": "ia-sem-gguf", "file": None}]))
    c = TestClient(motor_mod.create_app(m))
    try:
        assert c.post("/motor/reload").json() == {"added": ["ia-cafe"]}
        t0 = time.time()
        while m.find("ia-cafe").state != "no ar" and time.time() - t0 < 15:
            time.sleep(0.05)
        r = c.post("/v1/chat/completions", json={"model": "ia-cafe", "messages": []})
        assert r.status_code == 200 and r.json()["model"] == "ia-cafe", r.text
        assert c.post("/motor/reload").json() == {"added": []}
    finally:
        m.stop()


def test_dead_model_process_is_revived(tmp_path):
    m = make(tmp_path)
    m.prepare(m.models[0])
    try:
        mod = m.models[0]
        assert mod.state == "no ar"
        old = mod.proc.pid
        mod.proc.kill()
        mod.proc.wait()
        c = TestClient(motor_mod.create_app(m))
        # o processo caiu: o roteador religa e SEGURA o pedido até voltar, respondendo 200 no mesmo pedido
        r = c.post("/v1/chat/completions", json={"model": "binary-abliterated", "messages": [{"role": "user", "content": "oi"}]})
        assert r.status_code == 200, r.text
        assert mod.proc.pid != old and mod.proc.poll() is None  # religado com processo novo
        assert "religando" in (tmp_path / "models.log").read_text() if (tmp_path / "models.log").exists() else True
    finally:
        m.stop()


def test_moe_model_starts_with_less_ram_when_short(tmp_path):
    m = make(tmp_path, ram=20, ram_gb=20, min_ram_gb=10)
    m.prepare(m.models[0])
    try:
        mod = m.models[0]
        assert mod.state == "no ar", mod
        assert mod.ram_used == 16 and "16 GB" in mod.detail  # 20 do contêiner - 4 de margem
        assert m.used_ram() == 16
    finally:
        m.stop()


def test_dense_model_still_refused_when_short(tmp_path):
    m = make(tmp_path, ram=20, ram_gb=20)
    m.prepare(m.models[0])
    assert m.models[0].state == "falta RAM"


def test_model_waits_its_turn_while_another_is_busy(tmp_path):
    """Só cabe um modelo: quem chega enquanto o outro responde espera a vez em vez de levar 503."""
    cfg = {"colibri": {"repo": "nope", "commit": "nope"}, "models": [
        {"id": i, "aliases": [f"hf.co/x/{i}:Q4"], "repo": f"x/{i}", "revision": "r", "file": f"{i}.gguf",
         "sha256": SHA, "size": len(BLOB), "ram_gb": 12} for i in ("a", "b")]}
    m = motor_mod.Motor(tmp_path, cfg, ollama_url="http://ollama.invalid", ram_gb=24, http=hf_transport())
    c = tmp_path / "colibri/src/c"
    c.mkdir(parents=True)
    (c / "qwen36").write_text("")
    (c / "coli").write_text(FAKE_COLI)
    (c / "coli").chmod(0o755)
    cl = TestClient(motor_mod.create_app(m))
    try:
        m.prepare(m.models[0])
        m.prepare(m.models[1])
        assert [x.state for x in m.models] == ["no ar", "falta RAM"]
        m.models[0].inflight = 1  # "a" está no meio de uma resposta longa
        threading.Timer(1.5, lambda: setattr(m.models[0], "inflight", 0)).start()
        t0 = time.time()
        r = cl.post("/v1/chat/completions", json={"model": "b", "messages": []})
        assert r.status_code == 200 and time.time() - t0 > 1.4
        assert m.models[0].state == "em espera" and m.models[1].inflight == 0
    finally:
        m.stop()


def test_download_paralelo_continua_do_part_antigo(tmp_path, monkeypatch):
    """O .part da versão anterior (sequencial, sem mapa) é aproveitado; cada pedaço vai para o lugar certo."""
    monkeypatch.setattr(motor_mod, "PEDACO", 7)
    pedidos, falhas = [], {"n": 2}

    def handler(req):
        de, ate = map(int, req.headers["range"].split("=")[1].split("-"))
        if falhas["n"]:
            falhas["n"] -= 1
            return httpx.Response(503)
        pedidos.append(de)
        return httpx.Response(206, content=BLOB[de: ate + 1])
    m = make(tmp_path, http=httpx.Client(transport=httpx.MockTransport(handler)))
    m.pausa = 0
    (tmp_path / "gguf").mkdir(exist_ok=True)
    (tmp_path / "gguf/y.gguf.part").write_bytes(BLOB[:15])
    p = m.fetch(m.models[0])
    assert p.read_bytes() == BLOB and min(pedidos) == 14
    assert sorted(x.name for x in (tmp_path / "gguf").iterdir() if x.is_file()) == ["y.gguf"]


def test_baixando_responde_na_hora_com_a_porcentagem(tmp_path):
    m = make(tmp_path)
    m.models[0].state, m.models[0].detail = "baixando", "42% a 30 MB/s"
    t0 = time.time()
    r = TestClient(motor_mod.create_app(m)).post("/v1/chat/completions", json={"model": "binary-abliterated", "messages": []})
    assert r.status_code == 503 and "42%" in r.text and r.json()["error"]["type"] == "model_loading" and time.time() - t0 < 3


def test_quem_desiste_sai_da_fila_e_nao_roda(tmp_path):
    """Um pedido por vez no modelo. O que desistiu na fila nunca chega ao modelo; o que desistiu rodando libera a vez."""
    import asyncio
    chegou, travado = [], []

    async def cenario():
        m = make(tmp_path)
        app = motor_mod.create_app(m)
        m.models[0].state, m.models[0].port = "no ar", 1
        m.models[0].proc = type("P", (), {"poll": lambda s: None})()
        real = httpx.AsyncClient.send

        async def send(self, req, **kw):
            if req.url.port != 1:
                return await real(self, req, **kw)
            n = json.loads(req.content)["n"]
            chegou.append(n)
            if n == 1:
                try:
                    await asyncio.sleep(30)
                except asyncio.CancelledError:
                    travado.append("solto")
                    raise

            class Corpo(httpx.AsyncByteStream):
                async def __aiter__(self):
                    yield json.dumps({"n": n}).encode()
            return httpx.Response(200, stream=Corpo(), request=req)
        httpx.AsyncClient.send = send
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://m") as c:
                def pede(n):
                    return asyncio.ensure_future(c.post("/v1/chat/completions", json={"model": "binary-abliterated", "n": n},
                                                        headers={"x-bx-pedido": f"p{n}"}))
                a, b, d = pede(1), None, None
                await asyncio.sleep(0.1)
                b = pede(2)
                await asyncio.sleep(0.05)
                d = pede(3)
                await asyncio.sleep(0.1)
                assert chegou == [1] and m.models[0].inflight == 3
                assert (await c.post("/motor/cancelar/p2")).json()["cancelado"]
                assert (await b).status_code == 499
                await c.post("/motor/cancelar/p1")
                assert (await a).status_code == 499
                r = await asyncio.wait_for(d, 3)
                assert r.json() == {"n": 3} and chegou == [1, 3] and travado == ["solto"] and m.models[0].inflight == 0
                assert not (await c.post("/motor/cancelar/p1")).json()["cancelado"]
        finally:
            httpx.AsyncClient.send = real
    asyncio.run(cenario())


def test_dois_modelos_de_20_gb_nao_dividem_o_no(tmp_path):
    """No nó de 46,9 GB: 17 + 20 convivem; o segundo de 20 tira os outros em vez de sufocar a memória."""
    cfg = {"colibri": {"repo": "nope", "commit": "nope"}, "models": [
        {"id": i, "aliases": [f"hf.co/x/{i}:Q4"], "repo": f"x/{i}", "revision": "r", "file": f"{i}.gguf", "sha256": SHA,
         "size": len(BLOB), "ram_gb": g, **({"min_ram_gb": 10} if g == 20 else {})} for i, g in (("a", 17), ("b", 20), ("c", 20))]}
    m = motor_mod.Motor(tmp_path, cfg, ollama_url="http://ollama.invalid", ram_gb=46.9, http=hf_transport())
    c = tmp_path / "colibri/src/c"
    c.mkdir(parents=True)
    (c / "qwen36").write_text("")
    (c / "coli").write_text(FAKE_COLI)
    (c / "coli").chmod(0o755)
    cl = TestClient(motor_mod.create_app(m))
    try:
        for x in m.models:
            m.prepare(x)
        assert [x.state for x in m.models] == ["no ar", "no ar", "falta RAM"]
        for nome, ligados in (("c", {"c"}), ("b", {"b"}), ("a", {"a", "b"})):
            assert cl.post("/v1/chat/completions", json={"model": nome, "messages": []}).status_code == 200
            assert {x.id for x in m.models if x.state == "no ar"} == ligados
            assert m.used_ram() <= 38.9
    finally:
        m.stop()


def test_threads_respeitam_a_cota_do_conteiner(tmp_path, monkeypatch):
    (tmp_path / "cpu.max").write_text("1200000 100000\n")
    (tmp_path / "cpu.stat").write_text("usage_usec 5\nnr_periods 200\nnr_throttled 50\nthrottled_usec 9\n")
    assert motor_mod.cpus(tmp_path)[1] == 12 and motor_mod.cpu_segurada(tmp_path) == (200, 50)
    (tmp_path / "cpu.max").write_text("max 100000\n")
    assert motor_mod.cpus(tmp_path)[1] is None
    assert motor_mod.cpus(tmp_path / "nada")[1] is None and motor_mod.cpu_segurada(tmp_path / "nada") == (0, 0)
    monkeypatch.delenv("BX_THREADS_POR_MODELO", raising=False)
    for cpus, n in (((64, 12.0), "12"), ((8, None), "8"), ((4, 12.0), "4"), ((4, 0.5), "4")):
        monkeypatch.setattr(motor_mod, "cpus", lambda c=cpus: c)
        e = motor_mod.ambiente_modelo()
        assert e["OMP_NUM_THREADS"] == n and e["COLI_NO_OMP_TUNE"] == "1" and "PATH" in e
    monkeypatch.setattr(motor_mod, "cpus", lambda: (16, 12.0))
    assert motor_mod.ambiente_modelo(2)["OMP_NUM_THREADS"] == "6"  # dois modelos dividem a cota
    cfg = json.loads((ROOT / "deploy/orbit/models.json").read_text())
    assert motor_mod.Motor(tmp_path, cfg, ram_gb=46.9).juntos() == 2
    monkeypatch.setenv("BX_MODELOS", "binary-abliterated-flash")
    assert motor_mod.Motor(tmp_path, cfg, ram_gb=29.3).juntos() == 1
    monkeypatch.setenv("BX_THREADS_POR_MODELO", "6")
    assert motor_mod.ambiente_modelo()["OMP_NUM_THREADS"] == "6"


def imagem_llama(tmp_path, estraga=False):
    """Registro de mentira com uma camada: um "llama-server" que é um script, chamado pelo carregador da imagem."""
    import io
    import tarfile
    falso = textwrap.dedent(f"""\
        #!{sys.executable}
        import json, os, sys
        from http.server import BaseHTTPRequestHandler, HTTPServer
        a = sys.argv[1:]
        pega = lambda k: a[a.index(k) + 1]
        class H(BaseHTTPRequestHandler):
            def log_message(self, *x): pass
            def _send(self, obj):
                b = json.dumps(obj).encode(); self.send_response(200)
                self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b)))
                self.end_headers(); self.wfile.write(b)
            def do_GET(self): self._send({{"status": "ok"}})
            def do_POST(self):
                self.rfile.read(int(self.headers["content-length"]))
                self._send({{"pasta": os.path.basename(os.getcwd()), "modelo": pega("--model"), "ctx": pega("--ctx-size"), "alias": pega("--alias")}})
        HTTPServer(("127.0.0.1", int(pega("--port"))), H).serve_forever()
    """).encode()
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as tar:
        for nome, c in {"app/llama-server": b"x", "usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2": falso,
                        "usr/lib/x86_64-linux-gnu/libstdc++.so.6": b"x", "usr/lib/x86_64-linux-gnu/libperl.so.5": b"x", "etc/passwd": b"x"}.items():
            i = tarfile.TarInfo(nome)
            i.size, i.mode = len(c), 0o755
            tar.addfile(i, io.BytesIO(c))
    camada = b.getvalue()

    def handler(req):
        if req.url.path == "/token":
            return httpx.Response(200, json={"token": "t"})
        if "/blobs/" in req.url.path:
            return httpx.Response(200, content=b"outra coisa" if estraga else camada)
        de, ate = (int(x) for x in req.headers["range"].split("=")[1].split("-"))
        return httpx.Response(206, content=BLOB[de:ate + 1])
    partes = [{"file": f"Q4/m-0000{n}-of-00002.gguf", "sha256": SHA, "size": len(BLOB)} for n in (1, 2)]
    cfg = {**config(engine="llama", partes=partes, file=partes[0]["file"], contexto=4096),
           "llama": {"registro": "reg.test", "imagem": "a/b", "versao": "v1", "camadas": [hashlib.sha256(camada).hexdigest()]}}
    return motor_mod.Motor(tmp_path, cfg, ollama_url="http://ollama.invalid", ram_gb=64, http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_modelo_em_partes_roda_no_llama_server(tmp_path):
    m = imagem_llama(tmp_path)
    try:
        m.prepare(m.models[0])
        assert m.models[0].state == "no ar", m.models[0]
        r = TestClient(motor_mod.create_app(m)).post("/v1/chat/completions", json={"model": "hf.co/x/y:Q4", "messages": []}).json()
        assert r["pasta"] == "app" and r["modelo"].endswith("gguf/Q4/m-00001-of-00002.gguf") and r["ctx"] == "4096" and r["alias"] == "binary-abliterated"
        assert (tmp_path / "gguf/Q4/m-00002-of-00002.gguf").read_bytes() == BLOB  # o segundo pedaço fica ao lado do primeiro
        d = tmp_path / "llama/v1"
        assert (d / "usr/lib/x86_64-linux-gnu/libstdc++.so.6").exists() and not (d / "etc").exists() and not (d / "usr/lib/x86_64-linux-gnu/libperl.so.5").exists()
        assert m.status()["models"][0]["engine"] == "llama" and not (tmp_path / "colibri/src").exists()
    finally:
        m.stop()


def test_llama_server_adulterado_nao_entra(tmp_path):
    m = imagem_llama(tmp_path, estraga=True)
    m.prepare(m.models[0])
    assert m.models[0].state == "baixado" and "sha256 errado" in m.engine_error and not (tmp_path / "llama/v1").exists()


def test_modelo_dedicado_so_sobe_na_maquina_dele(tmp_path, monkeypatch):
    cfg = json.loads((ROOT / "deploy/orbit/models.json").read_text())
    assert "binary-abliterated-max" not in [x.id for x in motor_mod.Motor(tmp_path, cfg, ram_gb=46.9).models]
    (tmp_path / "api").mkdir()
    f = tmp_path / "api/motores.json"
    f.write_text(json.dumps({"binary-abliterated-max": {"url": "https://a.b", "token": "t"}}))
    m = motor_mod.Motor(tmp_path, cfg, ram_gb=46.9)
    assert list(m.remotos) == ["binary-abliterated-max"] and len(m.models) == 4
    f.write_text("{}")
    m.ler_remotos()
    assert not m.remotos and len(m.models) == 4  # sem a máquina dele, não volta para o nó do site
    monkeypatch.setenv("BX_MODELOS", "binary-abliterated-max")
    (tmp_path / "x").mkdir()
    d = motor_mod.Motor(tmp_path / "x", cfg, ram_gb=46.9)
    assert [x.id for x in d.models] == ["binary-abliterated-max"] and d.models[0].ram_gb <= d.ram_gb - d.margem
    assert sum(p["size"] for p in d.models[0].partes) == 35184587040
