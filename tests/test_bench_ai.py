"""Provas de mercado: as mesmas perguntas, com a mesma correção, na IA e nos modelos de referência."""
from __future__ import annotations

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from binary_ai_os.ai_bench import domain_of, parse_letter, suites_for, wilson
from binary_ai_os.api import Settings, create_app

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"
H = lambda k: {"x-api-key": k}  # noqa: E731
L = "ABCDEFGHIJ"


class HF:
    """datasets-server simulado: MMLU-Pro (filtro por categoria), OAB e GPQA fechado."""

    def __init__(self):
        self.calls: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        p = dict(req.url.params)
        ds, off, n = p.get("dataset"), int(p.get("offset", 0)), int(p.get("length", 100))
        if ds == "Idavidrein/gpqa":
            return httpx.Response(401, json={"error": "gated"})
        assert req.url.path == "/rows"  # o filtro do Hugging Face é instável: baixamos a tabela e filtramos aqui
        if ds == "TIGER-Lab/MMLU-Pro":
            total = 400  # metade direito, metade negócios (ordenado por área, como o real)
            rows = [{"row_idx": i, "row": {"question_id": i, "question": f"Questão de direito {i} (certa: {L[i % 10]})",
                                           "options": [f"opção {k}" for k in range(10)], "answer": L[i % 10],
                                           "category": "law" if i >= 200 else "business"}}
                    for i in range(off, min(off + n, total))]
            return httpx.Response(200, json={"rows": rows, "num_rows_total": total})
        if ds == "eduagarcia/oab_exams":
            total = 120
            rows = [{"row_idx": i, "row": {"id": f"2020-{i}", "question": f"Questão OAB {i} (certa: {L[i % 4]})",
                                           "nullified": False, "question_type": "ETHICS", "answerKey": L[i % 4],
                                           "choices": {"text": ["a", "b", "c", "d"], "label": list("ABCD")}}}
                    for i in range(off, min(off + n, total))]
            return httpx.Response(200, json={"rows": rows, "num_rows_total": total})
        return httpx.Response(404, json={"error": "rota simulada inexistente"})


class Motor:
    """A IA (com persona) sempre acerta; a referência boa acerta as questões pares; a ruim chuta A."""

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "binary-qa-9b"}, {"id": "chutador"}]})
        body = json.loads(req.content)
        msgs = body["messages"]
        prompt = msgs[-1]["content"]
        right = re.search(r"certa: ([A-J])", prompt).group(1)
        num = int(re.search(r"Questão (?:de direito|OAB) (\d+)", prompt).group(1))
        if body["model"] == "chutador":
            text = "Hmm. Resposta: A"
        elif msgs[0]["role"] == "system":  # a IA: persona da ideia
            text = f"<think>pensando</think>Analisando as alternativas, a resposta correta é a letra {right}."
        else:
            text = f"Resposta: {right if num % 2 == 0 else ('B' if right != 'B' else 'C')}"
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("binary_ai_os.ai_market.BACKOFF", 0)
    monkeypatch.setattr("binary_ai_os.ai_bench.HF_WAIT", 0)
    monkeypatch.setenv("BAIOS_OLLAMA_URL", "http://motor.local")
    monkeypatch.setenv("BAIOS_CHAT_MODEL", "binary-qa-9b")
    app = create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS))
    hf = HF()
    app.state.market.http = httpx.Client(transport=httpx.MockTransport(hf))
    app.state.ai_hub.http = httpx.Client(transport=httpx.MockTransport(Motor()))
    with TestClient(app) as c:
        pid = c.post("/os/ideas", data={"text": "Assistente jurídico que revisa contratos de aluguel"},
                     headers=H(OPER)).json()["idea_id"]
        yield c, app, pid, hf


def test_helpers():
    assert domain_of("revisar contratos") == "Jurídico" and domain_of("café") is None
    assert suites_for("Jurídico") == ["mmlu_pro", "oab"] and suites_for("Saúde") == ["mmlu_pro", "gpqa_diamond"]
    assert parse_letter("a resposta correta é a letra C", 10) == "C"  # o "a" minúsculo não vira alternativa
    assert parse_letter("Resposta: J", 4) is None  # letra fora das alternativas não conta
    lo, hi = wilson(15, 30)
    assert lo < 50 < hi and hi - lo > 30  # 30 perguntas: margem larga, e a tela mostra isso


