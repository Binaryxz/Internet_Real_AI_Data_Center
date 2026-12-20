"""Navegador de leitura para o agente contínuo.

O dono pediu "integrar um bom sistema de navegador" no agente. Aqui está, de forma honesta e que
funciona em CPU: uma ferramenta embutida `navegador` que ABRE uma URL, lê a página e devolve o texto
legível (sem scripts, sem HTML cru) para o modelo raciocinar em cima. É um navegador de LEITURA
(busca e leitura de páginas), não um navegador gráfico — não executa JavaScript do site.

O que FAZ: GET numa URL http(s), segue redirecionamentos, corta o tamanho, extrai o texto. A mesma
guarda de SSRF dos conectores barra alvos internos (metadados de nuvem, loopback em produção).

O que NÃO faz: não salva nada da navegação (sem logs, como o resto da API), não preenche formulários,
não roda JS. A saída de rede depende da política da instância (Flux) — se a rede estiver fechada, a
ferramenta devolve o erro e o agente segue sem ela.
"""
from __future__ import annotations

import html as _html
import re
from collections.abc import Callable

import httpx

from .connectors import ConnectorError, check_url

FETCH_TIMEOUT = 20.0
MAX_BYTES = 800_000          # não baixa páginas gigantes
MAX_TEXT_CHARS = 8000        # corta o texto antes de voltar pro modelo
OK_TYPES = ("text/html", "text/plain", "application/json", "application/xhtml", "text/markdown")

Get = Callable[..., httpx.Response]

_SCRIPT_STYLE = re.compile(r"<(script|style|noscript|template|svg)\b[^>]*>.*?</\1>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\f\v]+")
_BLANK = re.compile(r"\n\s*\n\s*\n+")
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
# tags que valem uma quebra de linha (pra não grudar parágrafos)
_BREAKS = re.compile(r"</?(p|div|br|li|tr|h[1-6]|section|article|header|footer|ul|ol|table)\b[^>]*>", re.I)


def html_to_text(raw: str) -> str:
    """Tira script/style, troca tags por espaço/quebra, decodifica entidades e colapsa espaços."""
    no_cs = _SCRIPT_STYLE.sub(" ", raw)
    with_breaks = _BREAKS.sub("\n", no_cs)
    text = _TAG.sub(" ", with_breaks)
    text = _html.unescape(text)
    text = _WS.sub(" ", text)
    text = _BLANK.sub("\n\n", text)
    return "\n".join(line.strip() for line in text.splitlines()).strip()


def fetch_page(url: str, *, allow_local: bool = False, get: Get | None = None) -> dict:
    """Abre a URL e devolve {url, title, text, truncated}. Levanta ConnectorError em falha."""
    get = get or httpx.get
    safe = check_url(url, allow_local=allow_local)  # esquema http(s) + guarda de SSRF
    try:
        resp = get(safe, timeout=FETCH_TIMEOUT, follow_redirects=True,
                   headers={"user-agent": "BinaryAgent/1.0 (+leitura)", "accept": "text/html,text/plain,*/*"})
    except httpx.HTTPError as e:
        raise ConnectorError(f"não consegui abrir a página: {e}") from e
    if resp.status_code >= 400:
        raise ConnectorError(f"a página respondeu {resp.status_code}")
    ctype = (resp.headers.get("content-type") or "").lower()
    if ctype and not any(t in ctype for t in OK_TYPES):
        raise ConnectorError(f"conteúdo não legível ({ctype.split(';')[0] or 'desconhecido'})")
    raw = resp.text[:MAX_BYTES * 2]  # text já é str; corta por segurança
    title = ""
    m = _TITLE.search(raw)
    if m:
        title = _html.unescape(_TAG.sub(" ", m.group(1))).strip()[:200]
    if "html" in ctype or (not ctype and "<" in raw[:200]):
        text = html_to_text(raw)
    else:
        text = _BLANK.sub("\n\n", raw).strip()
    truncated = len(text) > MAX_TEXT_CHARS
    return {"url": str(resp.url), "title": title, "text": text[:MAX_TEXT_CHARS], "truncated": truncated}


def builtin_tools(*, allow_local: bool = False, get: Get | None = None):
    """Ferramenta embutida do agente: `navegador`. Devolve (tools, call_tool) no formato do toolset."""
    tools = [{
        "nome": "navegador",
        "descricao": "Abre uma página da web e devolve o texto legível dela. Use para pesquisar/ler "
                     "informação na internet. Passe a URL completa (http/https).",
        "schema": {"type": "object", "properties": {"url": {"type": "string", "description": "URL completa"}},
                   "required": ["url"]},
    }]

    def call_tool(nome: str, args: dict) -> str:
        if nome != "navegador":
            return f"Erro: ferramenta desconhecida '{nome}'."
        url = (args or {}).get("url") or (args or {}).get("endereco") or ""
        if not isinstance(url, str) or not url.strip():
            return "Erro: informe a url da página."
        try:
            page = fetch_page(url, allow_local=allow_local, get=get)
        except ConnectorError as e:
            return f"Erro ao abrir '{url}': {e}"
        head = f"# {page['title']}\n({page['url']})\n\n" if page["title"] else f"({page['url']})\n\n"
        tail = "\n\n[...texto cortado...]" if page["truncated"] else ""
        return head + page["text"] + tail

    return tools, call_tool
