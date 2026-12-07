"""Deploy canário.

LocalDeployer: sobe o app do workspace como processo local (loopback), espera o
/health e roda as sondas de `deploy/canary.json`. É o alvo de teste da Fase 2.

Flux: `flux_spec` gera a especificação a partir de `deploy/flux.json`; o envio
para a rede exige chaves e pagamento, e passa pela aprovação humana. Este
módulo nunca gasta FLUX sozinho.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Deployment:
    pipeline_id: str
    port: int
    pid: int
    workspace: str
    started_at: float = field(default_factory=time.time)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


@dataclass
class ProbeResult:
    name: str
    ok: bool
    status: int | None
    latency_ms: float
    error: str = ""


class LocalDeployer:
    def __init__(self, python: str = sys.executable):
        self.python = python
        self.deployments: dict[str, Deployment] = {}
        self._procs: dict[str, subprocess.Popen] = {}

    def deploy(self, pipeline_id: str, workspace: Path, env: dict[str, str] | None = None,
               ready_timeout: float = 30, python: str | None = None) -> Deployment:
        self.stop(pipeline_id)
        port = free_port()
        log = open(workspace / "deploy.log", "ab")
        proc_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(workspace), "LANG": "C.UTF-8",
                    "PYTHONUNBUFFERED": "1", "APP_DATA_DIR": str(workspace / "runtime")}
        proc_env.update(env or {})
        proc = subprocess.Popen(
            [python or self.python, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=workspace, env=proc_env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
        dep = Deployment(pipeline_id, port, proc.pid, str(workspace))
        self.deployments[pipeline_id] = dep
        self._procs[pipeline_id] = proc
        deadline = time.monotonic() + ready_timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                if httpx.get(f"{dep.url}/health", timeout=1).status_code == 200:
                    return dep
            except httpx.HTTPError:
                pass
            time.sleep(0.2)
        return dep  # o canário decide; um app que não sobe falha nas sondas

    def kill_process(self, pipeline_id: str) -> None:
        """Injeção de falha: derruba o processo sem limpar o registro."""
        proc = self._procs.get(pipeline_id)
        if proc and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()

    def stop(self, pipeline_id: str) -> bool:
        proc = self._procs.pop(pipeline_id, None)
        self.deployments.pop(pipeline_id, None)
        if proc is None:
            return False
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        return True

    def alive(self, pipeline_id: str) -> bool:
        proc = self._procs.get(pipeline_id)
        return proc is not None and proc.poll() is None

    def stop_all(self) -> None:
        for pid in list(self._procs):
            self.stop(pid)

    def probe(self, pipeline_id: str, canary_file: Path) -> list[ProbeResult]:
        dep = self.deployments.get(pipeline_id)
        spec = json.loads(canary_file.read_text())
        results = []
        for p in spec["probes"]:
            t0 = time.monotonic()
            if dep is None:
                results.append(ProbeResult(p["name"], False, None, 0.0, "sem deployment"))
                continue
            try:
                r = httpx.request(p.get("method", "GET"), dep.url + p["path"], json=p.get("json"),
                                  headers=p.get("headers"), timeout=p.get("timeout", 10))
                ok = r.status_code == p.get("expect_status", 200)
                if ok and "expect_json" in p:
                    body = r.json()
                    ok = all(body.get(k) == v for k, v in p["expect_json"].items())
                results.append(ProbeResult(p["name"], ok, r.status_code, (time.monotonic() - t0) * 1000))
            except (httpx.HTTPError, ValueError) as e:
                results.append(ProbeResult(p["name"], False, None, (time.monotonic() - t0) * 1000, type(e).__name__))
        return results


def flux_spec(blueprint: str, pipeline_id: str, workspace: Path) -> dict:
    """Especificação de app Flux a partir do rascunho do template (não envia nada)."""
    draft = json.loads((workspace / "deploy" / "flux.json").read_text())
    name = f"baios{blueprint.replace('_', '')}{pipeline_id[-6:]}"[:32].lower()
    spec = dict(draft)
    spec["name"] = name
    spec["description"] = f"Binary AI OS · {blueprint} · {pipeline_id}"
    return spec
