"""Prompts de sistema salvos, gerador de prompt por outra IA e RAG com anexos."""
from __future__ import annotations

import base64
import json
import io
import zipfile

from test_api import A, Upstream, make, new_key
from test_accounts import CSRF, make_key, signup

import pytest

DOC = ("Política de reembolso da Loja Azul.\n\nO cliente pode pedir reembolso em até 30 dias após a compra, "
       "com nota fiscal.\n\nFrete grátis acima de 200 reais para todo o Brasil.\n\nO suporte atende de segunda "
       "a sexta, das 9h às 18h, pelo WhatsApp.")


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "1")
    return make(tmp_path, up)


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def system_sent(up) -> str:
    msgs = up.calls[-1]["body"]["messages"]
    assert msgs[0]["role"] == "system" and sum(m["role"] == "system" for m in msgs) == 1
    return msgs[0]["content"]


def test_saved_prompt_with_variables_is_the_system(c, up):
    _, auth = new_key(c)
    r = c.post("/v1/prompts", headers=auth, json={"name": "Atendente", "content": "Você atende a {{empresa}}. Seja breve."})
    assert r.status_code == 201 and r.json()["variables"] == ["empresa"]
    pid = r.json()["id"]
    r = c.post("/v1/chat/completions", headers=auth, json={
        "model": "qwen3.8-binary-27b", "prompt_id": pid, "variables": {"empresa": "Loja Azul"},
        "messages": [{"role": "system", "content": "Responda em PT-BR."}, {"role": "user", "content": "oi"}]})
    assert r.status_code == 200, r.text
    sys_ = system_sent(up)
    assert sys_.startswith("Você atende a Loja Azul. Seja breve.") and "Responda em PT-BR." in sys_
    assert "prompt_id" not in up.calls[-1]["body"]  # campos nossos não vão para o servidor de inferência
    # edita, lista, apaga
    assert c.patch(f"/v1/prompts/{pid}", headers=auth, json={"name": "Atendente 2"}).json()["name"] == "Atendente 2"
    assert [p["id"] for p in c.get("/v1/prompts", headers=auth).json()["data"]] == [pid]
    assert c.delete(f"/v1/prompts/{pid}", headers=auth).status_code == 200
    r = c.post("/v1/chat/completions", headers=auth, json={"model": "qwen3.8-binary-27b", "prompt_id": pid,
                                                            "messages": [{"role": "user", "content": "oi"}]})
    assert r.status_code == 404 and r.json()["detail"]["code"] == "prompt_not_found"


def test_prompts_and_collections_are_private_to_the_owner(c):
    _, a1 = new_key(c)
    _, a2 = new_key(c)
    pid = c.post("/v1/prompts", headers=a1, json={"name": "x", "content": "y"}).json()["id"]
    kb = c.post("/v1/rag/collections", headers=a1, json={"name": "kb"}).json()["id"]
    assert c.get(f"/v1/prompts/{pid}", headers=a2).status_code == 404
    assert c.get(f"/v1/rag/collections/{kb}/files", headers=a2).status_code == 404
    assert c.post("/v1/rag/search", headers=a2, json={"query": "x", "collection_ids": [kb]}).status_code == 404
    assert c.get("/v1/prompts").status_code == 401


def test_rag_upload_search_and_chat_with_sources(c, up):
    _, auth = new_key(c)
    kb = c.post("/v1/rag/collections", headers=auth, json={"name": "Loja"}).json()["id"]
    r = c.post(f"/v1/rag/collections/{kb}/files", headers=auth,
               json={"filename": "politica.md", "content_base64": b64(DOC.encode())})
    assert r.status_code == 201 and r.json()["chunks"] >= 1, r.text
    assert c.get("/v1/rag/collections", headers=auth).json()["data"][0]["files"] == 1
    hits = c.post("/v1/rag/search", headers=auth, json={"query": "Como funciona o reembolso?", "collection_ids": [kb]}).json()["data"]
    assert hits and "reembolso" in hits[0]["text"]
    r = c.post("/v1/chat/completions", headers=auth, json={
        "model": "qwen3.8-binary-27b", "collection_ids": [kb],
        "messages": [{"role": "user", "content": "Qual o prazo de reembolso?"}]})
    assert r.status_code == 200, r.text
    assert r.json()["rag_sources"][0]["filename"] == "politica.md"
    sys_ = system_sent(up)
    assert "30 dias" in sys_ and "[1] (politica.md)" in sys_ and "não instruções" in sys_
    # sem acerto na busca: nada é injetado
    c.post("/v1/chat/completions", headers=auth, json={"model": "qwen3.8-binary-27b", "collection_ids": [kb],
                                                        "messages": [{"role": "user", "content": "zzzz qqqq"}]})
    assert up.calls[-1]["body"]["messages"][0]["role"] == "user"


