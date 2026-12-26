"""Heartbeat: autonomia controlada dos agentes do Binary AI OS.

Dá ao agente (pela API REST e pelo MCP do Claude) as duas capacidades que o
produto anuncia como "Heartbeat":

- **auto-encerrar** (self-terminate): o próprio agente pede o fim da sua execução;
- **auto-replicar** (self-replicate): o agente cria uma cópia de si mesmo — uma IA
  nova a partir da mesma ideia — para seguir o objetivo.

Regras de segurança (nada aqui gasta dinheiro sozinho nem contorna aprovação humana):
- a replicação nasce **desligada** por pipeline; o dono liga quando quiser;
- há **teto por pipeline** (`max_replicas`) e **teto global** (`GLOBAL_MAX`) para nunca
  haver replicação em cadeia fora de controle;
- o kill switch global do OS continua parando tudo;
- cada batimento, configuração, réplica e encerramento é auditado por quem chamou.

Estado fica num sidecar JSON (igual ao `queued_changes.json`): sem banco novo.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_MAX_REPLICAS = 2   # réplicas diretas por pipeline, quando a replicação é ligada
HARD_MAX_PER_PIPELINE = 10  # teto absoluto por pipeline, mesmo que peçam mais
GLOBAL_MAX = 20             # teto de réplicas vivas criadas via heartbeat no nó inteiro


def _blank(pid: str) -> dict:
    return {"replicacao": False, "max_replicas": DEFAULT_MAX_REPLICAS, "replicas": [],
            "replica_de": None, "batimentos": 0, "ultimo": None}


class Heartbeat:
    """Políticas de heartbeat por pipeline, persistidas num JSON simples."""

    def __init__(self, path: Path):
        self.path = Path(path)

    # --- persistência -------------------------------------------------------
    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, d: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, ensure_ascii=False))

    # --- leitura ------------------------------------------------------------
    def policy(self, pid: str) -> dict:
        d = self._load()
        pol = _blank(pid)
        pol.update({k: v for k, v in (d.get(pid) or {}).items() if k in pol})
        return pol

    def global_count(self) -> int:
        return int((self._load().get("_global") or {}).get("replicas_created", 0))

    def can_replicate(self, pid: str, *, global_killed: bool = False) -> tuple[bool, str]:
        if global_killed:
            return False, "kill switch global ligado — nada roda"
        pol = self.policy(pid)
        if not pol["replicacao"]:
            return False, "replicação desligada neste pipeline (ligue no heartbeat)"
        if len(pol["replicas"]) >= pol["max_replicas"]:
            return False, f"teto de réplicas do pipeline atingido ({pol['max_replicas']})"
        if self.global_count() >= GLOBAL_MAX:
            return False, f"teto global de réplicas atingido ({GLOBAL_MAX})"
        return True, "ok"

    # --- escrita ------------------------------------------------------------
    def set_policy(self, pid: str, *, replicacao: bool | None = None,
                   max_replicas: int | None = None) -> dict:
        d = self._load()
        pol = d.get(pid) or _blank(pid)
        for k, v in _blank(pid).items():
            pol.setdefault(k, v)
        if replicacao is not None:
            pol["replicacao"] = bool(replicacao)
        if max_replicas is not None:
            pol["max_replicas"] = max(0, min(int(max_replicas), HARD_MAX_PER_PIPELINE))
        d[pid] = pol
        self._save(d)
        return self.policy(pid)

    def note_replica(self, parent_pid: str, child_pid: str, *, ts: str | None = None) -> None:
        d = self._load()
        parent = d.get(parent_pid) or _blank(parent_pid)
        for k, v in _blank(parent_pid).items():
            parent.setdefault(k, v)
        if child_pid not in parent["replicas"]:
            parent["replicas"].append(child_pid)
        d[parent_pid] = parent
        child = d.get(child_pid) or _blank(child_pid)
        child["replica_de"] = parent_pid
        d[child_pid] = child
        g = d.get("_global") or {}
        g["replicas_created"] = int(g.get("replicas_created", 0)) + 1
        d["_global"] = g
        self._save(d)

    def beat(self, pid: str, *, ts: str | None = None) -> dict:
        d = self._load()
        pol = d.get(pid) or _blank(pid)
        for k, v in _blank(pid).items():
            pol.setdefault(k, v)
        pol["batimentos"] = int(pol.get("batimentos", 0)) + 1
        if ts is not None:
            pol["ultimo"] = ts
        d[pid] = pol
        self._save(d)
        return self.policy(pid)
