"""Persistência SQLite: audit log encadeado por hash, pipelines e aprovações."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .crypto import canonical_json, sha256_bytes

GENESIS = "0" * 64

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit (
  seq INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  target TEXT NOT NULL,
  payload TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pipelines (id TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (id TEXT PRIMARY KEY, pipeline_id TEXT NOT NULL, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence (
  id INTEGER PRIMARY KEY AUTOINCREMENT, pipeline_id TEXT NOT NULL, doc TEXT NOT NULL
);
"""


def _entry_hash(prev_hash: str, entry: dict[str, Any]) -> str:
    return sha256_bytes(prev_hash.encode() + canonical_json(entry))


class Store:
    def __init__(self, path: Path | str = ":memory:"):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---------- audit log ----------
    def audit(self, actor: str, action: str, target: str, payload: dict[str, Any] | None = None) -> dict:
        with self._lock:
            row = self._db.execute("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row[0] if row else GENESIS
            entry = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "actor": actor,
                "action": action,
                "target": target,
                "payload": payload or {},
            }
            digest = _entry_hash(prev, entry)
            cur = self._db.execute(
                "INSERT INTO audit (ts, actor, action, target, payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                (entry["ts"], actor, action, target, json.dumps(entry["payload"], sort_keys=True), prev, digest),
            )
            self._db.commit()
            return {"seq": cur.lastrowid, **entry, "prev_hash": prev, "hash": digest}

    def audit_entries(self, target: str | None = None) -> list[dict]:
        sql = "SELECT seq, ts, actor, action, target, payload, prev_hash, hash FROM audit"
        args: tuple = ()
        if target is not None:
            sql += " WHERE target = ?"
            args = (target,)
        with self._lock:
            rows = self._db.execute(sql + " ORDER BY seq", args).fetchall()
        return [
            {"seq": r[0], "ts": r[1], "actor": r[2], "action": r[3], "target": r[4],
             "payload": json.loads(r[5]), "prev_hash": r[6], "hash": r[7]}
            for r in rows
        ]

    def verify_audit_chain(self) -> tuple[bool, int | None]:
        """(True, None) se íntegro; senão (False, seq da primeira entrada adulterada)."""
        prev = GENESIS
        for e in self.audit_entries():
            entry = {k: e[k] for k in ("ts", "actor", "action", "target", "payload")}
            if e["prev_hash"] != prev or _entry_hash(prev, entry) != e["hash"]:
                return False, e["seq"]
            prev = e["hash"]
        return True, None

    # ---------- documentos ----------
    def put_pipeline(self, pid: str, doc: dict) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO pipelines (id, doc) VALUES (?, ?)", (pid, json.dumps(doc)))
            self._db.commit()

    def get_pipeline(self, pid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT doc FROM pipelines WHERE id = ?", (pid,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_pipelines(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT doc FROM pipelines").fetchall()
        return [json.loads(r[0]) for r in rows]

    def put_approval(self, aid: str, pipeline_id: str, doc: dict) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO approvals (id, pipeline_id, doc) VALUES (?, ?, ?)",
                (aid, pipeline_id, json.dumps(doc)),
            )
            self._db.commit()

    def get_approval(self, aid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT doc FROM approvals WHERE id = ?", (aid,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_approvals(self, pipeline_id: str | None = None) -> list[dict]:
        with self._lock:
            if pipeline_id is None:
                rows = self._db.execute("SELECT doc FROM approvals").fetchall()
            else:
                rows = self._db.execute("SELECT doc FROM approvals WHERE pipeline_id = ?", (pipeline_id,)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def add_evidence(self, pipeline_id: str, doc: dict) -> None:
        with self._lock:
            self._db.execute("INSERT INTO evidence (pipeline_id, doc) VALUES (?, ?)", (pipeline_id, json.dumps(doc)))
            self._db.commit()

    def list_evidence(self, pipeline_id: str) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT doc FROM evidence WHERE pipeline_id = ? ORDER BY id", (pipeline_id,)
            ).fetchall()
        return [json.loads(r[0]) for r in rows]
