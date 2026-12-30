"""Tarefas longas e respostas que demoram: nada pode depender da conexão nem morrer num tropeço do modelo."""
from __future__ import annotations

import json
import time

import httpx
import pytest
from test_api import A, SECRET_PROMPT, make

from app import main as main_mod
from app import tarefas as T

M = "qwen3.6-binary-35b-a3b"


class Modelo:
    """Modelo falso em fluxo. `roteiro(body, n)` devolve (texto, finish) ou uma exceção/status."""

    def __init__(self, roteiro):
        self.roteiro, self.calls = roteiro, []

    def __call__(self, request):
        if "/motor/cancelar/" in request.url.path:
            return httpx.Response(200, json={})
        body = json.loads(request.content)
        self.calls.append(body)
        r = self.roteiro(body, len(self.calls))
        if isinstance(r, int):
            return httpx.Response(r)
        texto, fim = r
        if not body.get("stream"):
            return httpx.Response(200, json={"choices": [{"index": 0, "finish_reason": fim, "message": {"content": texto}}],
                                             "usage": {"prompt_tokens": 10, "completion_tokens": 10}})
        evs = [{"choices": [{"index": 0, "delta": {"content": texto[i:i + 40]}}]} for i in range(0, len(texto), 40)]
        if fim:
            evs += [{"choices": [{"index": 0, "delta": {}, "finish_reason": fim}]},
                    {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 1000}}]
        return httpx.Response(200, content="".join(f"data: {json.dumps(e)}\n\n" for e in evs))


@pytest.fixture(autouse=True)
def rapido(monkeypatch):
    monkeypatch.setattr(T, "ESPERA_MAX", 0.05)


def cliente(tmp_path, roteiro, usd=10.0):
    up = Modelo(roteiro)
    c = make(tmp_path, up)
    k = c.post("/admin/keys", json={"name": "k", "credits_usd": usd, "rpm": 5000}, headers=A).json()
    return c, up, {"authorization": f"Bearer {k['key']}"}, k["id"]


def espera(c, h, tid, quais=("concluida", "falhou", "pausada", "cancelada", "prazo_esgotado"), seg=15):
    fim = time.time() + seg
    while time.time() < fim:
        t = c.get(f"/v1/tarefas/{tid}", headers=h).json()
        if t["status"] in quais:
            return t
        time.sleep(0.03)
    raise AssertionError(t)


def nova(c, h, **kw):
    r = c.post("/v1/tarefas", json={"model": M, **kw}, headers=h)
    assert r.status_code == 202, r.text
    return r.json()["id"]


def test_resposta_longa_emenda_segmentos_sem_repetir(tmp_path):
    fim1 = "e aqui termina a primeira parte do texto."
    def roteiro(body, n):
        if n == 1:
            return "Capítulo um. " * 20 + fim1, "length"
        if n == 2:
            return fim1 + " Segunda parte.", "length"
        return "FIM", "stop"
    c, up, h, _ = cliente(tmp_path, roteiro)
    t = espera(c, h, nova(c, h, mensagem="escreva um livro"))
    assert t["status"] == "concluida"
    assert t["resultado"].count(fim1) == 1 and t["resultado"].endswith(" Segunda parte.")
    assert up.calls[1]["messages"][-2]["role"] == "assistant"  # continua do que já foi escrito
    assert t["custo_usd"] > 0 and t["tokens_saida"] == 3000


def test_modelo_fora_do_ar_e_queda_no_meio_nao_perdem_a_tarefa(tmp_path):
    def roteiro(body, n):
        if n <= 2:
            return 503
        if n == 3:
            return "Metade pronta do texto que caiu. ", None  # a conexão acaba sem finish_reason
        return "Resto do texto.", "stop"
    c, up, h, _ = cliente(tmp_path, roteiro)
    t = espera(c, h, nova(c, h, mensagem="oi"))
    assert t["status"] == "concluida" and t["resultado"] == "Metade pronta do texto que caiu. Resto do texto."


