"""Motor de modelos do nó: colibri para os modelos próprios, Ollama como reserva.

Fica na porta que o resto do sistema já usa para o Ollama (127.0.0.1:11434), então o
Binary AI OS e o Abliterated não mudam:
  - /v1/*        OpenAI: o campo "model" (id ou alias) escolhe o motor colibri; o resto vai ao Ollama.
  - /api/tags    modelos prontos (aliases dos do colibri + os do Ollama).
  - /api/pull    modelo gerenciado: dispara o preparo e diz em que pé está; outro: repassa ao Ollama.
Modelos novos que o colibri não carrega ("engine": "llama" em models.json) rodam no llama-server oficial, tirado da imagem
pública do llama.cpp com o sha256 de cada camada fixado.
  - /motor/status estado de cada modelo (baixando, importando, no ar, falta RAM, falhou).

Preparo de cada modelo, em ordem: arquivo já baixado e conferido → blob completo do Ollama
(o blob é o próprio GGUF, nome = sha256) → download direto do Hugging Face (várias conexões) → pull pelo Ollama
com retomada. Todo arquivo é conferido pelo sha256 fixado em models.json antes de ir ao ar.
"""

from __future__ import annotations

import hashlib
import asyncio
import base64
import io
import json
import os
import re
import shutil
import socket
import subprocess
import tarfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
CHUNK = 8 << 20
PEDACO = 32 << 20  # download em pedaços
CONEXOES = int(os.environ.get("BX_DOWNLOAD_CONEXOES", "12"))


def log(msg: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {msg}", flush=True)


def ram_limit_gb() -> float:
    """RAM que o contêiner pode usar (limite do cgroup, senão a da máquina)."""
    for p in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            v = Path(p).read_text().strip()
            if v.isdigit() and int(v) < 1 << 50:
                return int(v) / 2**30
        except OSError:
            pass
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError):
        return 0.0


CGROUP = Path("/sys/fs/cgroup")


def cpus(raiz: Path = CGROUP) -> tuple[int, float | None]:
    """(CPUs que o processo enxerga, cota do contêiner). Num nó grande ele enxerga todas, mas só pode gastar a cota."""
    vistas = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    try:
        cota, periodo = (raiz / "cpu.max").read_text().split()
        return vistas, None if cota == "max" else int(cota) / int(periodo)
    except (OSError, ValueError):
        pass
    try:
        cota = int((raiz / "cpu/cpu.cfs_quota_us").read_text())
        return vistas, cota / int((raiz / "cpu/cpu.cfs_period_us").read_text()) if cota > 0 else None
    except (OSError, ValueError, ZeroDivisionError):
        return vistas, None


def cpu_segurada(raiz: Path = CGROUP) -> tuple[int, int]:
    """(períodos, períodos em que o contêiner estourou a cota e foi pausado), desde que ele existe."""
    for p in ("cpu.stat", "cpu/cpu.stat"):
        try:
            d = dict(x.split()[:2] for x in (raiz / p).read_text().splitlines())
            return int(d.get("nr_periods", 0)), int(d.get("nr_throttled", 0))
        except (OSError, ValueError):
            pass
    return 0, 0


