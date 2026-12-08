"""Catálogo de dados: Hugging Face, Kaggle e Google Cloud Storage (todos simulados), licença e conversão."""
from __future__ import annotations

import base64
import io
import json
import stat
import time
import zipfile
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest
from fastapi.testclient import TestClient

from binary_ai_os.ai_data import Datasets, parse
from binary_ai_os.ai_market import license_info
from binary_ai_os.api import Settings, create_app

ADMIN, OPER, VIEW = "admin-key-0123456789", "oper-key-0123456789", "view-key-0123456789"
KEYS = f"root:admin:{ADMIN},ana:operator:{OPER},vic:viewer:{VIEW}"
H = lambda k: {"x-api-key": k}  # noqa: E731
KAGGLE_USER, KAGGLE_KEY = "ana", "0123456789abcdef0123456789abcdef"


def _zip(name: str, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, text)
    return buf.getvalue()


class Fontes:
    """Hugging Face, Kaggle e Google simulados; guarda o que foi pedido."""

    HF_TOTAL = 250

    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.kaggle_ok = True
        self.token_requests = 0
        self.limited = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.calls.append(req)
        u, host, path = req.url, req.url.host, req.url.path
        p = dict(u.params)
        if host == "huggingface.co":
            if path == "/api/datasets/org/antigo":
                self.limited += 1
                if self.limited == 1:  # primeira chamada: limite de chamadas
                    return httpx.Response(429, headers={"retry-after": "1"})
                return httpx.Response(200, json={"id": "org/antigo", "tags": ["license:mit"]})
            if path == "/api/datasets/org/antigo/tree/main":
                return httpx.Response(200, json=[{"type": "file", "path": "README.md", "size": 10},
                                                 {"type": "file", "path": "data/treino.csv", "size": 300},
                                                 {"type": "directory", "path": "data"}])
            if path == "/datasets/org/antigo/resolve/main/data/treino.csv":
                return httpx.Response(200, content=b"question,answer\nAbre domingo?,Sim\nTem wifi?,Tem\n")
            if path == "/api/datasets":
                if " " in p.get("search", ""):
                    return httpx.Response(200, json=[])  # como o real: casa a frase inteira no nome
                return httpx.Response(200, json=[{"id": "org/faq-pt", "downloads": 1200, "description": "FAQ em português",
                                                  "tags": ["license:cc-by-4.0", "size_categories:1K<n<10K", "language:pt"]},
                                                 {"id": "org/so-pesquisa", "downloads": 3,
                                                  "tags": ["license:cc-by-nc-4.0"]}])
            if path == "/api/datasets/org/faq-pt":
                return httpx.Response(200, json={"id": "org/faq-pt", "tags": ["license:cc-by-4.0"]})
            if path == "/api/whoami-v2":
                return httpx.Response(200, json={"name": "ana"})
        if host == "datasets-server.huggingface.co":
            if p.get("dataset") == "org/antigo":  # conjunto com script antigo: o visualizador não lê
                return httpx.Response(501, json={"error": "Dataset scripts are no longer supported"})
            if path == "/splits":
                return httpx.Response(200, json={"splits": [{"dataset": p["dataset"], "config": "default", "split": "train"},
                                                            {"dataset": p["dataset"], "config": "default", "split": "test"}]})
            if path == "/rows":
                off, n = int(p["offset"]), int(p["length"])
                rows = [{"row_idx": i, "row": {"instruction": f"Pergunta {i}?", "input": "", "output": f"Resposta {i}."}}
                        for i in range(off, min(off + n, self.HF_TOTAL))]
                return httpx.Response(200, json={"rows": rows, "num_rows_total": self.HF_TOTAL})
        if host == "www.kaggle.com":
            auth = req.headers.get("authorization", "")
            if auth != "Basic " + base64.b64encode(f"{KAGGLE_USER}:{KAGGLE_KEY}".encode()).decode() or not self.kaggle_ok:
                return httpx.Response(401, json={"message": "unauthorized"})
            if path == "/api/v1/datasets/list":
                return httpx.Response(200, json=[{"ref": "ana/vendas", "title": "Vendas da loja", "subtitle": "um ano de vendas",
                                                  "licenseName": "CC BY-NC-SA 4.0", "totalBytes": 4096, "downloadCount": 7,
                                                  "url": "/datasets/ana/vendas"}])
            if path == "/api/v1/datasets/list/ana/vendas":
                return httpx.Response(200, json={"datasetFiles": [{"name": "vendas.csv", "totalBytes": 4096},
                                                                  {"name": "logo.png", "totalBytes": 99}]})
            if path == "/api/v1/datasets/view/ana/vendas":
                return httpx.Response(404)  # sem rota de detalhe: a licença vem da busca
            if path == "/api/v1/datasets/download/ana/vendas/vendas.csv":
                csv = "produto,preco,cidade\n" + "".join(f"Café {i},{10 + i},Recife\n" for i in range(60))
                return httpx.Response(200, content=_zip("vendas.csv", csv))
        if host == "oauth2.googleapis.com" and path == "/token":
            self.token_requests += 1
            return httpx.Response(200, json={"access_token": "ya29.teste", "expires_in": 3600})
        if host == "storage.googleapis.com":
            if path == "/storage/v1/b/meu-bucket/o":
                return httpx.Response(200, json={"items": [{"name": "faq/perguntas.jsonl", "size": "120"},
                                                           {"name": "faq/foto.png", "size": "9"}]})
            if unquote(path) == "/storage/v1/b/meu-bucket/o/faq/perguntas.jsonl" and p.get("alt") == "media":
                body = "\n".join(json.dumps({"question": f"Horário {i}?", "answer": "Das 9h às 18h."}) for i in range(5))
                return httpx.Response(200, content=body.encode())
        return httpx.Response(404, json={"error": f"rota simulada inexistente: {u}"})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("binary_ai_os.ai_market.BACKOFF", 0)  # 429: tenta de novo sem esperar de verdade
    app = create_app(Settings(data_dir=tmp_path / "data", api_keys=KEYS))
    fontes = Fontes()
    app.state.market.http = httpx.Client(transport=httpx.MockTransport(fontes))
    with TestClient(app) as c:
        pid = c.post("/os/ideas", data={"text": "Atendente da loja de café"}, headers=H(OPER)).json()["idea_id"]
        yield c, app, pid, fontes


