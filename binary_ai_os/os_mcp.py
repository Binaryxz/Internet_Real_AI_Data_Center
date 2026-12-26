"""Servidor MCP remoto do Binary AI OS (Polímata + Forja) para o Claude.

"Um que faz tudo": comanda a fábrica inteira de dentro do Claude — criar IA, rodar o Polímata,
aprovar/rejeitar as etapas, conversar/ajustar, treinar na Forja e ver status.

Só o protocolo (JSON-RPC 2.0), sem SDK — igual ao MCP do Abliterated (app/mcp_server.py), pra rodar
igual no HTTP (conector remoto do Claude). Quem executa de verdade é um `executor` injetado, que
reaproveita a orquestração, a fábrica e a Forja já existentes (mesma auditoria, mesmo portão de papel).
Autentica com a chave de operador do OS (bxo_/bxos_) como Bearer.
"""
from __future__ import annotations

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "binary-polimata", "title": "Binary AI OS · Polímata", "version": "1.0.3"}

TOOLS = [
    {"name": "status", "description": "Visão geral da fábrica: pipelines por estágio, aprovações pendentes, "
     "jobs da Forja e o kill switch.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "listar_ias", "description": "Lista as IAs/pipelines do Polímata (id, título, estágio, se está rodando).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "ver_pipeline", "description": "Detalhe de uma IA/pipeline: estágio, aprovações, deploy e as últimas "
     "mensagens do time ao vivo.", "inputSchema": {"type": "object",
      "properties": {"pipeline_id": {"type": "string"}}, "required": ["pipeline_id"]}},
    {"name": "criar_ia", "description": "Cria uma IA nova a partir de uma ideia em texto. Devolve o id do pipeline. "
     "Depois use 'rodar' para o Polímata trabalhar.", "inputSchema": {"type": "object",
      "properties": {"ideia": {"type": "string", "description": "O que a IA deve fazer."},
                     "nome": {"type": "string", "description": "Nome opcional."}}, "required": ["ideia"]}},
    {"name": "rodar", "description": "Põe o Polímata para trabalhar no pipeline (em segundo plano). Acompanhe por "
     "'ver_pipeline'.", "inputSchema": {"type": "object", "properties": {"pipeline_id": {"type": "string"}},
      "required": ["pipeline_id"]}},
    {"name": "aprovar", "description": "Aprova a etapa pendente de um pipeline (libera uma ação que pede aprovação "
     "humana).", "inputSchema": {"type": "object", "properties": {"pipeline_id": {"type": "string"},
      "approval_id": {"type": "string"}, "motivo": {"type": "string"}}, "required": ["pipeline_id"]}},
    {"name": "rejeitar", "description": "Rejeita a etapa pendente de um pipeline.", "inputSchema": {"type": "object",
      "properties": {"pipeline_id": {"type": "string"}, "approval_id": {"type": "string"}, "motivo": {"type": "string"}},
      "required": ["pipeline_id"]}},
    {"name": "matar", "description": "Interrompe um pipeline (kill switch do pipeline).", "inputSchema": {"type": "object",
      "properties": {"pipeline_id": {"type": "string"}, "motivo": {"type": "string"}}, "required": ["pipeline_id"]}},
    {"name": "heartbeat", "description": "Batimento/autonomia do agente: vê e configura o heartbeat de um pipeline. "
     "Sem 'ligar'/'max_replicas' só mostra o estado; com eles liga/desliga a auto-replicação e ajusta o teto.",
     "inputSchema": {"type": "object", "properties": {"pipeline_id": {"type": "string"},
      "ligar": {"type": "boolean", "description": "Liga (true) ou desliga (false) a auto-replicação deste agente."},
      "max_replicas": {"type": "integer", "minimum": 0, "maximum": 10}}, "required": ["pipeline_id"]}},
    {"name": "replicar", "description": "O agente cria uma cópia de si mesmo (nova IA a partir da mesma ideia) para "
     "seguir o objetivo. Exige heartbeat com replicação ligada; respeita o teto por pipeline e o teto global.",
     "inputSchema": {"type": "object", "properties": {"pipeline_id": {"type": "string"},
      "rodar": {"type": "boolean", "description": "Se true, já põe a réplica para trabalhar."}}, "required": ["pipeline_id"]}},
    {"name": "encerrar_se", "description": "O agente encerra a própria execução (auto-terminar): interrompe o pipeline "
     "indicado pela ótica do próprio agente.", "inputSchema": {"type": "object",
      "properties": {"pipeline_id": {"type": "string"}, "motivo": {"type": "string"}}, "required": ["pipeline_id"]}},
    {"name": "conversar", "description": "Fala com o time do pipeline: uma pergunta é respondida sem interromper o "
     "trabalho; um ajuste vira a próxima iteração. A resposta aparece em 'ver_pipeline'.",
     "inputSchema": {"type": "object", "properties": {"pipeline_id": {"type": "string"}, "texto": {"type": "string"},
      "intencao": {"type": "string", "enum": ["auto", "question", "change"]}}, "required": ["pipeline_id", "texto"]}},
    {"name": "treinar_na_forja", "description": "Submete um job de treino/destilação na Forja (CPU). Dê um tema ou "
     "exemplos; se ligar a um pipeline, usa os dados dele. Devolve o id do job.", "inputSchema": {"type": "object",
      "properties": {"pipeline_id": {"type": "string"}, "tema": {"type": "string"}, "nome": {"type": "string"},
       "sistema": {"type": "string"}, "n": {"type": "integer", "minimum": 0, "maximum": 400}}}},
    {"name": "forja_status", "description": "Status dos jobs da Forja. Sem job_id lista todos; com job_id traz o "
     "detalhe e o fim do log.", "inputSchema": {"type": "object", "properties": {"job_id": {"type": "string"}}}},
    {"name": "listar_modelos", "description": "Catálogo de modelos do OS (base da Forja e roteador).",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "contratar_humano", "description": "PROPÕE contratar um humano / delegar uma tarefa no mundo real "
     "(ex.: marketplace tipo Fiverr). Só cria a proposta; o DONO aprova antes de qualquer gasto ou pedido.",
     "inputSchema": {"type": "object", "properties": {"tarefa": {"type": "string"},
      "orcamento": {"type": "string", "description": "Valor máximo, ex.: 'US$ 50'."},
      "prazo": {"type": "string"}, "marketplace": {"type": "string"}, "pipeline_id": {"type": "string"}},
      "required": ["tarefa"]}},
    {"name": "enviar_cripto", "description": "PROPÕE enviar pagamento em cripto (BTC/ETH/XMR). Só cria a proposta; "
     "o DONO aprova e assina — o agente nunca envia sozinho.", "inputSchema": {"type": "object",
      "properties": {"moeda": {"type": "string", "enum": ["BTC", "ETH", "XMR"]}, "endereco": {"type": "string"},
       "valor": {"type": "string"}, "pipeline_id": {"type": "string"}}, "required": ["moeda", "endereco", "valor"]}},
    {"name": "gastar_cartao", "description": "PROPÕE um gasto no cartão cripto do agente. Só cria a proposta; o DONO "
     "aprova antes do gasto.", "inputSchema": {"type": "object", "properties": {"valor": {"type": "string"},
      "descricao": {"type": "string"}, "pipeline_id": {"type": "string"}}, "required": ["valor", "descricao"]}},
    {"name": "escalar", "description": "PROPÕE escalar a hospedagem (rodar em N instâncias na Flux). Só cria a "
     "proposta; o DONO aprova (é gasto).", "inputSchema": {"type": "object",
      "properties": {"instancias": {"type": "integer", "minimum": 1, "maximum": 10}, "regiao": {"type": "string"},
       "pipeline_id": {"type": "string"}}, "required": ["instancias"]}},
    {"name": "acoes", "description": "Lista as ações no mundo real propostas (contratar humano, enviar cripto, "
     "gastar no cartão, escalar) e o estado de cada uma. Filtre por status.", "inputSchema": {"type": "object",
      "properties": {"status": {"type": "string", "enum": ["pending", "approved", "rejected", "done"]}}}},
]


