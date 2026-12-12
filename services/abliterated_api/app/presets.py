"""Presets prontos: um prompt de sistema + uma base de conhecimento (RAG) que a conta instala com um clique.

Os presets são arquivos no repositório (presets/<slug>/), não dependem de banco e são iguais para todos.
Instalar copia o conteúdo para a conta (cria o prompt e a base com os arquivos), e a partir daí é dela:
pode editar, acrescentar arquivos ou apagar. Nada aqui muda a regra de não guardar pedidos e respostas.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from .workspace import CollectionIn, FileIn, PromptIn, Workspace

PRESETS_DIR = Path(__file__).resolve().parent.parent / "presets"

# slug → metadados. O conteúdo (prompt e docs) vem dos arquivos em presets/<dir>/.
CATALOG = [
    {"slug": "pentester", "dir": "pentester",
     "name": "Pentester / Red Team",
     "summary": "Assistente de testes de intrusão autorizados, com base de conhecimento de metodologia (PTES), "
                "OWASP Top 10, MITRE ATT&CK e comandos das ferramentas padrão.",
     "prompt_name": "Pentester", "collection_name": "Segurança · referência",
     "variables": ["empresa"],
     "note": "Para uso autorizado: pentest contratado, red team, pesquisa e estudo. Pressupõe autorização por "
             "escrito para os alvos testados."},
]
BY_SLUG = {p["slug"]: p for p in CATALOG}


class InstallIn(BaseModel):
    empresa: str = Field(default="", max_length=120)  # valor opcional para a variável {{empresa}}


def _read(slug: str) -> tuple[str, list[tuple[str, str]]]:
    """Devolve (texto do prompt de sistema, [(nome do arquivo, texto)]) lidos do disco."""
    p = BY_SLUG.get(slug)
    if p is None:
        raise HTTPException(404, {"code": "preset_not_found"})
    base = PRESETS_DIR / p["dir"]
    system = (base / "system.md").read_text(encoding="utf-8")
    docs = [(f.name, f.read_text(encoding="utf-8")) for f in sorted(base.glob("*.md")) if f.name != "system.md"]
    return system, docs


def install(ws: Workspace, owner: str, slug: str) -> dict:
    meta = BY_SLUG.get(slug)
    if meta is None:
        raise HTTPException(404, {"code": "preset_not_found"})
    system, docs = _read(slug)
    col = ws.create_collection(owner, CollectionIn(name=meta["collection_name"],
                                                   description=f"Base do preset {meta['name']}."))
    for name, text in docs:
        ws.add_file(owner, col["id"], FileIn(filename=name, text=text))
    prompt = ws.create_prompt(owner, PromptIn(name=meta["prompt_name"], content=system,
                                              description=meta["summary"], collection_ids=[col["id"]]))
    return {"preset": slug, "prompt": prompt, "collection_id": col["id"], "files": len(docs)}


def catalog() -> list[dict]:
    out = []
    for p in CATALOG:
        system, docs = _read(p["slug"])
        out.append({"slug": p["slug"], "name": p["name"], "summary": p["summary"], "note": p["note"],
                    "variables": p["variables"], "files": [n for n, _ in docs],
                    "prompt_name": p["prompt_name"], "collection_name": p["collection_name"]})
    return out


def mount(app: FastAPI, ws: Workspace, *, require_key, owner_of, current_user, csrf) -> None:

    @app.get("/v1/presets")
    def v1_presets(key: dict = Depends(require_key)):
        return {"object": "list", "data": catalog()}

    @app.post("/v1/presets/{slug}/install")
    def v1_install(slug: str, key: dict = Depends(require_key)):
        return install(ws, owner_of(key), slug)

    @app.get("/account/presets")
    def a_presets(user: dict = Depends(current_user)):
        return catalog()

    @app.post("/account/presets/{slug}/install", dependencies=[Depends(csrf)])
    def a_install(slug: str, user: dict = Depends(current_user)):
        return install(ws, user["id"], slug)