def imported(c, pid, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        jobs = c.get(f"/os/ai/{pid}/datasets/imports", headers=H(VIEW)).json()
        if jobs and all(j["state"] in ("pronto", "erro") for j in jobs):
            return jobs
        time.sleep(0.05)
    raise AssertionError("importação não terminou")


def test_license_classification():
    assert license_info("cc-by-4.0")["commercial"] is True
    assert license_info("MIT")["commercial"] is True
    assert license_info("CC0: Public Domain")["commercial"] is True
    assert license_info("cc-by-nc-4.0")["commercial"] is False
    assert license_info("Attribution-NonCommercial 4.0 International (CC BY-NC 4.0)")["commercial"] is False
    assert license_info("CC BY-NC-SA 4.0")["commercial"] is False
    assert license_info(None) == {"license": "desconhecida", "commercial": None}
    assert license_info("other")["commercial"] is None
    assert license_info("Data files © Original Authors")["commercial"] is None
    assert license_info("Finance dataset terms")["commercial"] is None  # "nc" dentro de palavra não conta


def test_formats_sharegpt_alpaca_and_table(tmp_path):
    f = tmp_path / "x.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in [
        {"conversations": [{"from": "human", "value": "Oi?"}, {"from": "gpt", "value": "Olá!"}]},
        {"instruction": "Traduza", "input": "bom dia", "output": "good morning"},
        {"produto": "Café", "preco": 12, "cidade": "Recife"},
        {"produto": "Bolo", "preco": 9, "cidade": "Olinda"},
    ]))
    recs = parse(f, "jsonl")
    assert {"prompt": "Oi?", "response": "Olá!"} in recs
    assert {"prompt": "Traduza\n\nbom dia", "response": "good morning"} in recs
    table = [r["text"] for r in recs if "text" in r]
    assert len(table) == 1 and "produto: Café; preco: 12; cidade: Recife" in table[0] and "Olinda" in table[0]