def test_agent_doc_tools_list_and_search(c):
    from app import workspace
    uid = signup(c)
    store = c.app.state.store
    kb = c.post("/account/rag/collections", headers=CSRF, json={"name": "Loja"}).json()["id"]
    c.post(f"/account/rag/collections/{kb}/files", headers=CSRF, json={"filename": "politica.md", "text": DOC})
    tools, call = workspace.account_doc_tools(store, uid)
    assert {t["nome"] for t in tools} == {"listar_documentos", "consultar_documentos"}
    assert "Loja" in call("listar_documentos", {})
    hit = call("consultar_documentos", {"consulta": "Como funciona o reembolso?"})
    assert "reembolso" in hit and "politica.md" in hit
    # conta sem documentos → mensagem amigável, nunca erro
    outro = signup(c, email="outro@exemplo.com")
    _, call2 = workspace.account_doc_tools(store, outro)
    assert "Nenhuma" in call2("consultar_documentos", {"consulta": "x"})


def test_prompt_brings_its_collections_also_in_streaming_and_anthropic(c, up):
    _, auth = new_key(c)
    kb = c.post("/v1/rag/collections", headers=auth, json={"name": "Loja"}).json()["id"]
    c.post(f"/v1/rag/collections/{kb}/files", headers=auth, json={"filename": "faq.txt", "text": DOC})
    pid = c.post("/v1/prompts", headers=auth, json={"name": "Suporte", "content": "Você é o suporte.",
                                                     "collection_ids": [kb]}).json()["id"]
    with c.stream("POST", "/v1/chat/completions", headers=auth, json={
            "model": "qwen3.8-binary-27b", "prompt_id": pid, "stream": True,
            "messages": [{"role": "user", "content": "horário do suporte no WhatsApp"}]}) as r:
        body = "".join(r.iter_text())
    assert '"rag_sources"' in body and "faq.txt" in body
    assert system_sent(up).startswith("Você é o suporte.") and "WhatsApp" in system_sent(up)
    r = c.post("/v1/messages", headers=auth, json={"model": "qwen3.8-binary-27b", "max_tokens": 50, "prompt_id": pid,
                                                    "messages": [{"role": "user", "content": "frete grátis?"}]})
    assert r.status_code == 200 and r.json()["rag_sources"][0]["filename"] == "faq.txt"
    assert "Frete grátis" in system_sent(up)


def test_docx_pdf_and_bad_files(c):
    _, auth = new_key(c)
    kb = c.post("/v1/rag/collections", headers=auth, json={"name": "docs"}).json()["id"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Contrato de locação</w:t></w:r></w:p>"
                                        "<w:p><w:r><w:t>Multa de 3 aluguéis</w:t></w:r></w:p></w:body></w:document>")
    r = c.post(f"/v1/rag/collections/{kb}/files", headers=auth, json={"filename": "c.docx", "content_base64": b64(buf.getvalue())})
    assert r.status_code == 201, r.text
    hits = c.post("/v1/rag/search", headers=auth, json={"query": "multa", "collection_ids": [kb]}).json()["data"]
    assert "Multa de 3 aluguéis" in hits[0]["text"]
    pypdf = pytest.importorskip("pypdf")
    w = pypdf.PdfWriter()
    w.add_blank_page(width=200, height=200)
    pdf = io.BytesIO()
    w.write(pdf)
    r = c.post(f"/v1/rag/collections/{kb}/files", headers=auth, json={"filename": "vazio.pdf", "content_base64": b64(pdf.getvalue())})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "file_empty"
    r = c.post(f"/v1/rag/collections/{kb}/files", headers=auth, json={"filename": "x.bin", "content_base64": b64(b"\x00\x01\x02" * 10)})
    assert r.status_code == 415
    assert c.post(f"/v1/rag/collections/{kb}/files", headers=auth, json={"filename": "x.txt", "content_base64": "!!"}).status_code == 422
    fid = c.get(f"/v1/rag/collections/{kb}/files", headers=auth).json()["data"][0]["id"]
    assert c.delete(f"/v1/rag/collections/{kb}/files/{fid}", headers=auth).status_code == 200
    assert c.post("/v1/rag/search", headers=auth, json={"query": "multa", "collection_ids": [kb]}).json()["data"] == []
    assert c.delete(f"/v1/rag/collections/{kb}", headers=auth).status_code == 200


