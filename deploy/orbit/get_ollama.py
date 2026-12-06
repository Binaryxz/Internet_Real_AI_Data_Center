"""Baixa o Ollama (só a parte de CPU) para uma pasta, sem precisar de root.

Uso: python get_ollama.py DESTINO
O pacote oficial é .tar.zst com bibliotecas de GPU; só bin/ e as libs de CPU são extraídas.
"""
import sys
import tarfile
import urllib.request
from pathlib import Path

import zstandard

VERSION = "0.40.21"
URL = f"https://github.com/ollama/ollama/releases/download/v{VERSION}/ollama-linux-amd64.tar.zst"
SKIP = ("cuda", "rocm", "vulkan", "mlx")


def keep(name: str) -> bool:
    parts = Path(name.lstrip("./")).parts
    if not parts or parts[0] not in ("bin", "lib"):
        return False
    return not any(p.startswith(SKIP) for p in parts[2:3])


def main(dest: str) -> None:
    dest_p = Path(dest)
    binary = dest_p / "bin" / "ollama"
    if binary.exists() and (dest_p / "VERSION").read_text().strip() == VERSION if (dest_p / "VERSION").exists() else False:
        print(f"ollama {VERSION} já instalado em {dest_p}")
        return
    dest_p.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(URL, timeout=120) as resp:
        reader = zstandard.ZstdDecompressor().stream_reader(resp)
        with tarfile.open(fileobj=reader, mode="r|") as tar:
            for m in tar:
                if keep(m.name) and (m.isfile() or m.issym() or m.isdir()):
                    tar.extract(m, dest_p, filter="data")
    binary.chmod(0o755)
    (dest_p / "VERSION").write_text(VERSION)
    print(f"ollama {VERSION} instalado em {dest_p}")


if __name__ == "__main__":
    main(sys.argv[1])