def test_huggingface_search_and_import(env):
    c, app, pid, fontes = env
    srcs = {s["id"]: s for s in c.get("/os/market/sources", headers=H(VIEW)).json()["sources"]}
    assert set(srcs) == {"huggingface", "kaggle", "gcs"} and srcs["kaggle"]["required"] and not srcs["kaggle"]["connected"]
    res = c.get("/os/market/search", params={"source": "huggingface", "q": "faq"}, headers=H(VIEW)).json()["results"]
    assert res[0]["ref"] == "org/faq-pt" and res[0]["commercial"] is True and res[0]["languages"] == ["pt"]
    assert res[1]["commercial"] is False
    # várias palavras: cai para palavra por palavra; "só em português" vira filtro de idioma
    multi = c.get("/os/market/search", params={"source": "huggingface", "q": "faq português", "lang": "pt"},
                  headers=H(VIEW)).json()["results"]
    assert multi[0]["ref"] == "org/faq-pt"
    hf = [r for r in fontes.calls if r.url.path == "/api/datasets"]
    assert {r.url.params.get("search") for r in hf[-3:]} == {"faq português", "português", "faq"}
    assert all(r.url.params.get("filter") == "language:pt" for r in hf[-3:])
    assert c.get("/os/market/files", params={"source": "huggingface", "ref": "org/faq-pt"},
                 headers=H(VIEW)).json()["files"] == [{"name": "default", "size_bytes": None}]
    # viewer não importa
    body = {"source": "huggingface", "ref": "org/faq-pt", "max_rows": 150, "weight": 2}
    assert c.post(f"/os/ai/{pid}/datasets/import", json=body, headers=H(VIEW)).status_code == 403
    job = c.post(f"/os/ai/{pid}/datasets/import", json=body, headers=H(OPER))
    assert job.status_code == 202 and job.json()["state"] == "na fila"
    jobs = imported(c, pid)
    assert jobs[0]["state"] == "pronto", jobs[0]["message"]
    v = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()
    d = v["datasets"][0]
    # 150 linhas sorteadas espalhadas pelo conjunto (começo e fim), Alpaca vira par pergunta → resposta
    assert d["pairs"] == 150 and d["source"] == "huggingface" and d["ref"] == "org/faq-pt" and d["commercial"] is True
    assert d["rows_total"] == 250 and d["rows_imported"] == 150 and d["part"] == "default/train" and d["weight"] == 2
    offsets = sorted(int(r.url.params["offset"]) for r in fontes.calls if r.url.path == "/rows")
    assert offsets == [0, 150]
    assert v["imports"][0]["dataset_id"] == d["id"]


def test_huggingface_without_viewer_falls_back_to_repo_file_and_retries_429(env):
    c, app, pid, fontes = env
    files = c.get("/os/market/files", params={"source": "huggingface", "ref": "org/antigo"}, headers=H(VIEW)).json()
    assert [f["name"] for f in files["files"]] == ["data/treino.csv"]  # README e pastas ficam de fora
    c.post(f"/os/ai/{pid}/datasets/import", json={"source": "huggingface", "ref": "org/antigo"}, headers=H(OPER))
    job = imported(c, pid)[0]
    assert job["state"] == "pronto", job["message"]
    assert fontes.limited == 2  # o 429 foi tentado de novo
    d = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["datasets"][0]
    assert d["pairs"] == 2 and d["part"] == "data/treino.csv" and d["license"] == "mit" and d["commercial"] is True


def test_kaggle_needs_connection_admin_only_and_secret_never_returns(env):
    c, app, pid, fontes = env
    r = c.get("/os/market/search", params={"source": "kaggle", "q": "vendas"}, headers=H(VIEW))
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_connected"
    assert c.post(f"/os/ai/{pid}/datasets/import", json={"source": "kaggle", "ref": "ana/vendas"},
                  headers=H(OPER)).status_code == 409
    cfg = {"config": {"username": KAGGLE_USER, "key": KAGGLE_KEY}}
    assert c.put("/os/market/connections/kaggle", json=cfg, headers=H(OPER)).status_code == 403  # só admin
    fontes.kaggle_ok = False
    bad = c.put("/os/market/connections/kaggle", json=cfg, headers=H(ADMIN))
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "bad_credentials"
    fontes.kaggle_ok = True
    ok = c.put("/os/market/connections/kaggle", json=cfg, headers=H(ADMIN)).json()
    assert ok["connected"] and ok["username"] == KAGGLE_USER
    listing = json.dumps(c.get("/os/market/sources", headers=H(VIEW)).json())
    assert KAGGLE_KEY not in listing  # a chave nunca volta
    f = app.state.market.file
    assert stat.S_IMODE(f.stat().st_mode) == 0o600 and KAGGLE_KEY in f.read_text()

    res = c.get("/os/market/search", params={"source": "kaggle", "q": "vendas"}, headers=H(VIEW)).json()["results"]
    assert res[0]["ref"] == "ana/vendas" and res[0]["commercial"] is False and res[0]["url"].startswith("https://www.kaggle.com/")
    files = c.get("/os/market/files", params={"source": "kaggle", "ref": "ana/vendas"}, headers=H(VIEW)).json()["files"]
    assert [x["supported"] for x in files] == [True, False]
    c.post(f"/os/ai/{pid}/datasets/import", json={"source": "kaggle", "ref": "ana/vendas", "max_rows": 40}, headers=H(OPER))
    job = imported(c, pid)[0]
    assert job["state"] == "pronto", job["message"]
    d = c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["datasets"][0]
    # tabela de vendas (sem pergunta e resposta) virou conhecimento; zip aberto; 40 de 60 linhas sorteadas
    assert d["chunks"] >= 1 and d["pairs"] == 0 and d["rows_total"] == 60 and d["rows_imported"] == 40
    assert d["license"] == "CC BY-NC-SA 4.0" and d["commercial"] is False and d["part"] == "vendas.csv"
    # o manifesto que vai com o modelo para o Abliterated carrega a licença
    man = Datasets(app.state.ai_hub).manifest(pid)
    assert man[0]["source"] == "kaggle" and man[0]["commercial"] is False
    # arquivo em formato não aceito é recusado
    c.post(f"/os/ai/{pid}/datasets/import", json={"source": "kaggle", "ref": "ana/vendas", "file": "logo.png"},
           headers=H(OPER))
    assert "formato não aceito" in imported(c, pid)[0]["message"]
    assert c.delete("/os/market/connections/kaggle", headers=H(ADMIN)).json()["connected"] is False


