"""API do Binary AI OS (FastAPI). Toda chamada autenticada com RBAC e registrada no audit log."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import NAME, __version__, catalog
from .artifacts import ArtifactStore
from .caio import Idea, Orchestrator, TransitionError
from .crypto import KeyRing, Signer, canonical_json
from .evidence import Cost, EvidenceBundle
from .forja import ForjaClient, LocalForjaStub
from .registry import Registry
from .store import Store

ROLE_RANK = {"viewer": 0, "operator": 1, "admin": 2}
MAX_UPLOAD = 50 * 1024 * 1024
REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = Path(__file__).resolve().parent / "ui"


@dataclass
class Principal:
    name: str
    role: str


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("BAIOS_DATA_DIR", "data")))
    roles_dir: Path = REPO_ROOT / "roles"
    blueprints_dir: Path = REPO_ROOT / "blueprints"
    # "nome:papel:chave,nome:papel:chave"
    api_keys: str = field(default_factory=lambda: os.environ.get("BAIOS_API_KEYS", ""))
    # "nome=pubkey_b64,..." — assinantes extras (agentes) aceitos em EvidenceBundles
    trusted_signers: str = field(default_factory=lambda: os.environ.get("BAIOS_TRUSTED_SIGNERS", ""))


def parse_api_keys(spec: str) -> dict[str, Principal]:
    keys: dict[str, Principal] = {}
    for item in filter(None, (s.strip() for s in spec.split(","))):
        name, role, key = item.split(":", 2)
        if role not in ROLE_RANK:
            raise ValueError(f"papel inválido em BAIOS_API_KEYS: {role}")
        if len(key) < 16:
            raise ValueError(f"chave de '{name}' curta demais (mín. 16)")
        keys[hashlib.sha256(key.encode()).hexdigest()] = Principal(name, role)
    return keys


class DecisionIn(BaseModel):
    approval_id: str | None = None
    reason: str = ""


class KillIn(BaseModel):
    reason: str = "kill switch"


class ForkIn(BaseModel):
    pipeline_id: str


def create_app(settings: Settings | None = None, forja: ForjaClient | None = None) -> FastAPI:
    s = settings or Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    store = Store(s.data_dir / "os.sqlite3")
    artifacts = ArtifactStore(s.data_dir / "artifacts")
    os_signer = Signer.load_or_create("os", s.data_dir / "keys")
    keyring = KeyRing()
    keyring.trust_signer(os_signer)
    for item in filter(None, (x.strip() for x in s.trusted_signers.split(","))):
        name, pub = item.split("=", 1)
        keyring.trust(name, pub)
    registry = Registry(s.roles_dir, s.blueprints_dir)
    if registry.problems:
        raise RuntimeError("registro inválido: " + "; ".join(registry.problems))
    orch = Orchestrator(store, artifacts, keyring, blueprint_exists=lambda n: n in registry.blueprints)
    api_keys = parse_api_keys(s.api_keys)
    forja = forja or LocalForjaStub()

    app = FastAPI(title=NAME, version=__version__)
    app.state.orchestrator = orch
    app.state.registry = registry
    app.state.os_signer = os_signer
    app.state.artifacts = artifacts
    app.state.store = store
    app.state.forja = forja

    def lookup(key: str | None) -> Principal | None:
        if not key:
            return None
        digest = hashlib.sha256(key.encode()).hexdigest()
        for known, principal in api_keys.items():
            if hmac.compare_digest(known, digest):
                return principal
        return None

    def require(min_role: str):
        def dep(request: Request, x_api_key: str | None = Header(default=None)) -> Principal:
            p = lookup(x_api_key)
            if p is None:
                raise HTTPException(401, "chave de API ausente ou inválida")
            if ROLE_RANK[p.role] < ROLE_RANK[min_role]:
                store.audit(p.name, "forbidden", request.url.path, {"role": p.role, "needed": min_role})
                raise HTTPException(403, f"requer papel {min_role}")
            if request.method != "GET":
                store.audit(p.name, "api_call", request.url.path, {"method": request.method})
            return p
        return dep

    viewer, operator, admin = require("viewer"), require("operator"), require("admin")

    def get_pipeline(pid: str):
        try:
            return orch.get(pid)
        except KeyError:
            raise HTTPException(404, "pipeline não encontrado") from None

    def conflict(e: TransitionError) -> HTTPException:
        return HTTPException(409, {"problems": e.problems})

    # ------------------------------------------------------------- público
    @app.get("/os/health")
    def health():
        return {"ok": True, "name": NAME, "version": __version__}

    @app.get("/os/meta")
    def meta(_: Principal = Depends(viewer)):
        return catalog.meta()

    # ------------------------------------------------------------- ideias
    @app.post("/os/ideas", status_code=201)
    async def create_idea(
        text: str = Form(default=""),
        file: UploadFile | None = File(default=None),
        p: Principal = Depends(operator),
    ):
        idea = Idea(text=text.strip())
        if file is not None:
            data = await file.read(MAX_UPLOAD + 1)
            if len(data) > MAX_UPLOAD:
                raise HTTPException(413, "arquivo acima de 50 MB")
            ctype = (file.content_type or "application/octet-stream").lower()
            modality = {"audio": "áudio", "image": "imagem", "video": "vídeo", "text": "texto"}.get(ctype.split("/")[0])
            if modality is None:
                raise HTTPException(415, f"tipo não suportado: {ctype}")
            idea.modality = modality
            idea.artifact = artifacts.put(data, name=file.filename or "ideia", kind="idea_input", media_type=ctype)
            if modality == "áudio" and not idea.text:
                idea.text = forja.transcribe(data, ctype) or ""
        if not idea.text and idea.artifact is None:
            raise HTTPException(422, "envie texto ou um arquivo (áudio, imagem, vídeo)")
        try:
            pl = orch.create(idea, actor=p.name)
        except TransitionError as e:
            raise conflict(e) from None
        return {"idea_id": pl.id, "pipeline": pl.model_dump(mode="json")}

    # ---------------------------------------------------------- pipelines
    def view(pl) -> dict:
        d = pl.model_dump(mode="json")
        d["step"] = catalog.step_for_stage(pl.stage.value)
        d["approvals"] = [a.model_dump(mode="json") for a in orch.approvals(pl.id)]
        return d

    @app.get("/os/pipelines")
    def list_pipelines(_: Principal = Depends(viewer)):
        return [view(pl) for pl in orch.list()]

    @app.get("/os/pipelines/{pid}")
    def pipeline(pid: str, _: Principal = Depends(viewer)):
        return view(get_pipeline(pid))

    @app.post("/os/pipelines/{pid}/advance")
    def advance(pid: str, bundle: EvidenceBundle, p: Principal = Depends(operator)):
        get_pipeline(pid)
        try:
            return view(orch.advance(pid, bundle, actor=p.name))
        except TransitionError as e:
            raise conflict(e) from None

    @app.post("/os/pipelines/{pid}/usage")
    def usage(pid: str, cost: Cost, p: Principal = Depends(operator)):
        get_pipeline(pid)
        return view(orch.record_usage(pid, cost, actor=p.name))

    def decide(pid: str, body: DecisionIn, p: Principal, approve: bool):
        get_pipeline(pid)
        try:
            a = orch.decide(pid, approve, actor=p.name, approval_id=body.approval_id, reason=body.reason)
        except TransitionError as e:
            raise conflict(e) from None
        return {"approval": a.model_dump(mode="json"), "pipeline": view(orch.get(pid))}

    @app.post("/os/pipelines/{pid}/approve")
    def approve(pid: str, body: DecisionIn = DecisionIn(), p: Principal = Depends(operator)):
        return decide(pid, body, p, True)

    @app.post("/os/pipelines/{pid}/reject")
    def reject(pid: str, body: DecisionIn = DecisionIn(), p: Principal = Depends(operator)):
        return decide(pid, body, p, False)

    @app.post("/os/pipelines/{pid}/rollback")
    def rollback(pid: str, body: KillIn, p: Principal = Depends(operator)):
        get_pipeline(pid)
        try:
            return view(orch.rollback(pid, body.reason, actor=p.name))
        except TransitionError as e:
            raise conflict(e) from None

    @app.post("/os/pipelines/{pid}/kill")
    def kill(pid: str, body: KillIn = KillIn(), p: Principal = Depends(operator)):
        get_pipeline(pid)
        return view(orch.kill(pid, actor=p.name, reason=body.reason))

    @app.post("/os/kill")
    def kill_all(body: KillIn = KillIn(reason="kill switch global"), p: Principal = Depends(admin)):
        return {"killed": orch.kill_all(actor=p.name, reason=body.reason), "global_killed": True}

    @app.delete("/os/kill")
    def reset_kill(p: Principal = Depends(admin)):
        orch.reset_global_kill(actor=p.name)
        return {"global_killed": False}

    @app.get("/os/evidence/{pid}")
    def evidence(pid: str, _: Principal = Depends(viewer)):
        get_pipeline(pid)
        return store.list_evidence(pid)

    @app.get("/os/audit/verify")
    def audit_verify(_: Principal = Depends(admin)):
        ok, bad = store.verify_audit_chain()
        return {"ok": ok, "first_bad_seq": bad, "entries": len(store.audit_entries())}

    # --------------------------------------------------- registros e fork
    @app.get("/os/roles")
    def roles(_: Principal = Depends(viewer)):
        out = []
        for r in registry.roles.values():
            d = r.model_dump()
            d["status"] = "registrado"  # executores OpenHands entram na Fase 2
            out.append(d)
        return out

    @app.get("/os/roles/{rid}/skills")
    def role_skills(rid: str, _: Principal = Depends(viewer)):
        if rid not in registry.roles:
            raise HTTPException(404, "papel não encontrado")
        return {"role": rid, "skills": registry.skills(s.roles_dir, rid)}

    @app.get("/os/blueprints")
    def blueprints(_: Principal = Depends(viewer)):
        return [b.model_dump() for b in sorted(registry.blueprints.values(), key=lambda b: catalog.app_rank(b.id))]

    @app.post("/os/blueprints/{name}/fork", status_code=201)
    def fork(name: str, body: ForkIn, p: Principal = Depends(operator)):
        if name not in registry.blueprints:
            raise HTTPException(404, "blueprint não encontrado")
        get_pipeline(body.pipeline_id)
        ws = s.data_dir / "workspaces" / body.pipeline_id
        if ws.exists():
            shutil.rmtree(ws)
        shutil.copytree(s.blueprints_dir / name, ws)
        files = sorted(str(f.relative_to(ws)) for f in ws.rglob("*") if f.is_file())
        manifest = {
            "pipeline_id": body.pipeline_id,
            "blueprint": name,
            "files": {f: hashlib.sha256((ws / f).read_bytes()).hexdigest() for f in files},
        }
        art = artifacts.put(canonical_json(manifest), name="workspace.json", kind="workspace",
                            media_type="application/json")
        store.audit(p.name, "blueprint_forked", body.pipeline_id, {"blueprint": name, "workspace": art.sha256})
        return {"workspace": str(ws), "artifact": art.model_dump(), "manifest": manifest}

    @app.post("/os/artifacts", status_code=201)
    async def upload_artifact(
        kind: str = Form(...), file: UploadFile = File(...), p: Principal = Depends(operator)
    ):
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "arquivo acima de 50 MB")
        art = artifacts.put(data, name=file.filename or "artifact", kind=kind,
                            media_type=file.content_type or "application/octet-stream")
        return art.model_dump()

    @app.get("/os/engine")
    def engine(_: Principal = Depends(viewer)):
        return forja.engine_status()

    # ------------------------------------------------------------- stream
    @app.websocket("/os/stream/{pid}")
    async def stream(ws: WebSocket, pid: str):
        principal = lookup(ws.query_params.get("key"))
        if principal is None:
            await ws.close(code=4401)
            return
        if pid != "*" and store.get_pipeline(pid) is None:
            await ws.close(code=4404)
            return
        await ws.accept()
        q = orch.subscribe(pid)

        async def pump():
            while True:
                event = await q.get()
                await ws.send_text(json.dumps(event, default=str))

        async def until_disconnect():
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass

        tasks: list[asyncio.Task] = []
        try:
            if pid != "*":
                await ws.send_text(json.dumps({"event": "snapshot", "pipeline": view(orch.get(pid))}))
            tasks = [asyncio.create_task(pump()), asyncio.create_task(until_disconnect())]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for t in tasks:
                t.cancel()
            orch.unsubscribe(pid, q)

    # ----------------------------------------------------------------- UI
    if UI_DIR.is_dir():
        app.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(UI_DIR / "index.html")

    return app


def main() -> None:  # pragma: no cover
    import uvicorn

    uvicorn.run(create_app(), host=os.environ.get("BAIOS_HOST", "127.0.0.1"), port=int(os.environ.get("BAIOS_PORT", "8800")))