def ambiente_modelo(juntos: int = 1) -> dict:
    """Threads de cada modelo. O contêiner tem uma cota de CPU e, quando a soma das threads passa dela, o sistema pausa todas
    no meio da conta. Por isso a cota é dividida entre os modelos que ficam no ar ao mesmo tempo (`juntos`)."""
    vistas, cota = cpus()
    total = min(vistas, cota) if cota and cota >= 1 else vistas
    n = os.environ.get("BX_THREADS_POR_MODELO") or str(max(1, int(total // max(1, juntos))))
    return {**os.environ, "OMP_NUM_THREADS": n, "COLI_NO_OMP_TUNE": "1"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while b := f.read(CHUNK):
            h.update(b)
    return h.hexdigest()


# Sem logs: o colibri escreve uma linha por pedido ("[api] … POST /v1/chat/completions") e as estatísticas de cada
# resposta ("turn N: …"). Nada disso vai para o disco; ficam só partida, erros e avisos do motor.
PER_REQUEST = re.compile(rb'^\[api\] \S+ - "|\] turn \d+:|^\[api\] tool|log_server_r|^[\d.]+ . slot ')
# Da imagem do llama.cpp só interessam o servidor e as bibliotecas dele (com a libc da própria imagem: a do nó é mais antiga).
LLAMA_LIBS = re.compile(r"usr/lib/x86_64-linux-gnu/(ld-linux-x86-64|lib(c|m|dl|rt|pthread|resolv|stdc\+\+|gcc_s|gomp|ssl|crypto|z|zstd|nss_\w+))[.-][^/]*$")


def keep_log(stream, logf) -> None:
    with logf:
        for line in iter(stream.readline, b""):
            if not PER_REQUEST.search(line):
                logf.write(line)
                logf.flush()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@dataclass
class Model:
    id: str
    aliases: list[str]
    repo: str
    revision: str
    file: str
    sha256: str
    size: int
    ram_gb: int
    min_ram_gb: int | None = None  # MoE: o colibri roda com parte dos especialistas na RAM (o resto vem do disco)
    ram_used: float | None = None   # RAM com que o processo foi ligado
    engine: str = "colibri"
    partes: list[dict] = field(default_factory=list, repr=False)  # GGUF dividido: file, sha256 e size de cada pedaço, em ordem
    pai: Model | None = field(default=None, repr=False)  # este é um pedaço: o estado aparece no modelo inteiro
    contexto: int = 32768
    local: str | None = None  # IA registrada pela Forja: o arquivo já está no volume
    state: str = "pendente"
    detail: str = ""
    path: str | None = None
    port: int | None = None
    proc: subprocess.Popen | None = field(default=None, repr=False)
    last_used: float = 0.0  # time.monotonic() do último pedido: escolhe quem descarregar (LRU)
    inflight: int = 0       # pedidos em curso: um modelo ocupado nunca é descarregado

    def names(self) -> set[str]:
        return {self.id, *self.aliases}

    def public(self) -> dict:
        return {"id": self.id, "aliases": self.aliases, "state": self.state, "detail": self.detail,
                "file": self.file, "ram_gb": self.ram_gb, "ram_used": self.ram_used, "engine": self.engine}


@dataclass
class Remoto:
    """Modelo que roda em outra máquina (no_modelo.py): aqui só se encaminha."""
    id: str
    url: str
    token: str = field(repr=False, default="")
    aliases: list[str] = field(default_factory=list)
    file: str = ""
    ram_gb: float = 0
    state: str = "conectando"
    detail: str = "máquina própria"

    def names(self) -> set[str]:
        return {self.id, *self.aliases}

    def public(self) -> dict:
        return {"id": self.id, "aliases": self.aliases, "state": self.state, "detail": self.detail, "file": self.file,
                "ram_gb": self.ram_gb, "ram_used": None, "engine": "remoto"}


def do_config(m: dict) -> Model:
    return Model(**{k: m[k] for k in ("id", "aliases", "repo", "revision", "file", "sha256", "size", "ram_gb")},
                 **{k: m[k] for k in ("min_ram_gb", "engine", "partes", "contexto") if k in m})


class Motor:
    def __init__(self, data: Path, config: dict, ollama_url: str = "http://127.0.0.1:11435",
                 hf_url: str = "https://huggingface.co", prebuilt: Path | None = None,
                 ram_gb: float | None = None, http: httpx.Client | None = None):
        self.data = data
        self.cfg = config
        self.ollama_url = ollama_url.rstrip("/")
        self.hf_url = hf_url.rstrip("/")
        self.prebuilt = prebuilt or HERE / "bin" / "qwen36"
        self.ram_gb = ram_limit_gb() if ram_gb is None else ram_gb
        self.http = http or httpx.Client(timeout=httpx.Timeout(60, read=600), follow_redirects=True)
        # Folga para site, OS, sistema e cache de disco. Medido em 30/12 no contêiner de 46,9 GB: com 40 GB de modelos os
        # pesos saem do cache e são relidos do disco a cada resposta (0,6 s viram 60 s); com 37 GB roda normal.
        self.margem = max(4.0, 0.17 * self.ram_gb)
        self.models = [do_config(m) for m in config["models"]]
        so = {x for x in os.environ.get("BX_MODELOS", "").replace(",", " ").split() if x}
        if so:  # máquina dedicada: só baixa e serve estes
            if faltam := so - {m.id for m in self.models}:
                raise ValueError(f"BX_MODELOS tem modelo desconhecido: {', '.join(sorted(faltam))}")
            self.models = [m for m in self.models if m.id in so]
        else:  # os "dedicada" não cabem junto com os outros: só numa máquina deles
            fora = {m["id"] for m in config["models"] if m.get("dedicada")}
            self.models = [m for m in self.models if m.id not in fora]
        self.remotos: dict[str, Remoto] = {}
        self.arquivo_remotos = Path(os.environ.get("BX_MOTORES_ARQUIVO") or data / "api" / "motores.json")
        self.ler_remotos()
        self.colibri_dir = data / "colibri"
        self.registry = data / "os" / "forja" / "registry.json"
        self.lock = threading.Lock()
        self.baixa = threading.Lock()
        self.pausa = 3.0  # segundos entre tentativas de um pedaço
        self.engine_error: str | None = None
        self.loading: set[str] = set()  # ids subindo sob demanda agora (evita carregar duas vezes)

    # ------------------------------------------------------------------ busca
    def ler_remotos(self) -> list[str]:
        """Modelos que têm máquina própria (o site grava o arquivo em PUT /admin/motores). Saem da memória daqui."""
        try:
            cfg = json.loads(self.arquivo_remotos.read_text())
        except (OSError, ValueError):
            cfg = {}
        novos = {}
        por_id = {m["id"]: m for m in self.cfg["models"]}
        for i, x in cfg.items():
            if i in por_id and x.get("url") and x.get("token"):
                velho = self.remotos.get(i)
                novos[i] = velho if velho and (velho.url, velho.token) == (x["url"].rstrip("/"), x["token"]) else Remoto(
                    i, x["url"].rstrip("/"), x["token"], list(por_id[i]["aliases"]), por_id[i]["file"], por_id[i]["ram_gb"])
        voltam = [i for i in self.remotos if i not in novos]
        self.remotos = novos
        for m in [m for m in self.models if m.id in novos]:
            self.models.remove(m)
            if m.proc and m.proc.poll() is None:
                m.proc.terminate()
            log(f"{m.id}: agora roda em máquina própria")
        for i in voltam:
            if por_id[i].get("dedicada"):
                continue
            m = do_config(por_id[i])
            self.models.append(m)
            threading.Thread(target=self.prepare, args=(m,), daemon=True).start()
        return list(novos)

    def remoto(self, name: str) -> Remoto | None:
        return next((x for x in self.remotos.values() if name in x.names()), None)

    def olhar_remotos(self) -> None:
        for x in list(self.remotos.values()):
            try:
                r = self.http.get(f"{x.url}/motor/status", headers={"x-motor-token": x.token}, timeout=15)
                if r.status_code == 401:
                    x.state, x.detail = "falhou", "a máquina recusou o token"
                    continue
                r.raise_for_status()
                m = next(m for m in r.json()["models"] if m["id"] == x.id)
                novo, detalhe = m["state"], f"{m['detail']} (máquina própria)".strip()
            except StopIteration:
                novo, detalhe = "falhou", "a máquina não serve este modelo"
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                novo, detalhe = "fora do ar", f"a máquina não respondeu ({type(e).__name__})"
            if novo != x.state and not novo.startswith("baixando"):
                log(f"{x.id}: {novo} — {detalhe}")
            x.state, x.detail = novo, detalhe

    def vigiar_remotos(self, every: float = 15) -> None:
        while True:
            self.olhar_remotos()
            time.sleep(every)

    def find(self, name: str) -> Model | None:
        m = next((m for m in self.models if name in m.names()), None)
        if m is None and name.startswith("ia-"):
            self.sync_registry()
            m = next((m for m in self.models if name in m.names()), None)
        return m

    def sync_registry(self) -> list[Model]:
        """IAs registradas pela Forja (GGUF com sha256 no volume) entram no motor."""
        try:
            reg = json.loads(self.registry.read_text())
        except (OSError, ValueError):
            return []
        new = []
        with self.lock:
            known = {m.id for m in self.models}
            for r in reg:
                if r.get("file") and r.get("sha256") and r["id"] not in known:
                    m = Model(id=r["id"], aliases=[], repo="forja", revision=r.get("job", ""), file=Path(r["file"]).name,
                              sha256=r["sha256"], size=int(r["size"]), ram_gb=int(r.get("ram_gb", 2)), local=r["file"])
                    self.models.append(m)
                    new.append(m)
        for m in new:
            log(f"{m.id}: IA da Forja registrada; preparando")
        return new

    def set(self, m: Model, state: str, detail: str = "") -> None:
        m = m.pai or m
        if (m.state, m.detail) != (state, detail) and not state.startswith("baixando"):
            log(f"{m.id}: {state}{' — ' + detail if detail else ''}")
        m.state, m.detail = state, detail

    # ------------------------------------------------------------------ colibri
    def coli(self) -> Path:
        return self.colibri_dir / "src" / "c" / "coli"

    def ensure_colibri(self) -> bool:
        src = self.colibri_dir / "src"
        engine = src / "c" / "qwen36"
        if engine.exists():
            return True
        try:
            if not (src / ".git").exists():
                shutil.rmtree(src, ignore_errors=True)
                src.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(["git", "clone", "-q", self.cfg["colibri"]["repo"], str(src)], check=True, timeout=900)
            subprocess.run(["git", "-C", str(src), "checkout", "-q", self.cfg["colibri"]["commit"]], check=True, timeout=120)
            if shutil.which("make") and (shutil.which("gcc") or shutil.which("cc")):
                r = subprocess.run(["make", "-C", str(src / "c"), "-j", str(os.cpu_count() or 2), "qwen36"],
                                   capture_output=True, text=True, timeout=1800)
                if r.returncode == 0 and engine.exists():
                    log("colibri compilado neste nó")
                    return True
                log(f"compilação do colibri falhou; usando o binário pronto: {r.stderr[-300:]}")
            if self.prebuilt.exists():
                shutil.copy2(self.prebuilt, engine)
                engine.chmod(0o755)
                log("colibri: binário pronto (estático, x86-64-v3)")
                return True
            self.engine_error = "sem compilador e sem binário pronto"
        except (subprocess.SubprocessError, OSError) as e:
            self.engine_error = f"colibri indisponível: {e}"
        log(self.engine_error)
        return False

    def llama(self) -> Path:
        return self.data / "llama" / self.cfg["llama"]["versao"]

    def ensure_llama(self) -> bool:
        """Baixa as camadas fixadas da imagem oficial e extrai só o servidor e as bibliotecas (uns 60 MB no disco)."""
        dst, c = self.llama(), self.cfg["llama"]
        if (dst / "app" / "llama-server").exists():
            return True
        tmp = dst.with_name(dst.name + ".tmp")
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            r = self.http.get(f"https://{c['registro']}/token", params={"scope": f"repository:{c['imagem']}:pull"})
            r.raise_for_status()
            auth = {"authorization": f"Bearer {r.json()['token']}"}
            for d in c["camadas"]:
                r = self.http.get(f"https://{c['registro']}/v2/{c['imagem']}/blobs/sha256:{d}", headers=auth)
                r.raise_for_status()
                if hashlib.sha256(r.content).hexdigest() != d:
                    raise ValueError(f"camada {d[:12]} veio com sha256 errado")
                with tarfile.open(fileobj=io.BytesIO(r.content)) as tar:
                    for x in tar:
                        if not x.isdir() and (x.name.startswith("app/") or LLAMA_LIBS.match(x.name)):
                            tar.extract(x, tmp, filter="data")
            shutil.rmtree(dst, ignore_errors=True)
            tmp.rename(dst)
            log(f"llama-server {c['versao']} instalado")
            return True
        except (httpx.HTTPError, OSError, ValueError, KeyError, tarfile.TarError) as e:
            self.engine_error = f"llama-server indisponível: {type(e).__name__}: {e}"
            log(self.engine_error)
            return False

    def ensure_engine(self, m: Model) -> bool:
        return self.ensure_llama() if m.engine == "llama" else self.ensure_colibri()

    def comando_llama(self, m: Model, gguf: Path) -> list[str]:
        d = self.llama()
        libs = d / "usr/lib/x86_64-linux-gnu"
        return [str(libs / "ld-linux-x86-64.so.2"), "--library-path", f"{d / 'app'}:{libs}", str(d / "app" / "llama-server"),
                "--model", str(gguf), "--alias", m.id, "--host", "127.0.0.1", "--port", str(m.port), "--parallel", "1",
                "--threads", ambiente_modelo(self.juntos())["OMP_NUM_THREADS"], "--ctx-size", str(m.contexto), "--fit", "off",
                "--jinja", "--cache-ram", "2048", "--log-verbosity", "2", "--no-webui"]

    # ------------------------------------------------------------------ arquivo do modelo
    def marker(self, m: Model) -> Path:
        d = self.data / "gguf" / ".conferidos"
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{m.sha256}.{m.size}"

    def verified(self, path: Path, m: Model) -> bool:
        """Tamanho e sha256 conferem. A marca fica fora da pasta do Ollama, que não gosta de arquivos estranhos."""
        if not path.exists() or path.stat().st_size != m.size:
            return False
        if self.marker(m).exists():
            return True
        self.set(m, "conferindo", "sha256 do arquivo")
        if sha256_file(path) != m.sha256:
            return False
        self.marker(m).touch()
        return True

    def link_blob(self, m: Model, blob: Path) -> Path:
        """O colibri lê o GGUF no lugar: um link com o nome do arquivo aponta para o blob do Ollama (sem cópia)."""
        dst = self.data / "gguf" / m.file
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_symlink() or dst.exists():
            dst.unlink()
        dst.symlink_to(blob)
        return dst

    def ollama_blob(self, m: Model) -> Path:
        return self.data / "ollama" / "blobs" / f"sha256-{m.sha256}"

    def via_ollama(self, m: Model) -> Path | None:
        blob = self.ollama_blob(m)
        if self.verified(blob, m):
            return self.link_blob(m, blob)
        if m.pai or os.environ.get("BX_SEM_OLLAMA") == "1":
            return None
        try:
            self.set(m, "baixando", "pelo Ollama")
            with self.http.stream("POST", f"{self.ollama_url}/api/pull", json={"model": m.aliases[0], "stream": True},
                                  timeout=httpx.Timeout(60, read=900)) as r:
                if r.status_code >= 400:
                    log(f"{m.id}: Ollama recusou o pull ({r.status_code}); vou direto ao Hugging Face")
                    return None
                for line in r.iter_lines():
                    ev = json.loads(line) if line.strip() else {}
                    if ev.get("error"):
                        log(f"{m.id}: Ollama: {ev['error']}; vou direto ao Hugging Face")
                        return None
                    if ev.get("total"):
                        self.set(m, "baixando", f"{100 * ev.get('completed', 0) // ev['total']}% (Ollama)")
        except (httpx.HTTPError, ValueError) as e:
            log(f"{m.id}: pull pelo Ollama falhou ({type(e).__name__}); vou direto ao Hugging Face")
            return None
        return self.link_blob(m, blob) if self.verified(blob, m) else None

    def via_hf(self, m: Model) -> Path | None:
        """Baixa em pedaços por várias conexões. O que já veio fica no disco (.part + .mapa): reiniciar não perde nada."""
        dst = self.data / "gguf" / m.file
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.is_symlink():
            dst.unlink()
        for resto in (self.data / "ollama" / "blobs").glob(f"sha256-{m.sha256}-partial*"):
            resto.unlink(missing_ok=True)  # metade do mesmo arquivo largada pelo Ollama: só ocupa disco
        part, mapa = dst.with_name(dst.name + ".part"), dst.with_name(dst.name + ".mapa")
        url = f"{self.hf_url}/{m.repo}/resolve/{m.revision}/{m.file}"
        total = -(-m.size // PEDACO)
        for _ in range(2):  # a segunda volta só acontece se o sha256 não conferir
            have = part.stat().st_size if part.exists() else 0
            try:
                feitos = {int(x) for x in mapa.read_text().split()} if mapa.exists() else set(range(min(have, m.size) // PEDACO))
            except ValueError:
                feitos = set()
            if not part.exists():
                part.touch()
                feitos = set()
            with part.open("r+b") as f:
                f.truncate(m.size)
            mapa.write_text("".join(f"{x}\n" for x in sorted(feitos)))
            trava, t0, inicio = threading.Lock(), time.monotonic(), len(feitos)
            marco = [10 * len(feitos) // total]

            def pedaco(n: int) -> bool:
                de, ate = n * PEDACO, min(m.size, (n + 1) * PEDACO)
                for tentativa in range(1, 9):
                    try:
                        with self.http.stream("GET", url, headers={"range": f"bytes={de}-{ate - 1}"},
                                              timeout=httpx.Timeout(30, read=60)) as r:
                            if r.status_code != 206 and not (r.status_code == 200 and de == 0):
                                raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
                            falta = ate - de
                            with part.open("r+b") as f:
                                f.seek(de)
                                for b in r.iter_bytes(1 << 20):
                                    f.write(b[:falta])
                                    falta -= min(falta, len(b))
                                    if not falta:
                                        break
                        if falta:
                            raise httpx.ReadError("veio incompleto")
                        break
                    except httpx.HTTPError as e:
                        if tentativa == 8:
                            log(f"{m.id}: pedaço {n} falhou 8 vezes ({type(e).__name__}: {e})")
                            return False
                        time.sleep(min(30, self.pausa * tentativa))
                with trava:
                    feitos.add(n)
                    with mapa.open("a") as f:
                        f.write(f"{n}\n")
                    pct = 100 * len(feitos) // total
                    vel = (len(feitos) - inicio) * PEDACO / 1e6 / max(0.001, time.monotonic() - t0)
                    self.set(m, "baixando", f"{pct}% a {vel:.0f} MB/s")
                    if pct // 10 > marco[0]:
                        marco[0] = pct // 10
                        log(f"{m.id}: baixando, {pct}% a {vel:.0f} MB/s")
                return True

            self.set(m, "baixando", f"{100 * inicio // total}%")
            log(f"{m.id}: baixando do Hugging Face, começando em {100 * inicio // total}%")
            with ThreadPoolExecutor(CONEXOES) as ex:
                if not all(ex.map(pedaco, [n for n in range(total) if n not in feitos])):
                    return None
            self.set(m, "conferindo", "sha256 do arquivo")
            ok = sha256_file(part) == m.sha256
            mapa.unlink(missing_ok=True)
            if ok:
                part.rename(dst)
                self.marker(m).touch()
                return dst
            log(f"{m.id}: sha256 não confere; baixando de novo")
            part.unlink()
        return None

    def fetch(self, m: Model) -> Path | None:
        if m.local:
            p = Path(m.local)
            return p if self.verified(p, m) else None
        if m.partes:  # o llama-server abre o primeiro pedaço e acha os outros pelo nome, na mesma pasta
            achados = []
            for x in m.partes:
                p = self.fetch(Model(m.id, m.aliases, m.repo, m.revision, x["file"], x["sha256"], x["size"], m.ram_gb, pai=m))
                if p is None:
                    return None
                achados.append(p)
            return achados[0]
        local = self.data / "gguf" / m.file
        if self.verified(local, m):
            return local
        if self.verified(self.ollama_blob(m), m):
            return self.link_blob(m, self.ollama_blob(m))
        self.set(m, "baixando", "na fila")
        with self.baixa:  # um download por vez, com a banda toda: três juntos atrasam os três
            return self.via_hf(m) or self.via_ollama(m)

    # ------------------------------------------------------------------ no ar
    def used_ram(self) -> float:
        return sum(x.ram_used or x.ram_gb for x in self.models if x.state in ("no ar", "ligando"))

    def serve(self, m: Model, gguf: Path) -> None:
        out = self.colibri_dir / "models" / m.id
        if m.engine == "colibri" and not (out / "config.json").exists():
            self.set(m, "importando")
            r = subprocess.run([str(self.coli()), "import", "--out", str(out), str(gguf)],
                               capture_output=True, text=True, timeout=1800)
            if r.returncode != 0:
                self.set(m, "falhou", f"import: {(r.stderr or r.stdout)[-300:]}")
                return
        with self.lock:
            margin = self.margem
            free = self.ram_gb - self.used_ram() - margin
            ram = float(m.ram_gb)
            if ram > free and m.min_ram_gb:
                # MoE com menos especialistas na RAM (mais lento, mas no ar), guardando lugar para as IAs da Forja
                reserve = sum(x.ram_gb for x in self.models if x.local and x is not m and x.state not in ("no ar", "ligando"))
                if free - reserve >= m.min_ram_gb:
                    ram = float(int(free - reserve))
            if ram > free:
                self.set(m, "falta RAM", f"precisa de {m.min_ram_gb or m.ram_gb:g} GB; o contêiner tem {self.ram_gb:.1f} GB "
                                         f"e {self.used_ram():g} GB já estão em uso")
                return
            m.ram_used = ram
            self.set(m, "ligando", "" if ram >= m.ram_gb else f"com {ram:g} GB de {m.ram_gb:g} (especialistas vêm do disco)")
        m.port = free_port()
        logf = (self.data / f"colibri-{m.id}.log").open("ab")
        if m.engine == "llama":
            cmd, pasta, pronto = self.comando_llama(m, gguf), self.llama() / "app", "health"  # ele procura as bibliotecas de CPU na pasta atual
        else:
            cmd = [str(self.coli()), "serve", "--model", str(out), "--host", "127.0.0.1",
                   "--port", str(m.port), "--model-id", m.id, "--ram", str(int(m.ram_used or m.ram_gb)), "--no-think"]
            pasta, pronto = None, "v1/models"
        m.proc = subprocess.Popen(cmd, cwd=pasta, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=ambiente_modelo(self.juntos()))
        threading.Thread(target=keep_log, args=(m.proc.stdout, logf), daemon=True, name=f"log-{m.id}").start()
        for _ in range(600):
            if m.proc.poll() is not None:
                self.set(m, "falhou", f"o motor saiu (código {m.proc.returncode}); ver colibri-{m.id}.log")
                return
            try:
                if httpx.get(f"http://127.0.0.1:{m.port}/{pronto}", timeout=2).status_code == 200:  # local, nunca pelo cliente do HF
                    m.last_used = time.monotonic()
                    self.set(m, "no ar", f"porta {m.port}" + (f", {m.ram_used:g} GB de RAM" if m.ram_used and m.ram_used < m.ram_gb else ""))
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
        self.set(m, "falhou", "o motor não respondeu em 10 minutos")

    def prepare(self, m: Model) -> None:
        if m.state in ("no ar", "ligando", "importando") or m.state.startswith("baixando") or m.state == "conferindo":
            return
        try:
            gguf = self.fetch(m)
            if gguf is None:
                self.set(m, "falhou", "não consegui baixar o arquivo com o sha256 certo")
                return
            m.path = str(gguf)
            if self.ensure_engine(m):
                self.serve(m, gguf)
            else:
                self.set(m, "baixado", self.engine_error or "")
        except Exception as e:  # noqa: BLE001 — um modelo com problema não derruba os outros
            self.set(m, "falhou", f"{type(e).__name__}: {e}")

    # ------------------------------------------------------------------ sob demanda (LRU)
    def touch(self, m: Model) -> None:
        m.last_used = time.monotonic()

    def can_load(self, m: Model) -> bool:
        """O modelo está no disco (ou dá pra baixar) e só não está na RAM: pode subir sob demanda.
        Em "falta RAM" só vale se, despejando os ociosos, o mínimo dele caberia (senão seria retry infinito)."""
        if m.state in ("em espera", "baixado", "pendente"):
            return True
        if m.state == "falta RAM":
            return float(m.min_ram_gb or m.ram_gb) <= self.ram_gb - self.margem
        return False

    def _evict(self, victim: Model) -> None:
        """Descarrega um modelo da RAM (encerra o processo do colibri). Chamado com self.lock."""
        log(f"{victim.id}: descarregando da RAM para abrir espaço (LRU)")
        try:
            if victim.proc and victim.proc.poll() is None:
                victim.proc.terminate()
                try:
                    victim.proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    victim.proc.kill()
        except Exception:  # noqa: BLE001 — despejo nunca derruba o motor
            pass
        victim.proc, victim.port, victim.ram_used = None, None, None
        victim.state, victim.detail = "em espera", "descarregado para liberar RAM"

    def make_room(self, m: Model) -> None:
        """Descarrega os modelos ociosos menos usados até caber a RAM mínima de m."""
        need = float(m.ram_gb)  # inteiro na RAM; se os ocupados não deixarem, serve() tenta com o mínimo
        margin = self.margem
        with self.lock:
            while self.ram_gb - self.used_ram() - margin < need:
                victims = [x for x in self.models
                           if x.state == "no ar" and x.proc and x is not m and x.inflight == 0]
                if not victims:
                    break
                self._evict(min(victims, key=lambda x: x.last_used))

    def load_on_demand(self, m: Model) -> None:
        """Sobe um modelo que está no disco mas fora da RAM, abrindo espaço antes (uma vez por modelo)."""
        with self.lock:
            if m.id in self.loading or m.state in ("no ar", "ligando", "importando", "conferindo") or m.state.startswith("baixando"):
                return
            self.loading.add(m.id)
        try:
            gguf = Path(m.path) if m.path and Path(m.path).exists() else self.fetch(m)
            if gguf is None:
                self.set(m, "falhou", "não consegui baixar o arquivo com o sha256 certo")
                return
            m.path = str(gguf)
            if not self.ensure_engine(m):
                self.set(m, "baixado", self.engine_error or "")
                return
            self.make_room(m)
            self.serve(m, gguf)
        except Exception as e:  # noqa: BLE001 — um modelo com problema não derruba os outros
            self.set(m, "falhou", f"{type(e).__name__}: {e}")
        finally:
            with self.lock:
                self.loading.discard(m.id)

    def wait_ollama(self, seconds: int = 180) -> bool:
        """O Ollama é o baixador preferido (retoma downloads parciais dele); espera ele subir um pouco."""
        if os.environ.get("BX_SEM_OLLAMA") == "1":
            return False
        for _ in range(seconds // 3):
            try:
                if self.http.get(f"{self.ollama_url}/api/version", timeout=3).status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(3)
        log("motor: Ollama não subiu; baixando direto do Hugging Face")
        return False

    def run(self) -> None:
        vistas, cota = cpus()
        log(f"motor: {len(self.models)} modelos, RAM do contêiner {self.ram_gb:.1f} GB, "
            f"{vistas} CPUs visíveis, cota {cota or 'sem limite'}, {ambiente_modelo(self.juntos())['OMP_NUM_THREADS']} threads por modelo")
        threading.Thread(target=self.vigiar_remotos, daemon=True).start()
        self.wait_ollama()
        self.sync_registry()
        for m in list(self.models):  # um de cada vez: disco e rede não aguentam três downloads grandes juntos
            self.prepare(m)
        threading.Thread(target=self.watchdog, daemon=True).start()

    def juntos(self) -> int:
        """Quantos modelos grandes cabem na memória ao mesmo tempo (os da Forja são pequenos e quase sempre parados)."""
        livre, n = self.ram_gb - self.margem, 0
        for m in sorted((m for m in self.models if not m.local), key=lambda m: m.ram_gb):
            if m.ram_gb >= 10 and m.ram_gb <= livre:
                livre, n = livre - m.ram_gb, n + 1
        return max(1, n)

    def dead(self, m: Model) -> bool:
        """Modelo marcado como no ar, mas o processo do colibri já saiu."""
        return m.state == "no ar" and m.proc is not None and m.proc.poll() is not None

    def revive(self, m: Model) -> None:
        """Religa um modelo cujo processo morreu (um de cada vez; o motivo vai para o log)."""
        with self.lock:
            if not self.dead(m):
                return
            code = m.proc.returncode
            m.proc, m.port = None, None
            tail = ""
            try:
                tail = (self.data / f"colibri-{m.id}.log").read_text(errors="replace").strip().splitlines()[-3:]
                tail = " | ".join(x[:200] for x in tail)
            except OSError:
                pass
            self.set(m, "religando", f"o processo saiu (código {code}); {tail}".strip())
        if m.path:
            self.serve(m, Path(m.path))
        else:
            self.prepare(m)

    def watchdog(self, every: float = 20) -> None:
        inicio, antes = time.monotonic(), cpu_segurada()
        while True:
            if antes and time.monotonic() - inicio > 300:  # uma medida só, depois de 5 min no ar
                a, b = (x - y for x, y in zip(cpu_segurada(), antes))
                log(f"motor: CPU estourou a cota em {100 * b / a:.0f}% do tempo nos primeiros 5 min" if a else "motor: CPU sem cota medida")
                antes = None
            for m in list(self.models):
                if self.dead(m):
                    try:
                        self.revive(m)
                    except Exception as e:  # noqa: BLE001 — o vigia nunca para
                        self.set(m, "falhou", f"ao religar: {type(e).__name__}: {e}")
            time.sleep(every)

    def stop(self) -> None:
        for m in self.models:
            if m.proc and m.proc.poll() is None:
                m.proc.terminate()

    def status(self) -> dict:
        return {"ram_gb": round(self.ram_gb, 1), "engine_error": self.engine_error,
                "models": [m.public() for m in [*self.remotos.values(), *self.models]]}


# ---------------------------------------------------------------------- roteador HTTP
from fastapi import FastAPI, Request  # noqa: E402 — no topo do módulo: as anotações são resolvidas pelo nome
from fastapi.responses import JSONResponse, Response, StreamingResponse  # noqa: E402


def create_app(motor: Motor):
    app = FastAPI(title="Binary motor")
    # Prompt longo em CPU fica muito tempo sem mandar nada; processo morto derruba a conexão na hora, então esperar é seguro.
    client = httpx.AsyncClient(timeout=httpx.Timeout(30, read=float(os.environ.get("BX_MOTOR_READ_TIMEOUT", "3600")), pool=None),
                               limits=httpx.Limits(max_connections=None))
    na_fila: dict[str, float] = {}  # modelo que espera RAM -> desde quando

    def busy_elsewhere(m: Model) -> bool:
        return any(x is not m and (x.inflight > 0 or x.state in ("ligando", "importando")) for x in motor.models)

    async def give_way(m: Model) -> None:
        """Vários pedidos seguidos no mesmo modelo não podem impedir para sempre que outro suba: se alguém espera RAM há
        mais de 20 s, o próximo pedido deste aguarda a vez (o que já está sendo gerado termina normalmente)."""
        limit = time.monotonic() + 900
        while time.monotonic() < limit and any(k != m.id and time.monotonic() - t > 20 for k, t in list(na_fila.items())):
            await asyncio.sleep(0.2)

    async def forward(request: Request, url: str, body: bytes):
        req = client.build_request(request.method, url, content=body,
                                   headers={k: v for k, v in request.headers.items() if k.lower() in ("content-type", "accept")})
        try:
            r = await client.send(req, stream=True)
        except httpx.HTTPError as e:
            return JSONResponse({"error": {"message": f"motor indisponível: {type(e).__name__}: {e}"}}, status_code=502)

        async def body_iter():
            try:
                async for chunk in r.aiter_raw():
                    yield chunk
            finally:
                await r.aclose()

        return StreamingResponse(body_iter(), status_code=r.status_code,
                                 media_type=r.headers.get("content-type", "application/json"))

    vagas: dict[str, asyncio.Semaphore] = {}   # o colibri atende um pedido por vez: a fila fica aqui, onde dá para sair dela
    pedidos: dict[str, asyncio.Event] = {}     # id do pedido -> "quem pediu desistiu"

    async def ou_desiste(coro, saiu: asyncio.Event):
        """Espera `coro`, mas larga na hora se quem pediu desistiu (aí devolve None)."""
        tarefa, aviso = asyncio.ensure_future(coro), asyncio.ensure_future(saiu.wait())
        try:
            await asyncio.wait({tarefa, aviso}, return_when=asyncio.FIRST_COMPLETED)
            if tarefa.done():
                return tarefa.result()
            return None
        finally:
            aviso.cancel()
            if not tarefa.done():
                tarefa.cancel()
                await asyncio.gather(tarefa, return_exceptions=True)

    async def forward_model(request: Request, path: str, body: bytes, m: Model):
        """Como forward, mas conta o pedido como em voo em m enquanto a resposta escorre (o modelo não é despejado no meio).
        A URL é relida de m.port a cada tentativa: se o modelo religar numa porta nova, o retry acerta a atual."""
        rid = request.headers.get("x-bx-pedido", "")
        saiu = pedidos.setdefault(rid, asyncio.Event()) if rid else asyncio.Event()
        vaga = vagas.setdefault(m.id, asyncio.Semaphore(int(os.environ.get("BX_PEDIDOS_POR_MODELO", "1"))))
        tem_vaga = False
        m.inflight += 1

        def fim() -> None:
            m.inflight -= 1
            pedidos.pop(rid, None)
            if tem_vaga:
                vaga.release()
        r = None
        try:
            tem_vaga = bool(await ou_desiste(vaga.acquire(), saiu))
            # O modelo acabou de subir (ou religar): a porta pode recusar/ainda mudar por um instante. Tenta algumas vezes.
            for attempt in range(8):
                if saiu.is_set():
                    break
                if not m.port or m.proc is None or m.proc.poll() is not None:
                    await asyncio.sleep(0.3)
                    continue
                req = client.build_request(request.method, f"http://127.0.0.1:{m.port}/{path}", content=body,
                                           headers={k: v for k, v in request.headers.items() if k.lower() in ("content-type", "accept")})
                try:
                    r = await ou_desiste(client.send(req, stream=True), saiu)
                except (httpx.ConnectError, httpx.RemoteProtocolError):
                    await asyncio.sleep(0.3)
                    continue
                if r is not None and r.status_code >= 500 and attempt < 2:
                    log(f"{m.id}: o motor respondeu {r.status_code}; tentando de novo")
                    await r.aclose()
                    r = None
                    await asyncio.sleep(0.5)
                    continue
                break
        except httpx.HTTPError as e:
            fim()
            return JSONResponse({"error": {"message": f"motor indisponível: {type(e).__name__}: {e}"}}, status_code=502)
        except BaseException:  # cancelado: sem isto o modelo ficaria "ocupado" para sempre e nunca sairia da RAM
            fim()
            raise
        if r is None:
            fim()
            if saiu.is_set():
                return JSONResponse({"error": {"message": "pedido cancelado", "type": "cancelado"}}, status_code=499)
            return JSONResponse({"error": {"message": "motor indisponível: ConnectError"}}, status_code=502)

        async def body_iter():
            partes = r.aiter_raw().__aiter__()
            try:
                while True:
                    try:
                        chunk = await ou_desiste(partes.__anext__(), saiu)
                    except StopAsyncIteration:
                        break
                    if chunk is None:  # desistiu no meio: fecha a conexão com o modelo e libera a vez
                        break
                    yield chunk
            finally:
                fim()  # antes do aclose: se quem pediu desligou, o await abaixo é cancelado
                await r.aclose()

        return StreamingResponse(body_iter(), status_code=r.status_code,
                                 media_type=r.headers.get("content-type", "application/json"))

    async def forward_remoto(request: Request, path: str, body: bytes, x: Remoto):
        """Encaminha para a máquina do modelo. Ela manda sinal de vida a cada 10 s: silêncio de 60 s é queda, não demora."""
        rid = request.headers.get("x-bx-pedido") or os.urandom(8).hex()
        saiu = pedidos.setdefault(rid, asyncio.Event())
        r = None

        async def largar() -> None:
            pedidos.pop(rid, None)
            if r is not None:
                await r.aclose()

        async def proxima(linhas):
            """Próxima linha com conteúdo; None se quem pediu desistiu."""
            while True:
                linha = await ou_desiste(linhas.__anext__(), saiu)
                if linha is None:
                    return None
                d = json.loads(linha or "{}")
                if d:
                    return d
        try:
            for tentativa in range(4):
                req = client.build_request("POST", f"{x.url}/{path}", content=body, timeout=httpx.Timeout(20, read=60, pool=None),
                                           headers={"content-type": "application/json", "x-motor-token": x.token, "x-bx-pedido": rid})
                try:
                    r = await ou_desiste(client.send(req, stream=True), saiu)
                except httpx.ConnectError:
                    if tentativa == 3:
                        raise
                    await asyncio.sleep(1)
                    continue
                if r is not None and r.status_code in (502, 503, 504) and tentativa < 3:  # o gateway da Flux, com a máquina reiniciando
                    await r.aclose()
                    r = None
                    await asyncio.sleep(1)
                    continue
                break
            if r is not None and r.status_code != 200:
                codigo = r.status_code
                await largar()
                return JSONResponse({"error": {"message": f"a máquina do modelo {x.id} respondeu {codigo}", "type": "model_not_ready"}}, status_code=503)
            linhas = r.aiter_lines().__aiter__() if r is not None else None
            cab = await proxima(linhas) if linhas else None
        except (httpx.HTTPError, ValueError, StopAsyncIteration) as e:
            await largar()
            return JSONResponse({"error": {"message": f"a máquina do modelo {x.id} não respondeu ({type(e).__name__})", "type": "model_not_ready"}}, status_code=503)
        except BaseException:
            pedidos.pop(rid, None)
            raise
        if cab is None:
            await largar()
            return JSONResponse({"error": {"message": "pedido cancelado", "type": "cancelado"}}, status_code=499)

        async def corpo():
            try:
                while True:
                    try:
                        d = await proxima(linhas)
                    except StopAsyncIteration:
                        raise RuntimeError("a máquina do modelo caiu no meio da resposta") from None
                    if d is None or "fim" in d:
                        break
                    yield base64.b64decode(d["b"])
            finally:
                await largar()

        return StreamingResponse(corpo(), status_code=cab["s"], media_type=cab["t"])

    @app.post("/motor/cancelar/{rid}")
    async def cancelar(rid: str):
        """Quem pediu desistiu (fechou a conexão). Sem isto o modelo gastaria minutos numa resposta que ninguém vai ler."""
        if rid in pedidos:
            pedidos[rid].set()
        return {"cancelado": rid in pedidos}

    async def _wait_ready(m: Model, timeout: float = 900.0) -> bool:
        """Espera o modelo chegar a 'no ar' com porta (cold-load/religar). False se estourar o tempo ou falhar de vez.
        Se falta RAM porque outro modelo está respondendo, entra na fila e tenta de novo quando ele terminar."""
        deadline = time.monotonic() + timeout
        try:
            return await _wait_loop(m, deadline)
        finally:
            na_fila.pop(m.id, None)

    async def _wait_loop(m: Model, deadline: float) -> bool:
        while time.monotonic() < deadline:
            # Pronto só com processo VIVO: evita a janela em que o religar zera proc/porta (porta velha).
            if m.state == "no ar" and m.port and m.proc is not None and m.proc.poll() is None:
                return True
            if m.state == "falhou":
                return False
            if m.state.startswith("baixando"):  # são minutos ou horas: avisa já, em vez de segurar o cliente em branco
                return False
            if m.state == "falta RAM" and not motor.can_load(m):
                return False
            if m.state in ("falta RAM", "em espera") and m.id not in motor.loading:
                na_fila.setdefault(m.id, time.monotonic())
                idle = any(x is not m and x.state == "no ar" and x.inflight == 0 for x in motor.models)
                if idle or not busy_elsewhere(m):
                    threading.Thread(target=motor.load_on_demand, args=(m,), daemon=True).start()
                    await asyncio.sleep(1)
            await asyncio.sleep(0.2)
        return False

    @app.get("/api/version")
    def version():
        return {"version": "binary-motor"}

    @app.get("/motor/status")
    def status():
        return motor.status()

    @app.get("/api/tags")
    async def tags():
        out = [{"name": n, "model": n} for m in [*motor.remotos.values(), *motor.models] if m.state == "no ar" for n in sorted(m.names())]
        try:
            r = await client.get(f"{motor.ollama_url}/api/tags", timeout=10)
            out += r.json().get("models", [])
        except (httpx.HTTPError, ValueError):
            pass
        return {"models": out}

    @app.post("/api/pull")
    async def pull(request: Request):
        body = await request.body()
        try:
            name = json.loads(body or b"{}").get("model") or json.loads(body or b"{}").get("name") or ""
        except ValueError:
            return JSONResponse({"error": "json inválido"}, status_code=400)
        if (longe := motor.remoto(name)) is not None:
            return {"status": "success" if longe.state == "no ar" else f"{longe.state} {longe.detail}".strip()}
        m = motor.find(name)
        if m is None:
            return await forward(request, f"{motor.ollama_url}/api/pull", body)
        if m.state in ("pendente", "falhou", "falta RAM", "baixado"):
            threading.Thread(target=motor.prepare, args=(m,), daemon=True).start()
        return {"status": "success" if m.state == "no ar" else f"{m.state} {m.detail}".strip()}

    @app.post("/motor/reload")
    def reload():
        motor.ler_remotos()
        threading.Thread(target=motor.olhar_remotos, daemon=True).start()
        new = motor.sync_registry()
        for m in new:
            threading.Thread(target=motor.prepare, args=(m,), daemon=True).start()
        return {"added": [m.id for m in new]}

    @app.get("/v1/models")
    async def v1_models():
        data = [{"id": m.id, "object": "model", "owned_by": "binary"} for m in [*motor.remotos.values(), *motor.models] if m.state == "no ar"]
        try:
            r = await client.get(f"{motor.ollama_url}/v1/models", timeout=10)
            data += r.json().get("data", [])
        except (httpx.HTTPError, ValueError):
            pass
        return {"object": "list", "data": data}

    @app.api_route("/v1/{path:path}", methods=["POST"])
    async def v1(path: str, request: Request):
        body = await request.body()
        try:
            payload = json.loads(body or b"{}")
        except ValueError:
            return JSONResponse({"error": {"message": "json inválido"}}, status_code=400)
        longe = motor.remoto(str(payload.get("model", "")))
        if longe is not None:
            payload["model"] = longe.id
            return await forward_remoto(request, f"v1/{path}", json.dumps(payload).encode(), longe)
        m = motor.find(str(payload.get("model", "")))
        if m is None:
            return await forward(request, f"{motor.ollama_url}/v1/{path}", body)
        await give_way(m)
        motor.touch(m)  # LRU: este foi o último modelo pedido
        # Modelo fora da RAM (cold-load) ou caído: em vez de devolver 503 na hora e deixar o cliente repetir,
        # dispara o carregamento e SEGURA o pedido até o modelo subir (os pesados 30B/35B demoram). Só devolve
        # 503 se estourar o tempo de espera ou se não houver como subir (falhou de vez / falta RAM sem despejo).
        if motor.dead(m):
            threading.Thread(target=motor.revive, args=(m,), daemon=True).start()
        elif (m.state != "no ar" or not m.port) and motor.can_load(m):
            threading.Thread(target=motor.load_on_demand, args=(m,), daemon=True).start()
        if motor.dead(m) or m.state != "no ar" or not m.port:
            ready = await _wait_ready(m)
            if not ready:
                reason = f"{m.state} {m.detail}".strip()
                terminal = m.state in ("falhou", "falta RAM")  # não vai subir sozinho agora
                return JSONResponse({"error": {"message": f"modelo {m.id} {'não está pronto' if terminal else 'ainda está subindo'} ({reason}); tente de novo em instantes",
                                               "type": "model_not_ready" if terminal else "model_loading"}}, status_code=503)
        payload["model"] = m.id
        return await forward_model(request, f"v1/{path}", json.dumps(payload).encode(), m)

    @app.api_route("/{path:path}", methods=["GET", "POST", "DELETE", "HEAD"])
    async def rest(path: str, request: Request):
        if request.method == "HEAD" and path == "":
            return Response(status_code=200)
        return await forward(request, f"{motor.ollama_url}/{path}", await request.body())

    return app


def main() -> None:
    import uvicorn

    data = Path(os.environ.get("BX_DATA_DIR", "/appdata"))
    cfg = json.loads((HERE / "models.json").read_text())
    motor = Motor(data, cfg, ollama_url=os.environ.get("BX_OLLAMA_UPSTREAM", "http://127.0.0.1:11435"))
    if os.environ.get("BX_SKIP_PULL") != "1":
        threading.Thread(target=motor.run, daemon=True).start()
    try:
        uvicorn.run(create_app(motor), host="127.0.0.1", port=int(os.environ.get("BX_MOTOR_PORT", "11434")),
                    log_level="warning")
    finally:
        motor.stop()


if __name__ == "__main__":
    main()
