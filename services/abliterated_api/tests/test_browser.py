"""Navegador de leitura do agente: HTML→texto, fetch com guarda de SSRF, ferramenta embutida."""
from __future__ import annotations

import httpx
import pytest

from app import browser
from app.connectors import ConnectorError


def fake_get(html, *, ctype="text/html; charset=utf-8", status=200):
    def get(url, timeout=None, follow_redirects=None, headers=None):
        return httpx.Response(status, text=html, headers={"content-type": ctype},
                              request=httpx.Request("GET", url))
    return get


def test_html_to_text_strips_scripts_and_tags():
    html = "<html><head><title>Oi</title><style>b{}</style></head><body><h1>Título</h1>" \
           "<script>alert(1)</script><p>Olá&nbsp;mundo</p></body></html>"
    txt = browser.html_to_text(html)
    assert "alert(1)" not in txt and "b{}" not in txt
    assert "Título" in txt and "Olá" in txt and "mundo" in txt


def test_fetch_page_reads_title_and_text():
    page = browser.fetch_page("http://exemplo.test/p", allow_local=True,
                              get=fake_get("<title>Página</title><body><p>conteúdo aqui</p></body>"))
    assert page["title"] == "Página"
    assert "conteúdo aqui" in page["text"]
    assert page["truncated"] is False


def test_fetch_page_blocks_internal_hosts():
    with pytest.raises(ConnectorError):
        browser.fetch_page("http://169.254.169.254/latest/meta-data/", allow_local=False, get=fake_get("x"))


def test_fetch_page_rejects_bad_scheme():
    with pytest.raises(ConnectorError):
        browser.fetch_page("ftp://exemplo.test/x", allow_local=True, get=fake_get("x"))


def test_fetch_page_rejects_non_text():
    with pytest.raises(ConnectorError):
        browser.fetch_page("http://exemplo.test/img", allow_local=True,
                           get=fake_get("...", ctype="image/png"))


def test_builtin_tool_navegador():
    tools, call = browser.builtin_tools(allow_local=True,
                                        get=fake_get("<title>T</title><body>texto lido</body>"))
    assert tools[0]["nome"] == "navegador"
    out = call("navegador", {"url": "http://exemplo.test/x"})
    assert "texto lido" in out
    assert "Erro" in call("navegador", {})           # sem url
    assert "desconhecida" in call("outra", {})         # ferramenta errada


# ------------------------------------------------------------------ agente usando o navegador (app)
def test_agente_console_uses_browser(tmp_path, monkeypatch):
    import json as pyjson

    import httpx as _httpx

    from test_accounts import CSRF, make_key, signup
    from test_api import Upstream, make

    up = Upstream()
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "5")
    monkeypatch.setenv("ABLIT_CONNECTORS_ALLOW_LOCAL", "1")
    c = make(tmp_path, up)

    def fake(url, timeout=None, follow_redirects=None, headers=None):
        return _httpx.Response(200, text="<title>Notícia</title><body>preço do bitcoin hoje</body>",
                               headers={"content-type": "text/html"}, request=_httpx.Request("GET", url))
    monkeypatch.setattr(browser.httpx, "get", fake)

    signup(c)
    k = make_key(c, credits_usd=5)
    up.reply = 'vou abrir a página\nCHAMAR: {"ferramenta": "navegador", "args": {"url": "http://exemplo.test/p"}}'
    r = c.post("/account/agente", headers=CSRF,
               json={"objetivo": "leia a página", "key_id": k["id"], "model": "qwen3.6-binary-35b-a3b",
                     "max_passos": 2, "usar_conectores": False})
    assert r.status_code == 200, r.text
    evs = [pyjson.loads(d) for line in r.text.splitlines()
           if (d := line.strip()[5:].strip()) and line.strip().startswith("data:") and d != "[DONE]"]
    tool_evs = [e for e in evs if e.get("ferramenta") == "navegador"]
    assert tool_evs and "preço do bitcoin hoje" in tool_evs[0]["resultado"]
