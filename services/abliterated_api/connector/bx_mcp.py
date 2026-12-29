#!/usr/bin/env python3
"""Conector MCP da Binary AI OS · Abliterated para o Claude (transporte stdio).

Para quem usa o Claude Desktop ou o Claude Code (stdio). Quem usa um conector remoto
(claude.ai) pode apontar direto para https://SEU_HOST/mcp e pular este arquivo.

É um proxy fino: lê o JSON-RPC do Claude pela entrada padrão, repassa para o nosso /mcp
com a sua chave bx_ no cabeçalho, e devolve a resposta. Toda a lógica das ferramentas
mora no servidor (uma fonte da verdade só). Só usa a biblioteca padrão do Python 3.

Configurar (Claude Desktop → Configurações → Desenvolvedor → Editar config):

  {
    "mcpServers": {
      "binary-abliterated": {
        "command": "python3",
        "args": ["/caminho/para/bx_mcp.py"],
        "env": { "BINARY_API_KEY": "bx_suachave" }
      }
    }
  }

BINARY_API_BASE é opcional (padrão: o host de produção).
"""
import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("BINARY_API_BASE", "https://binaryplat.app.runonflux.io").rstrip("/")
KEY = os.environ.get("BINARY_API_KEY", "")
URL = BASE + "/mcp"
TIMEOUT = 300  # sem nenhum byte; o que passa de 45 s vira tarefa no servidor (ver_tarefa)


def _rid(line: str):
    try:
        return json.loads(line).get("id")
    except Exception:
        return None


def _error(line: str, message: str) -> str:
    return json.dumps({"jsonrpc": "2.0", "id": _rid(line), "error": {"code": -32000, "message": message}})


def forward(line: str) -> str | None:
    req = urllib.request.Request(
        URL, data=line.encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read().decode("utf-8")
            if "text/event-stream" in (r.headers.get("Content-Type") or ""):
                # chamada demorada: vêm comentários ": keepalive" e, no fim, a resposta num "data:"; o Claude espera só o JSON
                body = "\n".join(x[5:].strip() for x in body.splitlines() if x.startswith("data:"))
            return body if body.strip() else None  # 202 (notificação) não tem corpo
    except urllib.error.HTTPError as e:
        return _error(line, "chave inválida: confira BINARY_API_KEY" if e.code == 401 else f"HTTP {e.code}")
    except Exception as e:  # rede, timeout, etc.
        return _error(line, f"falha ao falar com {URL}: {e}")


def main() -> None:
    if not KEY:
        sys.stderr.write("Binary MCP: defina BINARY_API_KEY com sua chave bx_.\n")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        out = forward(line)
        if out is not None:
            sys.stdout.write(out + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
