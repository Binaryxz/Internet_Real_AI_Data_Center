"""API do Binary AI OS (FastAPI). Toda chamada autenticada com RBAC e registrada no audit log."""

from __future__ import annotations

import asyncio
import hashlib
import re
import hmac
import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import NAME, __version__, catalog
from .artifacts import ArtifactStore
from .polimata import Idea, Orchestrator, TransitionError
from .crypto import KeyRing, Signer, canonical_json
from .evidence import Cost, EvidenceBundle
from .brain import Brain, brain_from_env, catalog_path
from .models import ModelCatalog, flux_estimate_usd, flux_inference_spec, ollama_pull
from .deploy import LocalDeployer
from .factory import EXECUTOR_ROLES, Factory, FactoryError
from .forja import ForjaClient, LocalForjaStub
from .mcp import McpGate, client_config, load_servers, matrix, role_mcp_problems, server_problems
from .sandbox import Sandbox
from .registry import Registry
from .store import Store
from .studio import MEDIA, PREVIEW_CSP, Studio, StudioError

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
    models_path: Path = field(default_factory=catalog_path)
    mcp_path: Path = REPO_ROOT / "mcp" / "servers.yaml"
    # segundos entre pedaços transmitidos no Polímata Studio (0 = sem pausa)
    studio_pace: float = field(default_factory=lambda: float(os.environ.get("BAIOS_STUDIO_PACE", "0.012")))


def parse_api_keys(spec: str) -> dict[str, Principal]:
    keys: dict[str, Principal] = {}
    for item in filter(None, (s.strip() for s in spec.split(","))):
        name, role, key = item.split(":", 2)
        if role not in ROLE_RANK:
            raise ValueError(f"papel inválido em BAIOS_API_KEYS: {role}")
        # "nome:papel:sha256:<hex>" guarda só o hash: é a forma para specs públicas (Flux)
        if key.startswith("sha256:"):
            digest = key[7:].lower()
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"hash de '{name}' inválido (esperado sha256 em hex)")
            keys[digest] = Principal(name, role)
            continue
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


class RunIn(BaseModel):
    inject_fault: bool = False


class ModelRefIn(BaseModel):
    ref: str


class McpCheckIn(BaseModel):
    role: str
    server: str
    tool: str
    pipeline_id: str | None = None
    approval_id: str | None = None


class StudioIn(BaseModel):
    prompt: str = Field(min_length=2, max_length=4000)
    title: str | None = Field(default=None, max_length=80)


class StudioMsgIn(BaseModel):
    prompt: str = Field(min_length=1, max_length=4000)


class StudioVersionIn(BaseModel):
    version: int | None = None


class FluxModelsIn(BaseModel):
    models: list[str]
    cpu: float = 8.0


