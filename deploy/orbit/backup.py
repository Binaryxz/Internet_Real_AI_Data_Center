"""Cópia de segurança dos dados (contas, saldos, chaves, configurações, dados do Polímata) para fora do nó.

Quando a Flux muda o app de nó o volume vem vazio. Um repositório PRIVADO no GitHub (modelo em deploy/backup/) chama
estas rotas a cada hora: baixa a cópia já criptografada e, se o volume for novo, devolve a última.

Só existe um segredo, que mora naquele repositório. Aqui (público) ficam a chave pública que lacra a cópia e o sha256
do token de acesso (backup.json): com eles não se abre nem se pede nada.

  python backup.py preparar /appdata   (start.sh) aplica uma restauração recebida e marca se o volume é novo
  python backup.py nova-chave          gera o segredo e o backup.json
"""

import base64
import hashlib
import hmac
import io
import json
import os
import secrets
import shutil
import sqlite3
import sys
import tarfile
import tempfile
import threading
import time
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIA = b"BXBK1"
CONFIG = Path(__file__).resolve().parent / "backup.json"
RAIZES = ("api", "os")
FORA_DIRS = {"node_modules", ".venv", "venv", "envs", "__pycache__", ".git", ".cache"}
MAX_ARQUIVO = 20 << 20
MAX_TOTAL = 90 << 20
# volume novo: segundos sem aceitar escrita, esperando a restauração (BX_ESPERA_COPIA em minutos; 0 = instalação nova)
ESPERA = float(os.environ.get("BX_ESPERA_COPIA", "120")) * 60
MAX_ENVIO = 200 << 20


# ---------------------------------------------------------------- criptografia (X25519 + AES-256-GCM)
def _chave(segredo: bytes, efemera: bytes, destino: bytes) -> bytes:
    return HKDF(hashes.SHA256(), 32, salt=efemera + destino, info=b"binary-backup").derive(segredo)


def lacrar(publica: bytes, dado: bytes) -> bytes:
    e = X25519PrivateKey.generate()
    pub, nonce = e.public_key().public_bytes_raw(), secrets.token_bytes(12)
    k = _chave(e.exchange(X25519PublicKey.from_public_bytes(publica)), pub, publica)
    return MAGIA + pub + nonce + AESGCM(k).encrypt(nonce, dado, MAGIA)


def abrir(privada: X25519PrivateKey, lacrado: bytes) -> bytes:
    if not lacrado.startswith(MAGIA):
        raise ValueError("não é uma cópia da Binary")
    pub, nonce, resto = lacrado[5:37], lacrado[37:49], lacrado[49:]
    k = _chave(privada.exchange(X25519PublicKey.from_public_bytes(pub)), pub, privada.public_key().public_bytes_raw())
    return AESGCM(k).decrypt(nonce, resto, MAGIA)


def do_segredo(segredo: str) -> tuple[X25519PrivateKey, str]:
    """O segredo único vira a chave que abre a cópia e o token que autentica nas rotas."""
    b = base64.urlsafe_b64decode(segredo.strip())
    token = hmac.new(b, b"binary-backup-token", hashlib.sha256).hexdigest()
    return X25519PrivateKey.from_private_bytes(hmac.new(b, b"binary-backup-lacre", hashlib.sha256).digest()), token


