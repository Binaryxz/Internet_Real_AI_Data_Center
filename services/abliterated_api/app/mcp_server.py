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

MCP_WAIT = 45.0  # os clientes MCP costumam desistir em 60 s; antes disso a conversa vira tarefa

TOOLS = [
    {
        "name": "conversar",
        "description": "Conversa com um modelo obliterado da Binary (sem recusas). Desconta do saldo da sua chave, como a API. Se a resposta passar de 45 s, devolve o id de uma tarefa que continua no servidor: pegue o resultado com ver_tarefa. Só nesse caso o texto fica guardado, por até 24 h.",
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
        "name": "criar_tarefa",
        "description": "Cria uma tarefa longa (até 72 h) que roda no servidor mesmo com a conversa fechada: resposta muito longa, documento grande ou agente com ferramentas. Devolve o id; acompanhe com ver_tarefa. O texto fica no servidor até expirar (24 h depois de terminar).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mensagem": {"type": "string", "description": "O pedido completo (pode incluir documentos longos) ou o objetivo do agente."},
                "tipo": {"type": "string", "enum": ["resposta", "agente"], "description": "resposta = texto; agente = trabalha em passos usando ferramentas."},
                "modelo": {"type": "string", "description": "ID do modelo. Sem isto, usa o primeiro disponível."},
                "sistema": {"type": "string", "description": "Instrução de sistema opcional."},
                "max_tokens": {"type": "integer", "description": "Tamanho máximo da resposta inteira (padrão 32000).", "minimum": 1, "maximum": 1000000},
                "max_horas": {"type": "number", "description": "Prazo em horas (padrão 24, máximo 72).", "maximum": 72},
                "max_usd": {"type": "number", "description": "Limite de gasto em dólar (padrão 5)."},
            },
            "required": ["mensagem"],
        },
    },
    {
        "name": "ver_tarefa",
        "description": "Mostra o andamento e o texto já pronto de uma tarefa. Espera até 40 s se ela ainda estiver rodando.",
        "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "O id tar_…"}}, "required": ["id"]},
    },
    {
        "name": "cancelar_tarefa",
        "description": "Cancela uma tarefa. O que já foi escrito continua disponível até expirar.",
        "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "O id tar_…"}}, "required": ["id"]},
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


def ainda_rodando(tid: str) -> str:
    return (f"A resposta ainda está sendo gerada e continua no servidor como tarefa {tid}. "
            f"Chame ver_tarefa com esse id para acompanhar e pegar o texto.")


def _fmt_tarefa(t: dict) -> str:
    p = t.get("progresso") or {}
    linhas = [f"Tarefa {t['id']}: {t['status']} · US$ {t['custo_usd']:.4f}"]
    if p.get("partes"):
        linhas.append(f"Lendo: parte {p['partes_lidas']} de {p['partes']}.")
    if p.get("passos"):
        linhas.append(f"Passos do agente: {p['passos']}.")
    if t.get("mensagem"):
        linhas.append(t["mensagem"])
    if t["status"] in ("fila", "rodando"):
        linhas.append("Ainda rodando: chame ver_tarefa de novo mais tarde.")
    if t.get("resultado"):
        linhas.append("\n" + t["resultado"])
    return "\n".join(linhas)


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
    args = args or {}
    if name == "criar_tarefa":
        if not args.get("mensagem"):
            raise ToolError("Informe 'mensagem'.")
        campos = {k: args.get(k) for k in ("mensagem", "tipo", "sistema", "max_tokens", "max_horas", "max_usd")}
        return _text(_fmt_tarefa(executor.criar_tarefa(model=args.get("modelo"), **campos)))
    if name in ("ver_tarefa", "cancelar_tarefa"):
        if not args.get("id"):
            raise ToolError("Informe 'id'.")
        return _text(_fmt_tarefa(executor.ver_tarefa(args["id"], 40) if name == "ver_tarefa" else executor.cancelar_tarefa(args["id"])))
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