class ToolError(Exception):
    """Erro de execução de ferramenta: vira resultado isError, não erro de protocolo."""


def _err(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _ok(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _text(s):
    return {"content": [{"type": "text", "text": s}]}


def _call_tool(name, args, ex):
    args = args or {}
    if name == "status":
        return _text(ex.status())
    if name == "listar_ias":
        return _text(ex.list_pipelines())
    if name == "ver_pipeline":
        return _text(ex.pipeline(_req(args, "pipeline_id")))
    if name == "criar_ia":
        return _text(ex.create_ia(_req(args, "ideia"), args.get("nome")))
    if name == "rodar":
        return _text(ex.run(_req(args, "pipeline_id")))
    if name == "aprovar":
        return _text(ex.decide(_req(args, "pipeline_id"), True, args.get("approval_id"), args.get("motivo")))
    if name == "rejeitar":
        return _text(ex.decide(_req(args, "pipeline_id"), False, args.get("approval_id"), args.get("motivo")))
    if name == "matar":
        return _text(ex.kill(_req(args, "pipeline_id"), args.get("motivo")))
    if name == "heartbeat":
        return _text(ex.heartbeat(_req(args, "pipeline_id"), args.get("ligar"), args.get("max_replicas")))
    if name == "replicar":
        return _text(ex.replicar(_req(args, "pipeline_id"), args.get("rodar")))
    if name == "encerrar_se":
        return _text(ex.encerrar_se(_req(args, "pipeline_id"), args.get("motivo")))
    if name == "conversar":
        return _text(ex.talk(_req(args, "pipeline_id"), _req(args, "texto"), args.get("intencao") or "auto"))
    if name == "treinar_na_forja":
        return _text(ex.train(args.get("pipeline_id"), args.get("tema"), args.get("nome"),
                              args.get("sistema"), args.get("n")))
    if name == "forja_status":
        return _text(ex.forja(args.get("job_id")))
    if name == "listar_modelos":
        return _text(ex.models())
    if name == "contratar_humano":
        return _text(ex.contratar_humano(_req(args, "tarefa"), args.get("orcamento"), args.get("prazo"),
                                         args.get("marketplace"), args.get("pipeline_id")))
    if name == "enviar_cripto":
        return _text(ex.enviar_cripto(_req(args, "moeda"), _req(args, "endereco"), _req(args, "valor"),
                                      args.get("pipeline_id")))
    if name == "gastar_cartao":
        return _text(ex.gastar_cartao(_req(args, "valor"), _req(args, "descricao"), args.get("pipeline_id")))
    if name == "escalar":
        return _text(ex.escalar(_req(args, "instancias"), args.get("regiao"), args.get("pipeline_id")))
    if name == "acoes":
        return _text(ex.acoes(args.get("status")))
    raise ToolError(f"Ferramenta desconhecida: {name}")


def _req(args, key):
    v = (args or {}).get(key)
    if v is None or (isinstance(v, str) and not v.strip()):
        raise ToolError(f"Informe '{key}'.")
    return v


def handle(request, ex):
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
        try:
            return _ok(req_id, _call_tool(params.get("name"), params.get("arguments") or {}, ex))
        except ToolError as e:
            return _ok(req_id, {"content": [{"type": "text", "text": f"Erro: {e}"}], "isError": True})
    if is_notification:
        return None
    return _err(req_id, -32601, f"Método não suportado: {method}")
