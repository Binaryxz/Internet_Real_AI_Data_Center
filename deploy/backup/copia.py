"""Roda no GitHub Actions do repositório PRIVADO: guarda a cópia do servidor e devolve quando o disco vem vazio.

Segredo: BACKUP_SEGREDO. As cópias são anexos da release "copias", sempre criptografados.
"""
import base64
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import backup as bk

URL = os.environ.get("BACKUP_URL", "https://binaryplat.app.runonflux.io").rstrip("/")
PEDACO = 4 << 20
HORAS, DIAS = 48, 14
PRIV, TOKEN = bk.do_segredo(os.environ["BACKUP_SEGREDO"])


def http(metodo, rota, corpo=None, tentativas=8):
    """O site pode estar reiniciando: insiste por alguns minutos antes de avisar que falhou."""
    for i in range(tentativas):
        try:
            r = urllib.request.Request(URL + rota, data=corpo, method=metodo,
                                       headers={"x-backup-token": TOKEN, "content-type": "application/octet-stream",
                                                "user-agent": "binary-backup"})
            with urllib.request.urlopen(r, timeout=180) as resp:
                return resp.read(), resp.headers
        except urllib.error.HTTPError as e:
            if e.code < 500:
                raise SystemExit(f"{rota}: HTTP {e.code} {e.read()[:300].decode(errors='replace')}") from e
            erro = f"HTTP {e.code}"
        except OSError as e:
            erro = str(e)
        print(f"{rota}: {erro}; tentativa {i + 1} de {tentativas}")
        time.sleep(float(os.environ.get("BACKUP_PAUSA", "30")))
    raise SystemExit("o site não respondeu: confira o app na Flux")


def gh(*args):
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def copias():
    try:
        return sorted(a["name"] for a in json.loads(gh("release", "view", "copias", "--json", "assets"))["assets"] if a["name"].startswith("dados-"))
    except subprocess.CalledProcessError:
        gh("release", "create", "copias", "--title", "Cópias de segurança", "--notes", "Criptografadas. Não apague.")
        return []


def velhas(nomes):
    """Ficam as últimas 48 e a primeira de cada um dos últimos 14 dias."""
    por_dia = {}
    for n in nomes:
        por_dia.setdefault(n[6:14], n)
    ficam = set(nomes[-HORAS:]) | {por_dia[d] for d in sorted(por_dia)[-DIAS:]}
    return [n for n in nomes if n not in ficam]


def restaurar(nome, forcar=False):
    with tempfile.TemporaryDirectory() as d:
        gh("release", "download", "copias", "--pattern", nome, "--dir", d)
        aberto = bk.abrir(PRIV, (Path(d) / nome).read_bytes())
    st = json.loads(http("GET", "/backup/status")[0])
    env = bk.lacrar(base64.b64decode(st["chave"]), aberto)
    antes, partes = st["restaurado"], -(-len(env) // PEDACO)
    for i in range(partes):
        r, _ = http("POST", f"/backup/restaurar?parte={i}&partes={partes}&forcar={int(forcar)}", env[i * PEDACO:(i + 1) * PEDACO], 1)
    print(f"{nome}: enviada, {json.loads(r)['arquivos']} arquivos; o site está reiniciando")
    for _ in range(40):
        time.sleep(float(os.environ.get("BACKUP_PAUSA", "10")))
        if json.loads(http("GET", "/backup/status")[0])["restaurado"] not in (None, antes):
            print("dados restaurados")
            return
    raise SystemExit("enviei a cópia, mas o servidor não confirmou a restauração")


def main():
    nomes, pedido = copias(), os.environ.get("RESTAURAR", "").strip()
    if pedido:
        if pedido != "ultima" and pedido not in nomes:
            raise SystemExit("cópia não encontrada. Existem: " + ", ".join(nomes[-20:]))
        return restaurar(nomes[-1] if pedido == "ultima" else pedido, forcar=True)
    st = json.loads(http("GET", "/backup/status")[0])
    if st["pendente"]:
        if nomes:
            print("::warning::o servidor mudou de máquina e veio vazio; restaurando")
            return restaurar(nomes[-1])
        print("servidor novo e nenhuma cópia ainda: liberando")
        http("POST", "/backup/liberar", b"")
    dado, cab = http("GET", "/backup/dados")
    with tempfile.TemporaryDirectory() as d:
        n = bk.desempacotar(bk.abrir(PRIV, dado), Path(d) / "x")  # só guarda o que abre e está íntegro
        nome = f"dados-{dt.datetime.now(dt.timezone.utc):%Y%m%d-%H%M%S}.bin"
        (Path(d) / nome).write_bytes(dado)
        gh("release", "upload", "copias", str(Path(d) / nome))
    print(f"{nome}: {n} arquivos, {len(dado) / 1e6:.2f} MB. Resumo: {cab.get('x-backup-resumo')}")
    for v in velhas([*nomes, nome]):
        gh("release", "delete-asset", "copias", v, "--yes")


if __name__ == "__main__":
    sys.exit(main())