# ---------------------------------------------------------------- montar a cópia
def _sqlite(p: Path) -> bytes:
    """Foto consistente do banco com o site no ar. O texto das tarefas longas fica de fora: prometemos que apagar apaga."""
    with tempfile.TemporaryDirectory() as d:
        alvo = Path(d) / "x.db"
        a, b = sqlite3.connect(str(p), timeout=30), sqlite3.connect(str(alvo))
        try:
            a.backup(b)
            tem = {r[0] for r in b.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for t in {"tarefas", "tarefa_eventos"} & tem:
                b.execute(f"DELETE FROM {t}")
            b.commit()
            b.execute("VACUUM")
        finally:
            a.close()
            b.close()
        return alvo.read_bytes()


def montar(data: Path) -> tuple[bytes, dict]:
    achados = []
    for raiz in RAIZES:
        for pasta, dirs, nomes in os.walk(data / raiz):
            dirs[:] = [d for d in dirs if d not in FORA_DIRS and not (Path(pasta) / d).is_symlink()]
            for n in nomes:
                p = Path(pasta) / n
                if p.is_symlink() or not p.is_file() or n.endswith(("-wal", "-shm", "-journal", ".tmp")):
                    continue
                achados.append((raiz != "api", p.stat().st_size, p))
    buf, total, fora, quantos = io.BytesIO(), 0, [], 0
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for _, _, p in sorted(achados, key=lambda x: (x[0], x[1])):  # o banco das contas primeiro, depois os menores
            nome = p.relative_to(data).as_posix()
            try:
                with p.open("rb") as f:
                    banco = f.read(16) == b"SQLite format 3\0"
                if not banco and (p.stat().st_size > MAX_ARQUIVO or total + p.stat().st_size > MAX_TOTAL):
                    fora.append(nome)
                    continue
                dado = _sqlite(p) if banco else p.read_bytes()
                modo = p.stat().st_mode & 0o777
            except FileNotFoundError:  # apagado neste instante
                continue
            info = tarfile.TarInfo(nome)
            info.size, info.mode, info.mtime = len(dado), modo, int(time.time())
            tar.addfile(info, io.BytesIO(dado))
            total, quantos = total + len(dado), quantos + 1
    return buf.getvalue(), {"arquivos": quantos, "bytes": total, "fora": fora[:50], "fora_total": len(fora)}


# ---------------------------------------------------------------- volume e restauração
def ler_marca(data: Path) -> dict:
    try:
        return json.loads((data / ".volume.json").read_text())
    except (OSError, ValueError):
        return {}


def gravar_marca(data: Path, m: dict) -> None:
    t = data / ".volume.json.tmp"
    t.write_text(json.dumps(m))
    t.replace(data / ".volume.json")


def pendente(m: dict) -> bool:
    return bool(m.get("novo") and not m.get("restaurado") and not m.get("liberado"))


def desempacotar(dado: bytes, destino: Path) -> int:
    n = 0
    with tarfile.open(fileobj=io.BytesIO(dado), mode="r:gz") as tar:
        for i in tar:
            if not i.isfile() or i.name.split("/")[0] not in RAIZES:
                raise ValueError(f"arquivo inesperado na cópia: {i.name[:80]}")
            tar.extract(i, destino, filter="data")
            n += 1
    if not (destino / "api" / "ablit.db").exists():
        raise ValueError("a cópia não tem o banco das contas")
    c = sqlite3.connect(str(destino / "api" / "ablit.db"))
    try:
        if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("o banco da cópia está corrompido")
    finally:
        c.close()
    return n


def preparar(data: Path) -> dict:
    """Antes de o site abrir os bancos: aplica a restauração que chegou; no primeiro boot, anota se o volume é novo."""
    m = ler_marca(data)
    if not m:
        m = {"id": secrets.token_hex(8), "novo": not (data / "api" / "ablit.db").exists(), "criado": time.time()}
        gravar_marca(data, m)
    vindo = data / ".restaurar"
    if vindo.is_dir():
        antes = data / f".antes-{int(time.time())}"
        for p in sorted(vindo.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(vindo)
            alvo = data / rel
            alvo.parent.mkdir(parents=True, exist_ok=True)
            for velho in (alvo, *(alvo.with_name(alvo.name + s) for s in ("-wal", "-shm", "-journal"))):
                if velho.exists():
                    guarda = antes / velho.relative_to(data)
                    guarda.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(velho), str(guarda))
            shutil.move(str(p), str(alvo))
        shutil.rmtree(vindo)
        m["restaurado"] = time.time()
        gravar_marca(data, m)
        print("cópia de segurança restaurada", flush=True)
    return m


# ---------------------------------------------------------------- rotas (/backup/*)
def criar(data: Path, config: dict | None = None, reiniciar=None):
    from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response

    cfg = config if config is not None else (json.loads(CONFIG.read_text()) if CONFIG.exists() else {})
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    minha = X25519PrivateKey.generate()  # só desta execução: a cópia volta lacrada para ela
    trava = threading.Lock()
    reiniciar = reiniciar or (lambda: threading.Timer(1.0, os._exit, (1,)).start())  # o Orbit sobe de novo pelo start.sh

    def quem(x_backup_token: str = Header(default="")) -> None:
        if not cfg or not hmac.compare_digest(hashlib.sha256(x_backup_token.encode()).hexdigest(), cfg["token_sha256"]):
            raise HTTPException(401, {"code": "unauthorized"})

    def situacao() -> dict:
        m = ler_marca(data)
        return {"volume": m.get("id"), "pendente": pendente(m), "restaurado": m.get("restaurado"),
                "criado": m.get("criado"), "chave": base64.b64encode(minha.public_key().public_bytes_raw()).decode()}

    @app.get("/backup/status", dependencies=[Depends(quem)])
    def status():
        return situacao()

    @app.get("/backup/dados", dependencies=[Depends(quem)])
    def dados():
        if pendente(ler_marca(data)):  # nunca trocar uma cópia boa por um disco vazio
            raise HTTPException(409, {"code": "volume_novo"})
        with trava:
            tar, resumo = montar(data)
        return Response(lacrar(base64.b64decode(cfg["publica"]), tar), media_type="application/octet-stream",
                        headers={"x-backup-resumo": json.dumps(resumo)[:4000]})

    @app.post("/backup/liberar", dependencies=[Depends(quem)])
    def liberar():
        m = ler_marca(data)
        m["liberado"] = time.time()
        gravar_marca(data, m)
        return situacao()

    @app.post("/backup/restaurar", dependencies=[Depends(quem)])
    async def restaurar(request: Request, parte: int = 0, partes: int = 1, forcar: bool = False):
        """O arquivo vem em pedaços (o gateway pode recusar envio grande). O último pedaço confere tudo e reinicia o site."""
        if not (forcar or pendente(ler_marca(data))):
            raise HTTPException(409, {"code": "volume_em_uso", "message": "o servidor já tem dados; use forcar"})
        tmp = data / ".restaurar.envio"
        if parte == 0:
            tmp.write_bytes(b"")
        if not tmp.exists() or tmp.stat().st_size > MAX_ENVIO:
            raise HTTPException(409, {"code": "envio_perdido"})
        with tmp.open("ab") as f:
            f.write(await request.body())
        if parte + 1 < partes:
            return {"recebido": parte + 1}
        obra = data / ".restaurar.obra"
        shutil.rmtree(obra, ignore_errors=True)
        obra.mkdir()
        try:
            n = desempacotar(abrir(minha, tmp.read_bytes()), obra)
        except Exception as e:  # noqa: BLE001 — cópia ruim não toca em nada do que está no ar
            shutil.rmtree(obra, ignore_errors=True)
            raise HTTPException(422, {"code": "copia_invalida", "message": f"{type(e).__name__}: {e}"[:300]}) from e
        finally:
            tmp.unlink(missing_ok=True)
        shutil.rmtree(data / ".restaurar", ignore_errors=True)
        obra.rename(data / ".restaurar")
        reiniciar()
        return {"arquivos": n, "reiniciando": True}

    return app


class Porteiro:
    """Volume novo: até a cópia voltar (no máximo ESPERA), o site abre mas não aceita escrita. Senão uma conta criada
    nesse meio-tempo sumiria na restauração, e o cliente antigo leria "senha incorreta"."""

    def __init__(self, data: Path):
        self.data, self.lido, self.marca = data, 0.0, {}

    def fechado(self, scope) -> bool:
        if scope["type"] != "http" or scope["method"] in ("GET", "HEAD", "OPTIONS"):
            return False
        if time.monotonic() - self.lido > 5 or not self.marca:
            self.lido, self.marca = time.monotonic(), ler_marca(self.data)
        return pendente(self.marca) and time.time() - self.marca.get("criado", 0) < ESPERA

    @staticmethod
    async def responder(send) -> None:
        corpo = json.dumps({"detail": {"code": "restaurando_dados", "message": "O servidor mudou de máquina e está restaurando os "
                                       "dados. Tente de novo em alguns minutos."}}, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": 503,
                    "headers": [(b"content-type", b"application/json"), (b"retry-after", b"300")]})
        await send({"type": "http.response.body", "body": corpo})


def nova_chave() -> tuple[str, dict]:
    segredo = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    priv, token = do_segredo(segredo)
    return segredo, {"publica": base64.b64encode(priv.public_key().public_bytes_raw()).decode(),
                     "token_sha256": hashlib.sha256(token.encode()).hexdigest()}


if __name__ == "__main__":
    if sys.argv[1:2] == ["preparar"]:
        preparar(Path(sys.argv[2]))
    elif sys.argv[1:2] == ["nova-chave"]:  # segredo no arquivo indicado (0600), nunca na tela
        s, c = nova_chave()
        fd = os.open(sys.argv[2], os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.write(fd, s.encode())
        os.close(fd)
        CONFIG.write_text(json.dumps(c, indent=2) + "\n")
    else:
        sys.exit("uso: backup.py preparar <dados> | nova-chave <arquivo>")
