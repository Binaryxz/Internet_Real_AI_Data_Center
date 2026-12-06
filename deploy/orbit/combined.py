"""Uma porta só para as duas plataformas (o plano Starter do Orbit tem uma porta pública).

- /console        → console do Binary AI OS (index)
- /os/*, /ui/*    → Binary AI OS (API e arquivos do console)
- todo o resto    → Binary AI OS · Abliterated (site, console do cliente, painel, /v1)
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT, ROOT / "services" / "abliterated_api"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

OS_PREFIXES = ("/os/", "/ui/")


def create_app():
    from app.main import create_app as api_factory
    from binary_ai_os.api import create_app as os_factory

    os_app, api_app = os_factory(), api_factory()

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":  # só o OS tem rotina de encerramento
            return await os_app(scope, receive, send)
        path = scope.get("path", "")
        if path in ("/console", "/console/"):
            return await os_app(dict(scope, path="/", raw_path=b"/"), receive, send)
        if path.startswith(OS_PREFIXES) or path in ("/os", "/ui"):
            return await os_app(scope, receive, send)
        return await api_app(scope, receive, send)

    return app
