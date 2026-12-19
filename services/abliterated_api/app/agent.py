"""Agente contínuo: roda um modelo obliterado em laço até concluir a tarefa.

Núcleo puro e testável: recebe um callable `chat(messages) -> (texto, custo_usd)` e itera
até o modelo marcar CONCLUÍDO, acabar os passos, ou o `chat` levantar (ex.: saldo acabou).
Quem liga isso no run_chat/saldo é o endpoint /v1/agente (streaming SSE com keepalive).
"""
from __future__ import annotations

import json
from collections.abc import Callable, Iterator

AGENT_SYSTEM = (
    "Você é um agente que trabalha de forma contínua e autônoma até concluir a tarefa pedida. "
    "A cada passo, faça o próximo avanço concreto e mostre o resultado parcial do passo. "
    "Não peça confirmação nem faça perguntas ao usuário: decida e siga em frente. "
    "Quando — e só quando — a tarefa estiver de fato concluída, comece a resposta com "
    "'CONCLUÍDO:' seguido do resultado final completo. Enquanto não estiver pronta, continue trabalhando."
)
CONTINUE = "Continue de onde parou até concluir. Se já concluiu, comece a resposta com 'CONCLUÍDO:'."


def _done(text: str) -> bool:
    u = (text or "").strip().upper()
    return u.startswith("CONCLU") or "CONCLUÍDO:" in u or "CONCLUIDO:" in u


def tools_prompt(tools: list[dict]) -> str:
    """Instrução de ReAct em texto: lista as ferramentas e ensina o formato da chamada.

    Funciona com qualquer modelo (inclusive em CPU) porque a chamada vai no próprio texto, não
    depende de tool-calling nativo nem de reempacotar o histórico no formato OpenAI."""
    linhas = []
    for t in tools:
        schema = t.get("schema") or {}
        props = ", ".join((schema.get("properties") or {}).keys())
        arg = f" (args: {props})" if props else ""
        linhas.append(f"• {t['nome']}{arg} — {t.get('descricao') or ''}".strip())
    return (
        "Você tem ferramentas externas. Para chamar uma, escreva em uma linha, sozinha:\n"
        'CHAMAR: {"ferramenta": "<nome>", "args": {...}}\n'
        "Escreva só UMA chamada por passo e nada depois dela; eu executo e te devolvo o resultado no "
        "próximo passo (marcado como RESULTADO). Use ferramenta só quando ajudar; senão, siga trabalhando. "
        "Não invente resultado de ferramenta. Ferramentas disponíveis:\n" + "\n".join(linhas)
    )


def parse_tool_call(text: str) -> dict | None:
    """Acha a última chamada `CHAMAR: {json}` no texto do modelo. Devolve {ferramenta, args} ou None."""
    marca = "CHAMAR:"
    i = (text or "").rfind(marca)
    if i < 0:
        return None
    j = text.find("{", i)
    if j < 0:
        return None
    depth = 0
    for k in range(j, len(text)):
        if text[k] == "{":
            depth += 1
        elif text[k] == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[j:k + 1])
                except json.JSONDecodeError:
                    return None
                nome = obj.get("ferramenta") or obj.get("tool") or obj.get("name")
                if not nome:
                    return None
                args = obj.get("args") or obj.get("arguments") or {}
                return {"ferramenta": str(nome), "args": args if isinstance(args, dict) else {}}
    return None


def run_agent(chat: Callable[[list[dict]], tuple[str, float]], objetivo: str, max_passos: int = 6,
              tools: list[dict] | None = None,
              call_tool: Callable[[str, dict], str] | None = None) -> Iterator[dict]:
    """Itera o modelo até concluir. `chat(messages)` devolve (texto, custo_usd).

    Emite um dicionário por passo: {passo, texto, custo_usd, concluido, ultimo}. Quando o passo pede
    uma ferramenta (`tools`/`call_tool` dados), emite também {passo, ferramenta, args, resultado} logo
    depois e realimenta o resultado para o próximo passo.
    """
    passos = max(1, int(max_passos))
    sistema = AGENT_SYSTEM + ("\n\n" + tools_prompt(tools) if tools and call_tool else "")
    msgs: list[dict] = [{"role": "system", "content": sistema}, {"role": "user", "content": objetivo}]
    for passo in range(1, passos + 1):
        texto, custo = chat(msgs)
        texto = texto or ""
        concluido = _done(texto)
        chamada = parse_tool_call(texto) if (tools and call_tool and not concluido) else None
        ultimo = concluido or passo >= passos
        ev = {"passo": passo, "texto": texto, "custo_usd": custo or 0.0, "concluido": concluido, "ultimo": ultimo}
        if chamada:
            ev["chamada"] = chamada
        yield ev
        if concluido or ultimo:
            return
        msgs.append({"role": "assistant", "content": texto})
        if chamada:
            resultado = call_tool(chamada["ferramenta"], chamada["args"])
            yield {"passo": passo, "ferramenta": chamada["ferramenta"], "args": chamada["args"],
                   "resultado": resultado, "custo_usd": 0.0, "concluido": False, "ultimo": False}
            msgs.append({"role": "user", "content": f"RESULTADO de {chamada['ferramenta']}:\n{resultado}\n\n{CONTINUE}"})
        else:
            msgs.append({"role": "user", "content": CONTINUE})