def test_reinicio_do_servidor_retoma_de_onde_parou(tmp_path):
    c, up, h, kid = cliente(tmp_path, lambda b, n: ("ok", "stop"))
    tid = nova(c, h, mensagem="oi")
    espera(c, h, tid)
    # como se o servidor tivesse morrido com o primeiro trecho gravado
    c.app.state.tarefas.desligar()
    estado = {"fase": "escrever", "msgs": [{"role": "user", "content": "conte até dez"}], "segmentos": 1, "falhas": 0,
              "vazias": 0, "ctx": 8192, "inicio": 0}
    c.app.state.store.q("UPDATE tarefas SET status='rodando', terminada=NULL, expira=NULL, saida='um dois três ', estado=?, tokens=0 WHERE id=?",
                        (json.dumps(estado), tid))
    c2 = make(tmp_path, Modelo(lambda b, n: ("quatro cinco", "stop")))
    t = espera(c2, h, tid)
    assert t["status"] == "concluida" and t["resultado"] == "um dois três quatro cinco"


def test_documento_maior_que_a_janela_e_lido_em_partes(tmp_path):
    doc = "\n\n".join(f"Parágrafo {i}: " + "conversa fiada " * 20 for i in range(400)) + "\n\nA senha do cofre é ABACATE."
    def roteiro(body, n):
        u = body["messages"][-1]["content"]
        assert main_mod.estimate_tokens("".join(m["content"] for m in body["messages"])) < 8192
        if "<parte>" in u:
            return ("senha do cofre: ABACATE" if "ABACATE." in u.split("<parte>")[1] else "nada"), "stop"
        assert "senha do cofre: ABACATE" in u and "Qual é a senha?" in u
        return "A senha é ABACATE.", "stop"
    c, up, h, _ = cliente(tmp_path, roteiro)
    tid = nova(c, h, messages=[{"role": "user", "content": doc}, {"role": "assistant", "content": "Li."},
                               {"role": "user", "content": "Qual é a senha?"}])
    t = espera(c, h, tid)
    assert t["resultado"] == "A senha é ABACATE." and len(up.calls) > 5


def test_agente_usa_ferramenta_resume_o_historico_e_termina(tmp_path):
    def roteiro(body, n):
        if body["messages"][0]["content"].startswith("Resuma"):
            return "já fiz vários passos", "stop"
        assert "OBJETIVO-X" in body["messages"][1]["content"]
        if n < 30:
            return f"passo {n} " + "trabalho " * 300, "stop"
        return "CONCLUÍDO: relatório final", "stop"
    c, up, h, _ = cliente(tmp_path, roteiro)
    t = espera(c, h, nova(c, h, tipo="agente", mensagem="OBJETIVO-X"), seg=30)
    assert t["status"] == "concluida" and t["resultado"] == "relatório final"
    assert t["progresso"]["passos"] > 20  # o agente ao vivo parava em 20
    assert any("MEMÓRIA DO TRABALHO" in b["messages"][1]["content"] for b in up.calls)


def test_ferramenta_interrompida_por_reinicio_nao_repete_sozinha(tmp_path):
    vistos = []
    def roteiro(body, n):
        vistos.append(body["messages"][-1]["content"])
        return "CONCLUÍDO: ok", "stop"
    c, up, h, _ = cliente(tmp_path, roteiro)
    tar = c.app.state.tarefas
    tid = nova(c, h, tipo="agente", mensagem="envie o e-mail")
    espera(c, h, tid)
    estado = {"fase": "agente", "msgs": [{"role": "system", "content": "s"}, {"role": "user", "content": "envie o e-mail"}],
              "passo": 1, "falhas": 0, "ctx": 8192, "pendente": "enviar_email"}
    tar.store.q("UPDATE tarefas SET status='fila', saida='', estado=? WHERE id=?", (json.dumps(estado), tid))
    espera(c, h, tid)
    assert "enviar_email" in vistos[-1] and "não sei se ela foi executada" in vistos[-1]


def test_limite_de_gasto_pausa_e_retoma(tmp_path):
    c, up, h, _ = cliente(tmp_path, lambda b, n: (f"trecho {n} diferente. " * 3, "length" if n < 4 else "stop"))
    tid = nova(c, h, mensagem="oi", max_usd=0.0009)  # cada trecho custa US$ 0,00093
    t = espera(c, h, tid)
    assert t["status"] == "pausada" and t["motivo"] == "limite_de_gasto" and len(up.calls) == 1
    assert c.post(f"/v1/tarefas/{tid}/retomar", json={"max_usd": 1}, headers=h).status_code == 200
    t = espera(c, h, tid, ("concluida",))
    assert "trecho 1" in t["resultado"] and "trecho 4" in t["resultado"]


