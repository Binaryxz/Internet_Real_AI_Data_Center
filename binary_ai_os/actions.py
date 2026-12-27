"""Ações no mundo real: o agente PROPÕE, o dono APROVA.

Fecha as promessas do produto que mexem com o mundo fora do servidor —
contratar humanos / delegar tarefas reais, enviar pagamentos em cripto,
gastar no cartão e escalar instâncias — sem nunca ferir a regra do dono:
**gasto de dinheiro e ação externa são decisão humana**.

O agente (pela API/MCP) só cria uma proposta, que entra numa fila pendente.
Nada sai daqui para o mundo até o dono aprovar; cada passo é auditado por
quem chamou. A execução de verdade (assinar a transação, cobrar o cartão,
fechar o pedido no marketplace, provisionar a instância) acontece pela conta/
conector que o dono ligou — este módulo guarda a decisão, não as chaves.
"""
from __future__ import annotations

import json
import secrets
import time
from pathlib import Path
from urllib.parse import quote

# tipo de ação -> rótulo em PT-BR (também é a lista do que é aceito)
KINDS = {
    "contratar_humano": "Contratar humano / delegar tarefa no mundo real",
    "enviar_cripto": "Enviar pagamento em cripto",
    "gastar_cartao": "Gasto no cartão",
    "escalar": "Escalar instâncias (hospedagem)",
}

STATUSES = ("pending", "approved", "rejected", "done")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class ActionError(Exception):
    """Entrada inválida (tipo desconhecido, ação não encontrada, estado errado)."""


class ActionStore:
    """Fila de ações no mundo real, persistida num sidecar JSON (sem banco novo)."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def _load(self) -> list[dict]:
        try:
            d = json.loads(self.path.read_text())
            return d.get("actions", []) if isinstance(d, dict) else []
        except (OSError, ValueError):
            return []

    def _save(self, actions: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"actions": actions}, ensure_ascii=False))

    def propose(self, kind: str, params: dict, by: str, pipeline_id: str | None = None) -> dict:
        if kind not in KINDS:
            raise ActionError(f"tipo de ação desconhecido: {kind}")
        params = dict(params or {})
        if kind == "contratar_humano" and params.get("tarefa") and not params.get("marketplace_url"):
            params["marketplace_url"] = "https://www.fiverr.com/search/gigs?query=" + quote(str(params["tarefa"]))
        a = {
            "id": "act_" + secrets.token_hex(6),
            "kind": kind,
            "rotulo": KINDS[kind],
            "params": params,
            "pipeline_id": pipeline_id,
            "token": secrets.token_urlsafe(24),
            "status": "pending",
            "proposta_por": by,
            "criada": _now(),
            "decidida_por": None,
            "decidida": None,
            "motivo": "",
            "nota": "",
        }
        actions = self._load()
        actions.append(a)
        self._save(actions)
        return a

    @staticmethod
    def public(a: dict) -> dict:
        """Sem o token do link (que é segredo de aprovação)."""
        return {k: v for k, v in a.items() if k != "token"}

    def list(self, status: str | None = None, *, public: bool = True) -> list[dict]:
        actions = self._load()
        if status:
            actions = [a for a in actions if a.get("status") == status]
        actions = sorted(actions, key=lambda a: a.get("criada", ""), reverse=True)
        return [self.public(a) for a in actions] if public else actions

    def get(self, aid: str) -> dict:
        for a in self._load():
            if a.get("id") == aid:
                return a
        raise ActionError("ação não encontrada")

    def decide(self, aid: str, approve: bool, by: str, motivo: str = "") -> dict:
        actions = self._load()
        for a in actions:
            if a.get("id") == aid:
                if a.get("status") != "pending":
                    raise ActionError(f"ação já {a.get('status')}")
                a["status"] = "approved" if approve else "rejected"
                a["decidida_por"] = by
                a["decidida"] = _now()
                a["motivo"] = motivo or ""
                self._save(actions)
                return a
        raise ActionError("ação não encontrada")

    def mark_done(self, aid: str, by: str, nota: str = "") -> dict:
        actions = self._load()
        for a in actions:
            if a.get("id") == aid:
                if a.get("status") != "approved":
                    raise ActionError("só ações aprovadas podem ser concluídas")
                a["status"] = "done"
                a["nota"] = nota or ""
                a["concluida_por"] = by
                a["concluida"] = _now()
                self._save(actions)
                return a
        raise ActionError("ação não encontrada")
