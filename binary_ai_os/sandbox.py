"""Sandbox de execução dos agentes.

- Sem rede por padrão: `unshare -rn` (namespace de usuário + rede só com loopback).
  Se não houver isolamento disponível, falha fechado (SandboxUnavailable).
- Ambiente limpo: nenhuma variável do host passa, exceto as explicitamente dadas.
- Limites: tempo, memória (RLIMIT_AS), tamanho de arquivo (RLIMIT_FSIZE).
- Cancelável: um threading.Event mata o grupo de processos (usado pelo kill switch).
"""

from __future__ import annotations

import os
import resource
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path


class SandboxUnavailable(RuntimeError):
    pass


@dataclass
class RunResult:
    cmd: list[str]
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    timed_out: bool = False
    cancelled: bool = False
    network_isolated: bool = True

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.cancelled

    def transcript(self) -> str:
        head = f"$ {' '.join(self.cmd)}\n# exit={self.exit_code} timed_out={self.timed_out} " \
               f"cancelled={self.cancelled} net_isolated={self.network_isolated} {self.duration_s:.2f}s\n"
        return head + "## stdout\n" + self.stdout + "\n## stderr\n" + self.stderr


def _probe_unshare() -> bool:
    exe = shutil.which("unshare")
    if not exe:
        return False
    try:
        return subprocess.run([exe, "-rn", "true"], capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@dataclass
class Sandbox:
    # Limite de memória virtual (RLIMIT_AS). Bibliotecas com uma thread por núcleo (duckdb, BLAS) reservam
    # muito espaço de endereço numa máquina grande; BAIOS_SANDBOX_MEM_MB ajusta por servidor.
    mem_mb: int = field(default_factory=lambda: int(os.environ.get("BAIOS_SANDBOX_MEM_MB", "4096")))
    fsize_mb: int = 512
    python: str = sys.executable
    # Sem unshare (ex.: container do Orbit/Flux), só roda se isto estiver ligado de propósito
    # (BAIOS_SANDBOX_ALLOW_NO_NETNS=1); a evidência registra network_isolated=0.
    allow_without_isolation: bool = field(
        default_factory=lambda: os.environ.get("BAIOS_SANDBOX_ALLOW_NO_NETNS", "") == "1")
    _net_isolation: bool | None = field(default=None, repr=False)

    @property
    def can_isolate_network(self) -> bool:
        if self._net_isolation is None:
            self._net_isolation = _probe_unshare()
        return self._net_isolation

    def _limits(self) -> None:  # roda no processo filho
        mem = self.mem_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem, mem))
        fs = self.fsize_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_FSIZE, (fs, fs))

    def env(self, cwd: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
        base = {
            "PATH": f"{Path(self.python).parent}:/usr/local/bin:/usr/bin:/bin",
            "HOME": str(cwd),
            "LANG": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "PYTHONHASHSEED": "0",
            "MALLOC_ARENA_MAX": "2",  # sem isto o glibc reserva 64 MB de endereço por thread e estoura o RLIMIT_AS
        }
        base.update(extra or {})
        return base

    def run(
        self,
        cmd: list[str],
        cwd: Path,
        *,
        timeout: float = 300,
        network: bool = False,
        env: dict[str, str] | None = None,
        cancel: threading.Event | None = None,
        on_output=None,
    ) -> RunResult:
        """on_output(stream, line): chamado a cada linha, para transmitir ao vivo."""
        isolated = not network
        full = list(cmd)
        if isolated:
            if self.can_isolate_network:
                full = ["unshare", "-rn", *full]
            elif self.allow_without_isolation:
                isolated = False  # liberado explicitamente; fica registrado no resultado
            else:
                raise SandboxUnavailable("isolamento de rede indisponível (unshare -rn); recusando executar")
        t0 = time.monotonic()
        proc = subprocess.Popen(
            full, cwd=cwd, env=self.env(cwd, env), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, preexec_fn=self._limits, start_new_session=True,
        )
        timed_out = cancelled = False
        out_chunks: list[str] = []
        err_chunks: list[str] = []

        def drain(stream, sink, name):
            for line in stream:
                sink.append(line)
                if on_output is not None:
                    try:
                        on_output(name, line.rstrip("\n"))
                    except Exception:  # noqa: BLE001 - quem assiste não derruba a execução
                        pass

        readers = [threading.Thread(target=drain, args=(proc.stdout, out_chunks, "stdout"), daemon=True),
                   threading.Thread(target=drain, args=(proc.stderr, err_chunks, "stderr"), daemon=True)]
        for r in readers:
            r.start()
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                cancelled = True
                break
            if time.monotonic() - t0 > timeout:
                timed_out = True
                break
            time.sleep(0.05)
        if timed_out or cancelled:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait()
        for r in readers:
            r.join(timeout=2)
        return RunResult(
            cmd=list(cmd), exit_code=proc.returncode, stdout="".join(out_chunks)[-200_000:],
            stderr="".join(err_chunks)[-200_000:], duration_s=time.monotonic() - t0,
            timed_out=timed_out, cancelled=cancelled, network_isolated=isolated,
        )
