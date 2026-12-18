"""Servidor MCP da Binary Abliterated API.

Núcleo do protocolo (JSON-RPC 2.0) sem dependência de SDK: o pacote `mcp` muda de API
entre versões e isso tem que rodar igual no stdio (Claude Desktop/Code) e no HTTP
(conector remoto do Claude). Aqui fica só o dispatch e o catálogo de ferramentas; quem
executa de verdade é um `executor` injetado — em processo (reaproveitando run_chat) na
API, ou por HTTP (urllib) no conector stdio distribuído ao cliente.

Mesma política do produto: as ferramentas usam a chave `bx_` do cliente, descontam do
saldo como qualquer pedido da API e não guardam nada além do que a API já guarda (sem logs).
"""

from __future__ import annotations

# Versão do protocolo que anunciamos. O cliente manda a dele no initialize; devolvemos a nossa.
PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "binary-abliterated", "title": "Binary AI OS · Abliterated", "version": "1.0.0"}

TOOLS = [
    {
        "name": "conversar",
        "description": "Conversa com um modelo obliterado da Binary (sem recusas). Desconta do saldo da sua chave, como a API. Nada da conversa é guardado.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "modelo": {"type": "string", "description": "ID do modelo (use listar_modelos para ver os disponíveis). Ex.: qwen3.8-binary-27b"},
                "mensagem": {"type": "string", "description": "A mensagem do usuário."},
                "sistema": {"type": "string", "description": "Instrução de sistema opcional (persona/regras)."},
                "max_tokens": {"type": "integer", "description": "Máximo de tokens na resposta.", "minimum": 1, "maximum": 131072},
                "temperatura": {"type": "number", "description": "0 = determinístico, mais alto = mais criativo.", "minimum": 0, "maximum": 2},
            },
            "required": ["modelo", "mensagem"],
        },
    },
    {
        "name": "listar_modelos",
        "description": "Lista os modelos obliterados disponíveis agora (id, nome, tipo e preço por milhão de tokens).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "saldo",
        "description": "Mostra o saldo em dólar da conta ligada à sua chave.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class ToolError(Exception):
    """Erro de execução de uma ferramenta: vira um resultado isError para o cliente, não um erro de protocolo."""


def _err(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _ok(req_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _text(s: str) -> dict:
    return {"content": [{"type": "text", "text": s}]}


def _fmt_models(models: list[dict]) -> str:
    if not models:
        return "Nenhum modelo disponível agora."
    linhas = []
    for m in models:
        price = m.get("pricing_usd_per_mtok") or {}
        selo = f" [{m['kind']}]" if m.get("kind") else ""
        preco = ""
        if price.get("input") is not None:
            preco = f" — US$ {price['input']}/{price.get('output', price['input'])} por Mtok (entrada/saída)"
        linhas.append(f"• {m['id']}{selo} — {m.get('name', m['id'])}{preco}")
    return "Modelos disponíveis:\n" + "\n".join(linhas)


def _call_tool(name: str, args: dict, executor) -> dict:
    if name == "conversar":
        modelo = (args or {}).get("modelo")
        mensagem = (args or {}).get("mensagem")
        if not modelo or not mensagem:
            raise ToolError("Informe 'modelo' e 'mensagem'.")
        texto = executor.chat(
            modelo=modelo, mensagem=mensagem, sistema=(args or {}).get("sistema"),
            max_tokens=(args or {}).get("max_tokens"), temperatura=(args or {}).get("temperatura"),
        )
        return _text(texto or "")
    if name == "listar_modelos":
        return _text(_fmt_models(executor.models()))
    if name == "saldo":
        b = executor.balance()
        return _text(f"Saldo da conta: US$ {b.get('balance_usd', 0):.2f} (projeto {b.get('project', '—')}).")
    raise ToolError(f"Ferramenta desconhecida: {name}")


def handle(request: dict, executor) -> dict | None:
    """Processa uma mensagem JSON-RPC. Devolve a resposta, ou None para notificações (sem id)."""
    if not isinstance(request, dict):
        return _err(None, -32600, "Requisição inválida.")
    req_id = request.get("id")
    method = request.get("method")
    params = request.get("params") or {}
    is_notification = "id" not in request

    if method == "initialize":
        return _ok(req_id, {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO})
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return _ok(req_id, {})
    if method == "tools/list":
        return _ok(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            return _ok(req_id, _call_tool(name, args, executor))
        except ToolError as e:
            # erro "de ferramenta": o cliente mostra ao modelo, não derruba a sessão
            return _ok(req_id, {"content": [{"type": "text", "text": f"Erro: {e}"}], "isError": True})
    if is_notification:
        return None
    return _err(req_id, -32601, f"Método não suportado: {method}")