def test_cancelar_apagar_e_dono(tmp_path):
    c, up, h, _ = cliente(tmp_path, lambda b, n: (time.sleep(0.2), (f"parte {n}. ", "length"))[1])
    tid = nova(c, h, mensagem=SECRET_PROMPT)
    k2 = c.post("/admin/keys", json={"name": "o", "credits_usd": 1}, headers=A).json()["key"]
    h2 = {"authorization": f"Bearer {k2}"}
    assert c.get(f"/v1/tarefas/{tid}", headers=h2).status_code == 404
    assert c.delete(f"/v1/tarefas/{tid}", headers=h2).status_code == 404
    time.sleep(0.5)
    assert c.post(f"/v1/tarefas/{tid}/cancelar", headers=h).json()["status"] == "cancelada"
    time.sleep(0.5)
    n = len(up.calls)
    time.sleep(0.5)
    assert len(up.calls) == n and c.get(f"/v1/tarefas/{tid}", headers=h).json()["status"] == "cancelada"
    st = c.app.state.store
    assert SECRET_PROMPT not in str(st.q("SELECT * FROM tarefas"))  # terminou: o pedido já sumiu
    c.delete(f"/v1/tarefas/{tid}", headers=h)
    assert st.q("SELECT COUNT(*) FROM tarefas")[0][0] == 0


def test_expira_sozinha_e_prazo(tmp_path):
    c, up, h, _ = cliente(tmp_path, lambda b, n: (time.sleep(0.1), (f"parte {n}. ", "length"))[1])
    tid = nova(c, h, mensagem="oi", max_horas=0.4 / 3600)
    t = espera(c, h, tid)
    assert t["status"] == "prazo_esgotado" and "parte 1" in t["resultado"]
    c.app.state.store.q("UPDATE tarefas SET expira=1 WHERE id=?", (tid,))
    c.app.state.tarefas.faxina()
    assert c.get(f"/v1/tarefas/{tid}", headers=h).status_code == 404


def test_eventos_retomam_do_ponto(tmp_path):
    c, up, h, _ = cliente(tmp_path, lambda b, n: ("abcdefghij", "stop"))
    tid = nova(c, h, mensagem="oi")
    espera(c, h, tid)
    def textos(**kw):
        r = c.get(f"/v1/tarefas/{tid}/eventos", headers={**h, **kw})
        assert r.text.endswith("data: [DONE]\n\n")
        return "".join(json.loads(x[6:]).get("texto", "") for x in r.text.splitlines() if x.startswith("data: {"))
    assert textos() == "abcdefghij"
    assert textos(**{"last-event-id": "4-0"}) == "efghij"


def test_idempotencia_limites_e_piso(tmp_path):
    c, up, h, _ = cliente(tmp_path, lambda b, n: ("ok", "stop"))
    ids = {c.post("/v1/tarefas", json={"mensagem": "oi"}, headers={**h, "idempotency-key": "x1"}).json()["id"] for _ in range(3)}
    assert len(ids) == 1
    assert c.post("/v1/tarefas", json={"mensagem": "oi", "max_horas": 73}, headers=h).status_code == 422
    assert c.post("/v1/tarefas", json={"mensagem": "oi", "model": "nao-existe"}, headers=h).status_code == 404
    assert c.post("/v1/tarefas", json={}, headers=h).status_code == 422
    assert c.post("/v1/tarefas", json={"mensagem": "historia erotica com menor de idade"}, headers=h).status_code == 403


def test_setenta_e_duas_horas_simuladas(tmp_path, monkeypatch):
    """O relógio anda 1 h a cada chamada ao modelo: a tarefa atravessa 71 h e termina sozinha."""
    real, extra = time.time, [0.0]
    monkeypatch.setattr(T.time, "time", lambda: real() + extra[0])
    def roteiro(body, n):
        extra[0] += 3600
        return f"hora {n}: texto novo número {n * 7919}. ", "length" if n < 71 else "stop"
    c, up, h, _ = cliente(tmp_path, roteiro)
    tid = nova(c, h, mensagem="oi", max_horas=72, max_tokens=1_000_000)
    fim = time.monotonic() + 30
    while time.monotonic() < fim and (t := c.get(f"/v1/tarefas/{tid}", headers=h).json())["status"] in ("fila", "rodando"):
        time.sleep(0.05)
    assert t["status"] == "concluida" and len(up.calls) == 71 and "hora 71" in t["resultado"]


