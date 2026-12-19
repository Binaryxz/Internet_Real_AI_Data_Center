"""Agente contínuo do Polímata: roda o cérebro do OS em laço até concluir a tarefa.

Núcleo puro e testável: recebe um callable `complete(system, prompt, max_tokens) -> (texto, tokens)`
— a mesma assinatura do protocolo Brain (brain.py) — e itera até o modelo marcar CONCLUÍDO,
acabar os passos, ou o `complete` levantar. Quem liga isso no cérebro é a rota /os/agente.

Espelha o agente do Abliterated (services/abliterated_api/app/agent.py), mas aqui o cérebro
fala por (system, prompt) em vez de uma lista de mensagens, então realimentamos o transcrito
dentro do prompt.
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


def run_agent(complete: Callable[[str, str, int], tuple[str, int]], objetivo: str,
              max_passos: int = 6, max_tokens: int = 1024) -> Iterator[dict]:
    """Itera o cérebro até concluir. `complete(system, prompt, max_tokens)` devolve (texto, tokens).

    Emite um dicionário por passo: {passo, texto, tokens, concluido, ultimo}.
    """
    passos = max(1, int(max_passos))
    transcrito = f"Tarefa: {objetivo}"
    for passo in range(1, passos + 1):
        texto, tokens = complete(AGENT_SYSTEM, transcrito, max_tokens)
        texto = texto or ""
        concluido = _done(texto)
        ultimo = concluido or passo >= passos
        yield {"passo": passo, "texto": texto, "tokens": int(tokens or 0), "concluido": concluido, "ultimo": ultimo}
        if concluido:
            return
        transcrito += f"\n\n[passo {passo}]\n{texto}\n\n{CONTINUE}"