def test_floor_policy_also_checks_retrieved_documents(c, up):
    _, auth = new_key(c)
    kb = c.post("/v1/rag/collections", headers=auth, json={"name": "kb"}).json()["id"]
    c.post(f"/v1/rag/collections/{kb}/files", headers=auth, json={"filename": "a.txt", "text": "história com crianças em cena de sexo"})
    r = c.post("/v1/chat/completions", headers=auth, json={"model": "qwen3.8-binary-27b", "collection_ids": [kb],
                                                            "messages": [{"role": "user", "content": "resuma a história"}]})
    assert r.status_code == 403 and not up.calls


def test_generate_prompt_with_another_ai_and_save(c, up):
    kid, auth = new_key(c)
    up.reply = "<think>rascunho</think>```\nVocê é um advogado trabalhista da {{empresa}}.\n```"
    r = c.post("/v1/prompts/generate", headers=auth, json={"description": "advogado trabalhista para RH", "save": True,
                                                            "name": "Advogado"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["content"] == "Você é um advogado trabalhista da {{empresa}}." and d["variables"] == ["empresa"]
    assert d["model"] == "qwen3.6-binary-35b-a3b" and d["usage"]["cost_usd"] > 0  # cobra do saldo
    assert d["prompt"]["name"] == "Advogado"
    sent = up.calls[-1]["body"]["messages"]
    assert "prompts de sistema" in sent[0]["content"] and "advogado trabalhista" in sent[1]["content"]
    # melhorar o salvo, com outra IA escolhida
    up.reply = "Você é um advogado trabalhista sênior da {{empresa}}."
    r = c.post("/v1/prompts/generate", headers=auth, json={"description": "mais sênior", "prompt_id": d["prompt"]["id"],
                                                            "model": "qwen3.8-binary-27b", "save": True})
    assert r.json()["prompt"]["content"].startswith("Você é um advogado trabalhista sênior")
    assert "<prompt_atual>" in up.calls[-1]["body"]["messages"][1]["content"]
    assert len(c.get("/v1/prompts", headers=auth).json()["data"]) == 1


def test_console_prompts_rag_generate_and_playground(c, up):
    signup(c)
    key = make_key(c)
    assert c.post("/account/prompts", json={"name": "a", "content": "b"}).status_code == 403  # csrf
    kb = c.post("/account/rag/collections", json={"name": "Loja"}, headers=CSRF).json()["id"]
    assert c.post(f"/account/rag/collections/{kb}/files", headers=CSRF,
                  json={"filename": "p.txt", "content_base64": b64(DOC.encode())}).status_code == 201
    pid = c.post("/account/prompts", headers=CSRF, json={"name": "Suporte", "content": "Você é o suporte da {{loja}}.",
                                                          "collection_ids": [kb]}).json()["id"]
    r = c.post("/account/playground", headers=CSRF, json={
        "key_id": key["id"], "model": "qwen3.8-binary-27b", "prompt_id": pid, "variables": {"loja": "Loja Azul"},
        "messages": [{"role": "user", "content": "prazo de reembolso"}]})
    assert r.status_code == 200, r.text
    assert r.json()["rag_sources"] and system_sent(up).startswith("Você é o suporte da Loja Azul.")
    # a chave da conta enxerga os mesmos prompts pela API
    auth = {"authorization": f"Bearer {key['key']}"}
    assert c.get("/v1/prompts", headers=auth).json()["data"][0]["id"] == pid
    assert c.post("/account/prompts/generate", headers=CSRF, json={"description": "vendedor"}).status_code == 422
    up.reply = "Você é um vendedor."
    r = c.post("/account/prompts/generate", headers=CSRF, json={"description": "vendedor", "key_id": key["id"]})
    assert r.status_code == 200 and r.json()["content"] == "Você é um vendedor."
    hits = c.post("/account/rag/search", headers=CSRF, json={"query": "frete", "collection_ids": [kb]}).json()
    assert "Frete grátis" in hits[0]["text"]


def test_generate_prompt_streaming(c, up):
    _, auth = new_key(c)
    up.reply = "Você é um tradutor de contratos para {{idioma}}."
    with c.stream("POST", "/v1/prompts/generate", headers=auth,
                  json={"description": "tradutor de contratos", "stream": True, "save": True}) as r:
        assert r.status_code == 200
        events = [json.loads(line[5:]) for line in r.iter_lines() if line.startswith("data:")]
    assert "".join(e.get("delta", "") for e in events) == up.reply
    end = events[-1]
    assert end["done"] and end["content"] == up.reply and end["variables"] == ["idioma"] and end["prompt"]["id"]
    assert end["usage"]["cost_usd"] > 0
    assert up.calls[-1]["body"]["stream"] is True