def create_app(settings: Settings | None = None, forja: ForjaClient | None = None,
               brain: Brain | None = None, sandbox: Sandbox | None = None,
               deployer: LocalDeployer | None = None) -> FastAPI:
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
    models = ModelCatalog(s.models_path)
    mcp_servers = load_servers(s.mcp_path)
    mcp_problems = [p for sv in mcp_servers.values() for p in server_problems(sv)] + \
        [p for r in registry.roles.values() for p in role_mcp_problems(r, mcp_servers)]
    if mcp_problems:
        raise RuntimeError("política MCP inválida: " + "; ".join(mcp_problems))
    mcp_gate = McpGate(mcp_servers, registry.roles, audit=store.audit)
    if models.problems:
        raise RuntimeError("catálogo de modelos inválido: " + "; ".join(models.problems))
    agent_signers = {r: Signer.load_or_create(f"agent:{r}", s.data_dir / "keys") for r in EXECUTOR_ROLES}
    for sg in agent_signers.values():
        keyring.trust_signer(sg)
    factory = Factory(orch, registry, artifacts, s.blueprints_dir, s.data_dir, agent_signers,
                      sandbox=sandbox, deployer=deployer, brain=brain if brain is not None else brain_from_env())
    api_keys = parse_api_keys(s.api_keys)
    studio = Studio(s.data_dir, brain=factory.brain, pace=s.studio_pace,
                    blocked=lambda: orch.global_killed, audit=store.audit)
    forja = forja or LocalForjaStub()

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app):
        yield
        factory.deployer.stop_all()

    app = FastAPI(title=NAME, version=__version__, lifespan=lifespan)
    app.state.factory = factory
    app.state.orchestrator = orch
    app.state.registry = registry
    app.state.models = models
    app.state.mcp_gate = mcp_gate
    app.state.os_signer = os_signer
    app.state.artifacts = artifacts
    app.state.store = store
    app.state.forja = forja
    app.state.studio = studio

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

    @app.get("/os/whoami")
    def whoami(p: Principal = Depends(viewer)):
        return {"name": p.name, "role": p.role}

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
            out = view(orch.rollback(pid, body.reason, actor=p.name))
        except TransitionError as e:
            raise conflict(e) from None
        factory.deployer.stop(pid)
        return out

    @app.post("/os/pipelines/{pid}/run", status_code=202)
    async def run(pid: str, body: RunIn = RunIn(), p: Principal = Depends(operator)):
        pl = get_pipeline(pid)
        if pl.terminal:
            raise HTTPException(409, {"problems": [f"pipeline em {pl.stage.value}"]})
        if pid in factory.running:
            raise HTTPException(409, {"problems": ["já em execução"]})
        if body.inject_fault and ROLE_RANK[p.role] < ROLE_RANK["admin"]:
            raise HTTPException(403, "injeção de falha requer admin")

        async def work():
            try:
                await asyncio.to_thread(factory.run, pid, body.inject_fault)
            except FactoryError as e:
                store.audit("polimata", "factory_error", pid, {"error": str(e)})

        try:
            orch.spawn(pid, work())
        except TransitionError as e:
            raise conflict(e) from None
        store.audit(p.name, "factory_run", pid, {"inject_fault": body.inject_fault})
        return {"accepted": True, "pipeline_id": pid}

    @app.get("/os/approvals")
    def approvals(status: str = "pending", _: Principal = Depends(viewer)):
        out = []
        for a in orch.approvals():
            if status == "all" or a.status == status:
                d = a.model_dump(mode="json")
                pl = store.get_pipeline(a.pipeline_id) or {}
                d["pipeline_title"] = pl.get("title")
                d["pipeline_stage"] = pl.get("stage")
                out.append(d)
        return sorted(out, key=lambda d: d["created_at"], reverse=True)

    @app.get("/os/audit")
    def audit_list(limit: int = 100, target: str | None = None, _: Principal = Depends(admin)):
        entries = store.audit_entries(target)
        return entries[-max(1, min(limit, 1000)):][::-1]

    @app.get("/os/artifacts/{sha}")
    def artifact(sha: str, _: Principal = Depends(viewer)):
        from fastapi.responses import Response

        if len(sha) != 64 or any(ch not in "0123456789abcdef" for ch in sha):
            raise HTTPException(400, "sha256 inválido")
        try:
            data = artifacts.get(sha)
        except FileNotFoundError:
            raise HTTPException(404, "artefato não encontrado") from None
        return Response(data, media_type="text/plain; charset=utf-8",
                        headers={"x-content-type-options": "nosniff", "content-disposition": "inline"})

    @app.get("/os/deployments")
    def deployments(_: Principal = Depends(viewer)):
        return [{"pipeline_id": d.pipeline_id, "url": d.url, "pid": d.pid, "alive": factory.deployer.alive(k),
                 "started_at": d.started_at} for k, d in factory.deployer.deployments.items()]

    @app.get("/os/factory")
    def factory_info(_: Principal = Depends(viewer)):
        return {"buildable": sorted(factory.buildable()), "running": sorted(factory.running),
                "brain": factory.brain.name if factory.brain else None,
                "brain_last_model": getattr(factory.brain, "last_model", None),
                "network_isolation": factory.sandbox.can_isolate_network,
                "agents": {r: sg.public_key_b64 for r, sg in agent_signers.items()}}

    # ------------------------------------------------------------- modelos
    def resolve_or_422(ref: str):
        try:
            return models.resolve(ref)
        except KeyError as e:
            raise HTTPException(422, str(e.args[0])) from None

    @app.get("/os/models")
    def list_models(_: Principal = Depends(viewer)):
        return models.describe()

    @app.post("/os/models/resolve")
    def resolve_model(body: ModelRefIn, _: Principal = Depends(viewer)):
        m = resolve_or_422(body.ref)
        return {**m.model_dump(), "flux_fit": m.flux_fit(), "configured": models.configured(m),
                "license_status": models.license_status(m), "problems": models.model_problems(m)}

    @app.post("/os/models/flux-spec")
    def models_flux_spec(body: FluxModelsIn, p: Principal = Depends(operator)):
        chosen = [resolve_or_422(r) for r in body.models]
        try:
            spec = flux_inference_spec(chosen, cpu=body.cpu)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        store.audit(p.name, "flux_spec_draft", "models", {"models": body.models})
        return {"spec": spec, "estimate": flux_estimate_usd(spec), "sent": False,
                "note": "Rascunho. Nada foi enviado ao Flux; registrar exige cotação aprovada e chaves dedicadas."}

    @app.post("/os/models/pull")
    def pull_model(body: ModelRefIn, p: Principal = Depends(admin)):
        m = resolve_or_422(body.ref)
        ep = models.endpoints.get(m.endpoint)
        if m.endpoint != "ollama" or not ep or not ep.configured(models.env):
            raise HTTPException(409, "só modelos servidos pelo Ollama, com BAIOS_OLLAMA_URL definido")
        store.audit(p.name, "model_pull", m.id, {"model": m.model, "abliterated": m.abliterated,
                                                 "revision": m.hf_revision})
        try:
            out = ollama_pull(models.env["BAIOS_OLLAMA_URL"], m.model)
        except Exception as e:  # noqa: BLE001 — erro do servidor remoto vira 502
            raise HTTPException(502, f"Ollama: {type(e).__name__}") from None
        return {"model": m.id, "status": out.get("status")}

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
            d["executor"] = r.id in EXECUTOR_ROLES
            d["status"] = "executor ativo" if d["executor"] else "registrado"
            d["working_on"] = [pid for pid in factory.running
                               if (pl := store.get_pipeline(pid)) and _owner(pl["stage"]) == r.id]
            out.append(d)
        return out

    # ------------------------------------------------------------- MCP
    @app.get("/os/mcp")
    def mcp_overview(_: Principal = Depends(viewer)):
        return {"servers": [sv.model_dump(exclude={"env"}) | {"env_names": sv.env} for sv in mcp_servers.values()],
                "roles": matrix(registry.roles, mcp_servers)}

    @app.get("/os/roles/{rid}/mcp-config")
    def mcp_config(rid: str, _: Principal = Depends(operator)):
        if rid not in registry.roles:
            raise HTTPException(404, "papel não encontrado")
        return client_config(registry.roles[rid], mcp_servers)

    @app.post("/os/mcp/check")
    def mcp_check(body: McpCheckIn, _: Principal = Depends(operator)):
        approval = None
        if body.approval_id:
            approval = next((a for a in orch.approvals(body.pipeline_id) if a.id == body.approval_id
                             and a.status == "approved"), None) if body.pipeline_id else None
            if approval is None:
                raise HTTPException(422, "aprovação inexistente ou não aprovada para esse pipeline")
        d = mcp_gate.check(body.role, body.server, body.tool, approval.id if approval else None)
        return {"allowed": d.allowed, "access": d.access, "reason": d.reason, "needs_approval": d.needs_approval}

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

    # ------------------------------------------------------------- Polímata Studio
    def get_studio(sid: str) -> dict:
        try:
            return studio.view(sid)
        except KeyError:
            raise HTTPException(404, "projeto não encontrado") from None

    def studio_conflict(e: StudioError) -> HTTPException:
        return HTTPException(409, {"problems": [str(e)]})

    async def studio_turn(sid: str, prompt: str, actor: str) -> None:
        try:
            studio.start_turn(sid, prompt, actor)
        except StudioError as e:
            raise studio_conflict(e) from None
        asyncio.get_running_loop().run_in_executor(None, studio.run_turn, sid, prompt)

    def serve_file(files: dict[str, str], path: str) -> Response:
        path = (path or "index.html").lstrip("/")
        if path.endswith("/"):
            path += "index.html"
        if path not in files:
            raise HTTPException(404, "arquivo não encontrado")
        ext = "." + path.rsplit(".", 1)[-1]
        return Response(files[path], media_type=MEDIA.get(ext, "text/plain; charset=utf-8"), headers={
            "content-security-policy": PREVIEW_CSP, "x-content-type-options": "nosniff",
            "referrer-policy": "no-referrer", "cache-control": "no-store"})

    @app.get("/os/studio")
    def studio_list(_: Principal = Depends(viewer)):
        return {"projects": studio.list(), "mode": "modelo" if studio.brain else "demonstração",
                "brain": getattr(studio.brain, "name", None), "team": studio_team()}

    def studio_team():
        from .studio import TEAM
        return TEAM

    @app.post("/os/studio", status_code=201)
    async def studio_create(body: StudioIn, p: Principal = Depends(operator)):
        try:
            proj = studio.create(body.prompt, p.name, body.title)
        except StudioError as e:
            raise studio_conflict(e) from None
        await studio_turn(proj["id"], body.prompt, p.name)
        return studio.view(proj["id"])

    @app.get("/os/studio/{sid}")
    def studio_get(sid: str, _: Principal = Depends(viewer)):
        return get_studio(sid) | {"events": studio.events(sid)}

    @app.get("/os/studio/{sid}/files")
    def studio_files(sid: str, version: int | None = None, _: Principal = Depends(viewer)):
        get_studio(sid)
        try:
            return studio.files(sid, version)
        except KeyError:
            raise HTTPException(404, "versão não encontrada") from None

    @app.post("/os/studio/{sid}/messages", status_code=202)
    async def studio_message(sid: str, body: StudioMsgIn, p: Principal = Depends(operator)):
        get_studio(sid)
        await studio_turn(sid, body.prompt, p.name)
        return {"accepted": True}

    @app.post("/os/studio/{sid}/revert")
    def studio_revert(sid: str, body: StudioVersionIn, p: Principal = Depends(operator)):
        get_studio(sid)
        if body.version is None:
            raise HTTPException(422, "informe a versão")
        try:
            return studio.revert(sid, body.version, p.name)
        except KeyError:
            raise HTTPException(404, "versão não encontrada") from None
        except StudioError as e:
            raise studio_conflict(e) from None

    @app.post("/os/studio/{sid}/publish")
    def studio_publish(sid: str, body: StudioVersionIn = StudioVersionIn(), p: Principal = Depends(operator)):
        get_studio(sid)
        try:
            return studio.publish(sid, body.version, p.name)
        except KeyError:
            raise HTTPException(404, "versão não encontrada") from None
        except StudioError as e:
            raise studio_conflict(e) from None

    @app.delete("/os/studio/{sid}/publish")
    def studio_unpublish(sid: str, p: Principal = Depends(operator)):
        get_studio(sid)
        studio.unpublish(sid, p.name)
        return {"published": None}

    # A prévia não leva a chave do console: o token do projeto vai no caminho e o
    # documento roda em sandbox de origem opaca (ver PREVIEW_CSP).
    @app.get("/os/studio/{sid}/preview/{token}/{version}/{path:path}")
    def studio_preview(sid: str, token: str, version: int, path: str = ""):
        try:
            proj = studio.get(sid)
            if not hmac.compare_digest(proj["preview_token"], token):
                raise KeyError(sid)
            files = studio.files(sid, version)
        except KeyError:
            raise HTTPException(404, "não encontrado") from None
        return serve_file(files, path)

    @app.get("/os/pub/{token}/{path:path}")
    def studio_public(token: str, path: str = ""):
        found = studio.find_published(token)
        if found is None:
            raise HTTPException(404, "não encontrado")
        return serve_file(studio.files(*found), path)

    @app.websocket("/os/studio/{sid}/stream")
    async def studio_stream(ws: WebSocket, sid: str):
        if lookup(ws.query_params.get("key")) is None:
            await ws.close(code=4401)
            return
        try:
            studio.get(sid)
        except KeyError:
            await ws.close(code=4404)
            return
        await ws.accept()
        q = studio.subscribe(sid)

        async def pump():
            while True:
                await ws.send_text(json.dumps(await q.get(), ensure_ascii=False))

        async def until_disconnect():
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass

        tasks = [asyncio.create_task(pump()), asyncio.create_task(until_disconnect())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            for t in tasks:
                t.cancel()
            studio.unsubscribe(sid, q)

    # ----------------------------------------------------------------- UI
    if UI_DIR.is_dir():
        app.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(UI_DIR / "index.html")

    return app


def _owner(stage: str) -> str | None:
    from .polimata import Stage
    from .factory import STAGE_OWNER

    try:
        return STAGE_OWNER.get(Stage(stage))
    except ValueError:
        return None


def main() -> None:  # pragma: no cover
    import uvicorn

    uvicorn.run(create_app(), host=os.environ.get("BAIOS_HOST", "127.0.0.1"), port=int(os.environ.get("BAIOS_PORT", "8800")))
