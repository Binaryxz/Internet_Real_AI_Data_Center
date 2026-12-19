"""Agente contínuo: roda um modelo obliterado em laço até concluir a tarefa.

Núcleo puro e testável: recebe um callable `chat(messages) -> (texto, custo_usd)` e itera
até o modelo marcar CONCLUÍDO, acabar os passos, ou o `chat` levantar (ex.: saldo acabou).
Quem liga isso no run_chat/saldo é o endpoint /v1/agente (streaming SSE com keepalive).
"""
from __future__ import annotations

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


def run_agent(chat: Callable[[list[dict]], tuple[str, float]], objetivo: str, max_passos: int = 6) -> Iterator[dict]:
    """Itera o modelo até concluir. `chat(messages)` devolve (texto, custo_usd).

    Emite um dicionário por passo: {passo, texto, custo_usd, concluido, ultimo}.
    """
    passos = max(1, int(max_passos))
    msgs: list[dict] = [{"role": "system", "content": AGENT_SYSTEM}, {"role": "user", "content": objetivo}]
    for passo in range(1, passos + 1):
        texto, custo = chat(msgs)
        texto = texto or ""
        concluido = _done(texto)
        ultimo = concluido or passo >= passos
        yield {"passo": passo, "texto": texto, "custo_usd": custo or 0.0, "concluido": concluido, "ultimo": ultimo}
        if concluido:
            return
        msgs.append({"role": "assistant", "content": texto})
        msgs.append({"role": "user", "content": CONTINUE})