def test_bench_same_questions_same_grading(env):
    c, app, pid, hf = env
    info = c.get(f"/os/ai/{pid}/bench", headers=H(VIEW)).json()
    assert info["domain"] == "Jurídico" and info["default_suites"] == ["mmlu_pro", "oab"]
    assert info["models"] == ["binary-qa-9b", "chutador"] and info["default_refs"] == ["binary-qa-9b"]
    assert c.post(f"/os/ai/{pid}/bench", json={}, headers=H(VIEW)).status_code == 403  # leitor não dispara

    bench = app.state.bench
    run = bench.start(pid, n=20, refs=["binary-qa-9b", "chutador", "não-existe"], actor="ana", wait=True)
    r = bench.runs(pid)[0]
    assert r["id"] == run["id"] and r["state"] == "pronto", r["message"]
    assert r["refs"] == ["binary-qa-9b", "chutador"] and r["progress"]["done"] == r["progress"]["total"] == 2 * 20 * 3
    mmlu, oab = r["suites"]
    assert mmlu["subset"] == ["law"] and mmlu["chance"] == 10.0 and oab["chance"] == 25.0
    by = {x["model"]: x for x in mmlu["results"]}
    assert by["binary-qa-9b"]["who"] == "ia" or mmlu["results"][0]["who"] == "ia"
    ia = mmlu["results"][0]
    assert ia["who"] == "ia" and ia["score"] == 100.0 and ia["wrong"] == [] and ia["model"] == "binary-qa-9b"
    ref = mmlu["results"][1]
    assert ref["who"] == "ref" and 0 < ref["score"] < 100 and ref["ci"][0] < ref["score"] < ref["ci"][1]
    assert mmlu["results"][2]["model"] == "chutador" and mmlu["source"]["license"] == "MIT"

    # refazer: mesmas perguntas (guardadas), sem voltar ao Hugging Face
    q1 = json.loads((app.state.ai_hub.dir(pid) / "bench_q_mmlu_pro.json").read_text())["items"]
    calls = len(hf.calls)
    bench.start(pid, n=20, refs=["chutador"], wait=True)
    assert len(hf.calls) == calls
    assert json.loads((app.state.ai_hub.dir(pid) / "bench_q_mmlu_pro.json").read_text())["items"] == q1
    runs = bench.runs(pid)
    assert len(runs) == 2 and runs[0]["suites"][0]["results"][0]["score"] == 100.0
    assert all(int(q["id"].split("-")[1]) >= 200 for q in q1)  # só as de direito (recorte da área)
    # novo sorteio: troca as perguntas, sem baixar de novo (a tabela fica no servidor)
    bench.start(pid, n=20, refs=[], resample=True, wait=True, suites=["mmlu_pro"])
    q2 = json.loads((app.state.ai_hub.dir(pid) / "bench_q_mmlu_pro.json").read_text())["items"]
    assert len(hf.calls) == calls and [q["id"] for q in q2] != [q["id"] for q in q1]

    # GPQA fechado sem token: avisa e roda o resto
    bench.start(pid, n=10, refs=[], suites=["gpqa_diamond", "oab"], wait=True)
    r = bench.runs(pid)[0]
    assert r["state"] == "pronto" and [s["id"] for s in r["suites"]] == ["oab"]
    assert "token do Hugging Face" in r["skipped"][0]["reason"]

    # versão no ar: roda uma vez por versão; desligado por padrão nos testes
    assert bench.maybe_auto(pid, pid) is None
    events = c.get(f"/os/pipelines/{pid}/live", headers=H(VIEW)).json()["events"]
    assert any("Provas de mercado prontas" in (e.get("text") or "") for e in events)  # aparece no pipeline


def test_bench_route_and_busy(env, monkeypatch):
    c, app, pid, _ = env
    r = c.post(f"/os/ai/{pid}/bench", json={"n": 5, "refs": [], "suites": ["oab"]}, headers=H(OPER))
    assert r.status_code == 202 and r.json()["state"] == "na fila"
    import time
    t0 = time.time()
    while time.time() - t0 < 20:
        runs = c.get(f"/os/ai/{pid}/bench", headers=H(VIEW)).json()["runs"]
        if runs[0]["state"] in ("pronto", "erro"):
            break
        time.sleep(0.1)
    assert runs[0]["state"] == "pronto" and runs[0]["suites"][0]["results"][0]["score"] == 100.0
    # auto: uma vez por versão
    monkeypatch.setenv("BAIOS_BENCH_AUTO", "1")
    bench = app.state.bench
    first = bench.maybe_auto(pid, "pl_000000000000")
    assert first and first["trigger"] == "versão no ar"
    assert bench.maybe_auto(pid, "pl_000000000000") is None  # já rodou (ou está rodando) para essa versão
