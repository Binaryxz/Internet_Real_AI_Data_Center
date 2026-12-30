"""Uma porta só para a plataforma (o plano do Orbit tem uma porta pública).

O Binary AI OS é a plataforma principal; o Abliterated é um módulo debaixo dele.

- /                         → console do Binary AI OS
- /os/*, /ui/*              → Binary AI OS (API e arquivos do console)
- /ai/*, /hooks/*           → IAs criadas no Polímata (API pública, docs, status, webhooks dos canais)
- /console                  → mesmo que / (endereço antigo)
- /abliterated              → site e console do cliente do Abliterated
- /backup/*                 → cópia de segurança (só o repositório privado de backup; ver backup.py)
- /v1, /account, /admin, /public, /static, /health, /messages …
                            → API do Abliterated (caminhos que os SDKs já usam)
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "services" / "abliterated_api", ROOT / "deploy" / "orbit"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

OS_PREFIXES = ("/os/", "/ui/", "/ai/", "/hooks/")
OS_INDEX = ("/", "/console", "/console/")
ABLIT_INDEX = ("/abliterated", "/abliterated/")
# Telas e scripts: o navegador sempre confere com o servidor (ETag → 304 barato),
# senão ele guarda a versão antiga por horas depois de cada publicação.
REVALIDATE = ("/ui/", "/static/")


def _revalidating(send):
    async def wrapped(message):
        if message["type"] == "http.response.start":
            headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
            message = dict(message, headers=headers + [(b"cache-control", b"no-cache")])
        await send(message)
    return wrapped


def create_app():
    from app.main import create_app as api_factory
    from binary_ai_os.api import create_app as os_factory

    import backup

    dados = Path(os.environ.get("ABLIT_DATA_DIR") or ROOT / ".data" / "api").parent
    os_app, api_app, bk_app, porteiro = os_factory(), api_factory(), backup.criar(dados), backup.Porteiro(dados)

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":  # só o OS tem rotina de encerramento
            return await os_app(scope, receive, send)
        path = scope.get("path", "")
        if path.startswith("/backup/"):
            return await bk_app(scope, receive, send)
        if porteiro.fechado(scope):
            return await porteiro.responder(send)
        if scope["type"] == "http" and (path in OS_INDEX or path in ABLIT_INDEX or path.startswith(REVALIDATE)):
            send = _revalidating(send)
        if path in OS_INDEX:
            return await os_app(dict(scope, path="/", raw_path=b"/"), receive, send)
        if path.startswith(OS_PREFIXES) or path in ("/os", "/ui"):
            return await os_app(scope, receive, send)
        if path in ABLIT_INDEX:
            return await api_app(dict(scope, path="/", raw_path=b"/"), receive, send)
        return await api_app(scope, receive, send)

    return app