def test_gcs_public_bucket_and_service_account(env):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    c, app, pid, fontes = env
    res = c.get("/os/market/search", params={"source": "gcs", "q": "gs://meu-bucket/faq"}, headers=H(VIEW)).json()["results"]
    assert [x["ref"] for x in res] == ["gs://meu-bucket/faq/perguntas.jsonl"] and res[0]["commercial"] is None
    assert c.get("/os/market/search", params={"source": "gcs", "q": "não é bucket"}, headers=H(VIEW)).status_code == 422
    c.post(f"/os/ai/{pid}/datasets/import", json={"source": "gcs", "ref": "gs://meu-bucket/faq/perguntas.jsonl"},
           headers=H(OPER))
    assert imported(c, pid)[0]["state"] == "pronto"
    assert c.get(f"/os/ai/{pid}", headers=H(VIEW)).json()["datasets"][0]["pairs"] == 5
    assert not any("authorization" in r.headers for r in fontes.calls if r.url.host == "storage.googleapis.com")

    # bucket privado: conta de serviço → token do Google → chamadas autenticadas
    pem = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    sa = {"type": "service_account", "client_email": "leitor@proj.iam.gserviceaccount.com", "private_key": pem,
          "project_id": "proj", "token_uri": "https://evil.example/token"}
    assert c.put("/os/market/connections/gcs", json={"config": {"service_account": "{}"}}, headers=H(ADMIN)).status_code == 422
    out = c.put("/os/market/connections/gcs", json={"config": {"service_account": json.dumps(sa)}}, headers=H(ADMIN)).json()
    assert out["connected"] and out["client_email"] == sa["client_email"]
    assert "BEGIN" not in json.dumps(c.get("/os/market/sources", headers=H(VIEW)).json())
    res = c.get("/os/market/search", params={"source": "gcs", "q": "gs://meu-bucket/faq"}, headers=H(VIEW)).json()["results"]
    assert res[0]["commercial"] is True  # dados do bucket do dono
    last = [r for r in fontes.calls if r.url.host == "storage.googleapis.com"][-1]
    assert last.headers["authorization"] == "Bearer ya29.teste" and fontes.token_requests == 1
    # o token_uri da conta de serviço é ignorado: só o endereço oficial do Google recebe a assinatura
    assert not any(r.url.host == "evil.example" for r in fontes.calls)


def test_refs_are_validated(env):
    c, _, pid, _ = env
    for body in ({"source": "huggingface", "ref": "../../etc/passwd"}, {"source": "kaggle", "ref": "sem-barra"},
                 {"source": "gcs", "ref": "gs://Bucket Inválido/x.csv"}):
        r = c.post(f"/os/ai/{pid}/datasets/import", json=body, headers=H(OPER))
        assert r.status_code == 422, body
    assert c.post(f"/os/ai/{pid}/datasets/import", json={"source": "ftp", "ref": "a/b"}, headers=H(OPER)).status_code == 422
