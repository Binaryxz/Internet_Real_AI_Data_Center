"""Diário ao vivo de um pipeline: a conversa e o trabalho do time, evento a evento.

Cada evento é transmitido na hora (WebSocket do pipeline) e guardado em
`live/<pid>.jsonl` para quem abre a tela depois. Linhas de log são truncadas e
limitadas por pipeline; o registro completo continua nos artefatos assinados.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

MAX_LOG_LINES = 4000
MAX_LINE = 500


class Live:
    def __init__(self, root: Path, publish: Callable[[str, dict], None]):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.publish = publish
        self._lock = threading.Lock()
        self._log_count: dict[str, int] = {}

    def _file(self, pid: str) -> Path:
        if not re.fullmatch(r"pl_[0-9a-f]{12}", pid):
            raise KeyError(pid)
        return self.root / f"{pid}.jsonl"

    def emit(self, pid: str, type_: str, **data) -> dict:
        if type_ == "log":
            data["line"] = str(data.get("line", ""))[:MAX_LINE]
        ev = {"event": "live", "type": type_, "ts": datetime.now(timezone.utc).isoformat(), **data}
        with self._lock:
            keep = True
            if type_ == "log":
                n = self._log_count.get(pid, 0) + 1
                self._log_count[pid] = n
                keep = n <= MAX_LOG_LINES
            if keep:
                with self._file(pid).open("a") as f:
                    f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
        self.publish(pid, ev)
        return ev

    def say(self, pid: str, text: str, **extra) -> dict:
        return self.emit(pid, "message", role="polimata", text=text, **extra)

    def inherit(self, src: str, dst: str) -> int:
        """Copia a conversa de um pipeline para a iteração seguinte: o chat continua de onde parou."""
        n = 0
        for ev in self.events(src):
            if ev.get("type") != "message":
                continue
            data = {k: v for k, v in ev.items() if k not in ("event", "type", "ts", "next_pipeline")}
            data.setdefault("inherited_from", src)
            data["original_ts"] = ev.get("ts")
            self.emit(dst, "message", **data)
            n += 1
        return n

    def events(self, pid: str) -> list[dict]:
        f = self._file(pid)
        if not f.exists():
            return []
        texto = f.read_text()  # quem escreve pode estar no meio de uma linha: ela entra na próxima leitura
        return [json.loads(x) for x in texto[:texto.rfind("\n") + 1].split("\n") if x]