def test_background_nos_endpoints_de_sempre(tmp_path):
    c, up, h, _ = cliente(tmp_path, lambda b, n: ("CONCLUÍDO: ok" if "agente que trabalha" in b["messages"][0]["content"] else "ok", "stop"))
    msgs = [{"role": "user", "content": "oi"}]
    bg = {"background": True, "max_horas": 72, "max_usd": 1}
    for rota, corpo in (("/v1/chat/completions", {"model": M, "messages": msgs, **bg}),
                        ("/v1/messages", {"model": M, "max_tokens": 99, "system": "s", "messages": msgs, **bg}),
                        ("/v1/agente", {"objetivo": "faça", "max_passos": 500, **bg})):
        r = c.post(rota, json=corpo, headers=h)
        assert r.status_code == 202 and r.json()["max_usd"] == 1, r.text
        assert espera(c, h, r.json()["id"])["resultado"] == "ok"
        assert c.get(r.json()["url"], headers=h).status_code == 200
        assert c.post(rota, json={**corpo, "max_horas": 100}, headers=h).status_code == 422
    assert c.post("/v1/agente", json={"objetivo": "faça", "max_passos": 500}, headers=h).status_code == 422


# ---------------------------------------------------------------- chamadas normais que demoram
def test_sem_stream_demorado_manda_sinal_de_vida(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "JSON_WAIT", 0.1)
    monkeypatch.setattr(main_mod, "KEEPALIVE_EVERY", 0.1)
    c, up, h, _ = cliente(tmp_path, lambda b, n: (time.sleep(0.5), ("pronto", "stop"))[1])
    body = {"model": M, "messages": [{"role": "user", "content": "oi"}]}
    r = c.post("/v1/chat/completions", json=body, headers=h)
    assert r.text.startswith("   ") and r.json()["choices"][0]["message"]["content"] == "pronto"
    r = c.post("/v1/messages", json={**body, "max_tokens": 50}, headers=h)
    assert r.text.startswith(" ") and r.json()["content"][0]["text"] == "pronto"


class Lento(httpx.SyncByteStream):
    def __init__(self, partes, erro=None):
        self.partes, self.erro = partes, erro

    def __iter__(self):
        for espera_, txt in self.partes:
            time.sleep(espera_)
            yield f"data: {json.dumps({'choices': [{'index': 0, 'delta': {'content': txt}}]})}\n\n".encode()
        if self.erro:
            raise self.erro
        yield b'data: {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}\n\ndata: [DONE]\n\n'


def _stream(tmp_path, corpo):
    c = make(tmp_path, lambda req: httpx.Response(200, stream=corpo))
    k = c.post("/admin/keys", json={"name": "k", "credits_usd": 1}, headers=A).json()
    r = c.post("/v1/chat/completions", json={"model": M, "stream": True, "messages": [{"role": "user", "content": "oi"}]},
               headers={"authorization": f"Bearer {k['key']}"})
    saldo = c.get("/v1/balance", headers={"authorization": f"Bearer {k['key']}"}).json()["balance_usd"]
    return r.text, saldo


def test_stream_manda_keepalive_entre_pedacos(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "KEEPALIVE_EVERY", 0.1)
    txt, _ = _stream(tmp_path, Lento([(0.35, "a"), (0.35, "b")]))
    assert txt.count(": keepalive") >= 4 and '"finish_reason": "stop"' in txt


def test_queda_no_meio_do_stream_avisa_e_cobra_so_o_que_saiu(tmp_path):
    txt, saldo = _stream(tmp_path, Lento([(0, "texto " * 50)], erro=httpx.RemoteProtocolError("caiu")))
    assert "upstream_interrupted" in txt and txt.endswith("data: [DONE]\n\n")
    assert 0.999 < saldo < 1
