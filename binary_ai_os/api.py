"""API do Binary AI OS (FastAPI). Toda chamada autenticada com RBAC e registrada no audit log."""

from __future__ import annotations

import asyncio
import hashlib
import html as _html
import re
import hmac
import json
import os
import secrets
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import NAME, __version__, actions, assistant, catalog, heartbeat, notify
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


class ConsoleKeyIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    role: Literal["viewer", "operator"] = "operator"


class DecisionIn(BaseModel):
    approval_id: str | None = None
    reason: str = ""


class KillIn(BaseModel):
    reason: str = "kill switch"


class ForkIn(BaseModel):
    pipeline_id: str


class RunIn(BaseModel):
    inject_fault: bool = False


class HeartbeatIn(BaseModel):
    replicacao: bool | None = None
    max_replicas: int | None = None


class ReplicateIn(BaseModel):
    rodar: bool = False


class ActionIn(BaseModel):
    kind: str
    params: dict = {}
    pipeline_id: str | None = None


class ActionDecisionIn(BaseModel):
    motivo: str = ""


class ModelRefIn(BaseModel):
    ref: str


class McpCheckIn(BaseModel):
    role: str
    server: str
    tool: str
    pipeline_id: str | None = None
    approval_id: str | None = None


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    intent: Literal["auto", "question", "change"] = "auto"


class ForjaIn(BaseModel):
    pipeline_id: str | None = None
    name: str | None = Field(default=None, max_length=80)
    topic: str | None = Field(default=None, max_length=4000)
    system: str | None = Field(default=None, max_length=4000)
    examples: list[dict] = Field(default_factory=list, max_length=2000)
    n: int = Field(default=24, ge=0, le=400)
    min_gain: float = 0.0


class FluxModelsIn(BaseModel):
    models: list[str]
    cpu: float = 8.0


class AgentIn(BaseModel):
    objetivo: str = Field(min_length=1, max_length=8000)
    max_passos: int = Field(default=6, ge=1, le=20)
    max_tokens: int = Field(default=1024, ge=1, le=8192)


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
    if forja is None and os.environ.get("BAIOS_FORJA") == "cpu":
        from .forja_cpu import CpuForja

        def teacher(system: str, prompt: str) -> str:
            if factory.brain is None:
                raise RuntimeError("professor indisponível: nenhum modelo próprio configurado")
            text, _ = factory.brain.complete(system, prompt, max_tokens=700)
            return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()

        forja = CpuForja(s.data_dir, teacher, live=factory.live.emit, say=factory.live.say)
    forja = forja or LocalForjaStub()
    from .ai_hub import AiHub

    hub = AiHub(s.data_dir, orch, factory, forja)
    from .ai_data import Datasets

    datasets = Datasets(hub)
    from .ai_channels import Channels

    channels = Channels(hub)
    from .ai_market import Market

    market = Market(s.data_dir)
    from .ai_bench import Bench

    bench = Bench(hub, market, live=factory.live.say, audit=store.audit)

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app):
        _app.state.loop = asyncio.get_running_loop()
        # IAs que estavam no ar voltam depois de um restart (em segundo plano: subir app pode levar um tempo)
        _app.state.loop.run_in_executor(None, hub.restore)
        channels.start_mail(lambda: [p.name for p in hub.root_dir.iterdir() if p.is_dir()])
        yield
        channels._stop.set()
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

    # chaves criadas pelo admin no próprio sistema (só o hash fica no volume; admin continua só no env)
    console_keys_path = s.data_dir / "console_keys.json"

    def console_keys() -> list[dict]:
        try:
            return json.loads(console_keys_path.read_text())
        except (OSError, ValueError):
            return []

    def save_console_keys(rows: list[dict]) -> None:
        tmp = console_keys_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
        os.chmod(tmp, 0o600)
        tmp.replace(console_keys_path)

    def lookup(key: str | None) -> Principal | None:
        if not key:
            return None
        digest = hashlib.sha256(key.encode()).hexdigest()
        for known, principal in api_keys.items():
            if hmac.compare_digest(known, digest):
                return principal
        for row in console_keys():
            if not row.get("revoked") and hmac.compare_digest(row["hash"], digest):
                return Principal(row["name"], row["role"])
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

    @app.get("/os/keys")
    def keys_list(_: Principal = Depends(admin)):
        return [{k: v for k, v in r.items() if k != "hash"} for r in console_keys()]

    @app.post("/os/keys", status_code=201)
    def keys_create(body: ConsoleKeyIn, p: Principal = Depends(admin)):
        name = body.name.strip()
        rows = console_keys()
        taken = {pr.name for pr in api_keys.values()} | {r["name"] for r in rows if not r.get("revoked")}
        if name in taken:
            raise HTTPException(409, "já existe uma chave ativa com esse nome")
        key = "bxo_" + secrets.token_urlsafe(30)
        row = {"id": "ck_" + secrets.token_hex(4), "name": name, "role": body.role, "prefix": key[:10],
               "hash": hashlib.sha256(key.encode()).hexdigest(), "created_at": time.time(),
               "created_by": p.name, "revoked": False}
        save_console_keys(rows + [row])
        store.audit(p.name, "console_key_created", row["id"], {"name": name, "role": body.role})
        out = {k: v for k, v in row.items() if k != "hash"}
        return {**out, "key": key, "note": "guarde agora: a chave não aparece de novo"}

    @app.post("/os/keys/{kid}/revoke")
    def keys_revoke(kid: str, p: Principal = Depends(admin)):
        rows = console_keys()
        for r in rows:
            if r["id"] == kid:
                r["revoked"] = True
                save_console_keys(rows)
                store.audit(p.name, "console_key_revoked", kid, {"name": r["name"]})
                return {k: v for k, v in r.items() if k != "hash"}
        raise HTTPException(404, "chave não encontrada")

    @app.get("/os/meta")
    def meta(_: Principal = Depends(viewer)):
        return catalog.meta()

    # ------------------------------------------------------------- ideias
    @app.post("/os/ideas", status_code=201)
    async def create_idea(
        text: str = Form(default=""),
        name: str = Form(default=""),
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
            pl = orch.create(idea, actor=p.name, title=(name.strip()[:80] or None))
        except TransitionError as e:
            raise conflict(e) from None
        factory.live.emit(pl.id, "message", role="user", text=idea.text or f"(ideia em {idea.modality})",
                          by=p.name, attachment=idea.artifact.name if idea.artifact else None)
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
        out = decide(pid, body, p, False)
        on_idle(pid)  # ajustes na fila viram iteração (no laço: abrir iteração agenda trabalho)
        return out

    @app.post("/os/pipelines/{pid}/rollback")
    def rollback(pid: str, body: KillIn, p: Principal = Depends(operator)):
        get_pipeline(pid)
        try:
            out = view(orch.rollback(pid, body.reason, actor=p.name))
        except TransitionError as e:
            raise conflict(e) from None
        factory.deployer.stop(pid)
        return out

    def start_run(pid: str, actor: str, inject_fault: bool = False) -> None:
        async def work():
            try:
                await asyncio.to_thread(factory.run, pid, inject_fault)
            except FactoryError as e:
                store.audit("polimata", "factory_error", pid, {"error": str(e)})

        try:
            orch.spawn(pid, work())
        except TransitionError as e:
            raise conflict(e) from None
        store.audit(actor, "factory_run", pid, {"inject_fault": inject_fault})

    @app.post("/os/pipelines/{pid}/run", status_code=202)
    async def run(pid: str, body: RunIn = RunIn(), p: Principal = Depends(operator)):
        pl = get_pipeline(pid)
        if pl.terminal:
            raise HTTPException(409, {"problems": [f"pipeline em {pl.stage.value}"]})
        if pid in factory.running:
            raise HTTPException(409, {"problems": ["já em execução"]})
        if body.inject_fault and ROLE_RANK[p.role] < ROLE_RANK["admin"]:
            raise HTTPException(403, "injeção de falha requer admin")
        start_run(pid, p.name, body.inject_fault)
        return {"accepted": True, "pipeline_id": pid}

    # ------------------------------------------------- Polímata ao vivo
    @app.get("/os/pipelines/{pid}/live")
    def live(pid: str, _: Principal = Depends(viewer)):
        get_pipeline(pid)
        nxt = [d["id"] for d in _iterations(pid)]
        return {"events": factory.live.events(pid), "running": pid in factory.running, "next": nxt}

    @app.get("/os/pipelines/{pid}/files")
    def files(pid: str, _: Principal = Depends(viewer)):
        get_pipeline(pid)
        return factory.workspace_files(pid)

    @app.get("/os/pipelines/{pid}/files/{path:path}")
    def file(pid: str, path: str, _: Principal = Depends(viewer)):
        get_pipeline(pid)
        try:
            return {"path": path, "text": factory.workspace_file(pid, path)}
        except KeyError:
            raise HTTPException(404, "arquivo não encontrado") from None
        except ValueError as e:
            raise HTTPException(413, str(e)) from None

    # ------------------------------------------------- conversa e iterações
    queue_file = s.data_dir / "queued_changes.json"

    def queued() -> dict[str, list[str]]:
        try:
            return json.loads(queue_file.read_text())
        except (OSError, ValueError):
            return {}

    def set_queued(pid: str, items: list[str]) -> None:
        q = queued()
        if items:
            q[pid] = items
        else:
            q.pop(pid, None)
        queue_file.write_text(json.dumps(q, ensure_ascii=False))

    # ---- Heartbeat: autonomia controlada (auto-encerrar / auto-replicar) ----
    hb = heartbeat.Heartbeat(s.data_dir / "heartbeat.json")

    # ---- Ações no mundo real: agente propõe, dono aprova ----
    acts = actions.ActionStore(s.data_dir / "actions.json")
    notifier = notify.OwnerNotifier(s.data_dir / "owner_notify.json")

    def _review_link(a: dict, base: str = "") -> str:
        base = (base or notifier.base_url() or "").rstrip("/")
        path = f"/os/actions/{a['id']}/review?t={a.get('token', '')}"
        return base + path if base else path

    def _notify_action(a: dict, base: str = "") -> dict:
        """Manda o link de aprovação ao dono (melhor esforço). Nunca devolve o token ao proponente."""
        link = _review_link(a, base)
        if not notifier.ready():
            return {"sent": False, "reason": "sem canal de notificação configurado", "link": link}
        corpo = (f"Nova ação para aprovar: {a['rotulo']}.\n"
                 f"{json.dumps(a.get('params', {}), ensure_ascii=False)}\n\n"
                 f"Aprovar/assinar: {link}")
        try:
            notifier.send("Binary AI OS — aprovação pendente", corpo)
            return {"sent": True, "link": link}
        except notify.NotifyError as e:
            return {"sent": False, "reason": str(e), "link": link}

    def _action_decider(aid: str, approve: bool, t: str | None,
                        authorization: str | None, x_api_key: str | None, motivo: str) -> dict:
        """Autoriza por token do link (dono) OU chave de admin; devolve a ação já decidida (pública)."""
        try:
            full = acts.get(aid)
        except actions.ActionError:
            raise HTTPException(404, "ação não encontrada") from None
        actor = None
        if t and full.get("token") and hmac.compare_digest(str(t), str(full["token"])):
            actor = "dono (link)"
        else:
            key = x_api_key
            if not key and authorization and authorization.lower().startswith("bearer "):
                key = authorization[7:].strip()
            pr = lookup(key)
            if pr and ROLE_RANK[pr.role] >= ROLE_RANK["admin"]:
                actor = pr.name
        if not actor:
            raise HTTPException(403, "requer admin ou link de aprovação válido")
        try:
            a = acts.decide(aid, approve, actor, motivo or "")
        except actions.ActionError as e:
            raise HTTPException(409, str(e)) from None
        store.audit(actor, "action." + ("approve" if approve else "reject"), aid, {"kind": a["kind"]})
        return actions.ActionStore.public(a)

    def _hb_status(pid: str) -> dict:
        get_pipeline(pid)  # 404 se não existir
        pol = hb.policy(pid)
        ok, motivo = hb.can_replicate(pid, global_killed=getattr(orch, "global_killed", False))
        return {"pipeline_id": pid, "politica": pol, "pode_replicar": ok, "motivo": motivo,
                "replicas_globais": hb.global_count()}

    def _hb_terminate(pid: str, actor: str, motivo: str | None):
        get_pipeline(pid)
        pl = orch.kill(pid, actor=actor, reason=(motivo or "heartbeat: auto-encerramento"))
        store.audit(actor, "heartbeat.terminate", pid, {"motivo": motivo})
        return pl

    def _hb_replicate(pid: str, actor: str, rodar: bool):
        pl = get_pipeline(pid)
        ok, motivo = hb.can_replicate(pid, global_killed=getattr(orch, "global_killed", False))
        if not ok:
            raise HTTPException(409, f"não pode replicar: {motivo}")
        idea = Idea(modality=pl.idea.modality, text=pl.idea.text, artifact=pl.idea.artifact)
        base = pl.title.split(" · réplica")[0].split(" · iteração")[0]
        n = len(hb.policy(pid)["replicas"]) + 1
        try:
            new = orch.create(idea, actor=actor, title=f"{base} · réplica {n}"[:80])
        except TransitionError as e:
            raise conflict(e) from None
        hb.note_replica(pid, new.id)
        store.audit(actor, "heartbeat.replicate", pid, {"nova": new.id, "rodar": bool(rodar)})
        factory.live.emit(new.id, "message", role="user",
                          text=f"Réplica de {pid} criada pelo heartbeat do agente.", by=actor)
        if rodar:
            start_run(new.id, actor)
        return new

    def open_iteration(pid: str, text: str, actor: str, *, echo: bool = True) -> str:
        """Ajuste num ciclo encerrado: nova iteração que já nasce com o projeto e o app base da anterior."""
        pl = get_pipeline(pid)
        base = pl.idea.text or pl.title
        idea = Idea(modality=pl.idea.modality, text=f"{base}\n\nAjuste pedido: {text}", artifact=pl.idea.artifact)
        n, cur = 2, pl  # número da iteração = profundidade da cadeia (1ª, 2ª, 3ª…), não irmãs
        while cur.iteration_of:
            n, cur = n + 1, get_pipeline(cur.iteration_of)
        try:
            new = orch.create(idea, actor=actor, title=f"{pl.title.split(' · iteração')[0]} · iteração {n}"[:80],
                              iteration_of=pid)
        except TransitionError as e:
            raise conflict(e) from None
        factory.live.inherit(pid, new.id)  # antes de anotar a mensagem nova: ela não vira "herdada"
        if echo:
            factory.live.emit(pid, "message", role="user", text=text, by=actor, intent="change")
        factory.live.emit(new.id, "message", role="user", text=text, by=actor, iteration_of=pid, intent="change")
        files = factory.carry_workspace(pid, new.id)  # os arquivos aparecem já, não só depois do plano
        if files:
            factory.live.emit(new.id, "files", files=files)
        why = f" A anterior parou em: {pl.failure_reason}." if pl.failure_reason else ""
        factory.live.say(new.id, f"Iteração {n}: continuo do que já foi construído ({len(files)} arquivos), "
                                 f"com o seu ajuste.{why}")
        factory.live.say(pid, f"Abri a iteração {n} com o seu ajuste.", next_pipeline=new.id)
        start_run(new.id, actor)
        return new.id

    def deploy_info(pid: str) -> dict | None:
        dep = factory.deployer.deployments.get(pid)
        if dep is None:
            return None
        return {"alive": factory.deployer.alive(pid), "public_url": f"/ai/{hub.root(pid)}/"}

    def answer_question(pid: str, text: str) -> None:
        pl = get_pipeline(pid)
        pl._approvals = [a for a in orch.approvals(pid) if a.status == "pending"]
        ctx = assistant.context(pl, running=pid in factory.running, events=factory.live.events(pid),
                                files=factory.workspace_files(pid), deploy=deploy_info(pid), question=text,
                                read_file=lambda rel: factory.workspace_file(pid, rel))
        out, source = assistant.answer(factory.brain, ctx, text)
        factory.live.say(pid, out, answer=True, source=source)

    def flush_queue(pid: str) -> None:
        """Chamado quando o time para: ajustes que chegaram no meio do ciclo viram a próxima iteração."""
        items = queued().get(pid)
        if not items:
            return
        pl = orch.get(pid)
        if pl.terminal or pl.stage.value == "MONITOR":
            set_queued(pid, [])
            open_iteration(pid, "\n".join(f"- {t}" for t in items) if len(items) > 1 else items[0],
                           "polimata", echo=False)
        elif pl.stage.value == "APPROVAL":
            factory.live.say(pid, f"Tenho {len(items)} ajuste(s) na fila. Aprove para publicar esta versão e eu abro "
                                  "a próxima iteração com eles, ou rejeite e eu abro agora.")

    def on_idle(pid: str) -> None:
        try:
            if orch.get(pid).stage.value == "MONITOR":
                hub.record_live(pid)  # volta sozinha depois de restart; versões antigas da cadeia saem do ar
                bench.maybe_auto(hub.root(pid), pid)  # provas de mercado da versão nova (uma vez por versão)
        except Exception as e:  # noqa: BLE001
            store.audit("polimata", "record_live_error", pid, {"error": str(e)})
        loop = getattr(app.state, "loop", None)
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(lambda: _safe_flush(pid))

    def _safe_flush(pid: str) -> None:
        try:
            flush_queue(pid)
        except Exception as e:  # noqa: BLE001 — não derruba o laço
            store.audit("polimata", "queue_flush_error", pid, {"error": str(e)})

    factory.on_idle = on_idle
    app.state.ai_hub = hub
    app.state.market = market
    app.state.bench = bench
    from . import ai_routes

    ai_routes.mount(app, hub, operator=operator, viewer=viewer, get_pipeline=get_pipeline, audit=store.audit,
                    datasets=datasets, channels=channels, admin=admin, market=market, bench=bench)

    @app.post("/os/agente")
    async def agente(body: AgentIn, p: Principal = Depends(operator)):
        """Agente contínuo: trabalha sozinho, passo a passo, com o cérebro do OS, até concluir.

        Streaming SSE: um evento por passo {passo,texto,tokens,concluido,ultimo}, depois
        {fim,tokens_total} ou {erro}, e por fim [DONE]. O mesmo núcleo (agent.run_agent) que o
        agente do Abliterated; aqui o modelo é o cérebro próprio do OS (factory.brain).
        """
        from . import agent as agent_mod
        store.audit(p.name, "agente_run", "/os/agente", {"max_passos": body.max_passos})

        async def gen():
            if factory.brain is None:
                yield f"data: {json.dumps({'erro': 'nenhum modelo próprio configurado'}, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
                return
            it = agent_mod.run_agent(factory.brain.complete, body.objetivo, body.max_passos, body.max_tokens)
            total = 0
            try:
                while True:
                    ev = await asyncio.to_thread(next, it, None)
                    if ev is None:
                        break
                    total += ev.get("tokens") or 0
                    yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'fim': True, 'tokens_total': total}, ensure_ascii=False)}\n\n"
            except Exception as e:  # noqa: BLE001
                yield f"data: {json.dumps({'erro': f'{type(e).__name__}: {str(e)[:200]}'}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store", "x-accel-buffering": "no"})

    @app.post("/os/pipelines/{pid}/messages", status_code=202)
    async def message(pid: str, body: MessageIn, p: Principal = Depends(operator)):
        """Conversa com o Polímata em qualquer momento, sem interromper o time.

        Pergunta: respondida na hora com o estado real. Ajuste: ciclo encerrado → nova iteração;
        time trabalhando → fila (vira a próxima iteração quando o ciclo terminar).
        """
        pl = get_pipeline(pid)
        text = body.text.strip()
        kind = assistant.intent(text) if body.intent == "auto" else body.intent
        if kind == "question":
            factory.live.emit(pid, "message", role="user", text=text, by=p.name, intent="question")
            factory.live.emit(pid, "thinking", on=True)

            async def reply():
                try:
                    await asyncio.to_thread(answer_question, pid, text)
                finally:
                    factory.live.emit(pid, "thinking", on=False)

            asyncio.get_running_loop().create_task(reply())
            return {"pipeline_id": pid, "iteration": False, "intent": "question"}
        if pl.terminal or (pl.stage.value == "MONITOR" and pid not in factory.running):
            return {"pipeline_id": open_iteration(pid, text, p.name), "iteration": True, "intent": "change"}
        factory.live.emit(pid, "message", role="user", text=text, by=p.name, intent="change")
        items = queued().get(pid, []) + [text]
        set_queued(pid, items)
        stage = assistant.STAGE_PT.get(pl.stage.value, pl.stage.value)
        if pid in factory.running:
            factory.live.say(pid, f"Anotado na fila ({len(items)}). O time segue em {stage} sem parar; quando o ciclo "
                                  "terminar eu abro a próxima iteração com o ajuste, mantendo tudo que foi construído.",
                             queued=len(items))
        else:
            flush_queue(pid)
            if pl.stage.value != "APPROVAL":
                factory.live.say(pid, f"Anotado na fila ({len(items)}). Assim que este ciclo andar, o ajuste entra "
                                      "na próxima iteração.", queued=len(items))
        return {"pipeline_id": pid, "iteration": False, "intent": "change", "queued": len(items)}

    def _iterations(pid: str):
        for d in store.list_pipelines():
            if d.get("iteration_of") == pid:
                yield d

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

    @app.get("/os/pipelines/{pid}/heartbeat")
    def heartbeat_get(pid: str, _: Principal = Depends(viewer)):
        return _hb_status(pid)

    @app.put("/os/pipelines/{pid}/heartbeat")
    def heartbeat_set(pid: str, body: HeartbeatIn, p: Principal = Depends(operator)):
        get_pipeline(pid)
        hb.set_policy(pid, replicacao=body.replicacao, max_replicas=body.max_replicas)
        store.audit(p.name, "heartbeat.config", pid,
                    {"replicacao": body.replicacao, "max_replicas": body.max_replicas})
        return _hb_status(pid)

    @app.post("/os/pipelines/{pid}/heartbeat/terminate")
    def heartbeat_terminate(pid: str, body: KillIn = KillIn(reason="heartbeat"),
                            p: Principal = Depends(operator)):
        return view(_hb_terminate(pid, p.name, body.reason))

    @app.post("/os/pipelines/{pid}/heartbeat/replicate", status_code=201)
    def heartbeat_replicate(pid: str, body: ReplicateIn = ReplicateIn(),
                            p: Principal = Depends(operator)):
        return view(_hb_replicate(pid, p.name, body.rodar))

    # ---- Ações no mundo real (agente propõe → dono aprova) ----
    @app.get("/os/actions")
    def actions_list(status: str | None = None, _: Principal = Depends(viewer)):
        return {"kinds": actions.KINDS, "actions": acts.list(status)}

    @app.post("/os/actions", status_code=201)
    def actions_propose(body: ActionIn, request: Request, p: Principal = Depends(operator)):
        try:
            a = acts.propose(body.kind, body.params, p.name, body.pipeline_id)
        except actions.ActionError as e:
            raise HTTPException(422, str(e)) from None
        store.audit(p.name, "action.propose", a["id"], {"kind": body.kind, "pipeline_id": body.pipeline_id})
        noti = _notify_action(a, str(request.base_url))
        out = actions.ActionStore.public(a)
        out["notificacao"] = {"sent": noti["sent"], "reason": noti.get("reason")}
        return out

    @app.post("/os/actions/{aid}/approve")
    def actions_approve(aid: str, body: ActionDecisionIn = ActionDecisionIn(), t: str | None = None,
                        authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)):
        return _action_decider(aid, True, t, authorization, x_api_key, body.motivo)

    @app.post("/os/actions/{aid}/reject")
    def actions_reject(aid: str, body: ActionDecisionIn = ActionDecisionIn(), t: str | None = None,
                       authorization: str | None = Header(default=None), x_api_key: str | None = Header(default=None)):
        return _action_decider(aid, False, t, authorization, x_api_key, body.motivo)

    @app.post("/os/actions/{aid}/send-link")
    def actions_send_link(aid: str, request: Request, p: Principal = Depends(admin)):
        try:
            a = acts.get(aid)
        except actions.ActionError as e:
            raise HTTPException(404, str(e)) from None
        noti = _notify_action(a, str(request.base_url))
        return {"sent": noti["sent"], "reason": noti.get("reason"), "link": noti["link"], "channel": notifier.public_config()["channel"]}

    # página pública de aprovação/assinatura (autoriza pelo token do link — "magic link")
    @app.get("/os/actions/{aid}/review", response_class=HTMLResponse)
    def actions_review(aid: str, t: str | None = None):
        try:
            a = acts.get(aid)
        except actions.ActionError:
            return HTMLResponse(_review_html(None, "", "Ação não encontrada."), status_code=404)
        if not (t and a.get("token") and hmac.compare_digest(str(t), str(a["token"]))):
            return HTMLResponse(_review_html(None, "", "Link inválido ou expirado."), status_code=403)
        return HTMLResponse(_review_html(a, t))

    @app.post("/os/actions/{aid}/decide", response_class=HTMLResponse)
    def actions_decide_form(aid: str, t: str = Form(...), decisao: str = Form(...), motivo: str = Form(default="")):
        approve = decisao == "aprovar"
        try:
            a = _action_decider(aid, approve, t, None, None, motivo)
        except HTTPException as e:
            return HTMLResponse(_review_html(None, "", f"Não foi possível: {e.detail}"), status_code=e.status_code)
        verbo = "aprovada" if approve else "rejeitada"
        extra = ""
        if approve and a["kind"] == "enviar_cripto":
            extra = "Agora assine a transação na sua carteira para concluir o envio."
        return HTMLResponse(_review_html(a, t, f"Ação {verbo}. {extra}".strip(), done=True))

    @app.get("/os/notify")
    def notify_get(_: Principal = Depends(admin)):
        return notifier.public_config()

    @app.put("/os/notify")
    def notify_set(body: dict, p: Principal = Depends(admin)):
        cfg = notifier.set_config(body or {})
        store.audit(p.name, "notify.config", cfg.get("channel", "off"), {"configured": cfg.get("configured")})
        return cfg

    @app.post("/os/notify/test")
    def notify_test(p: Principal = Depends(admin)):
        try:
            r = notifier.send("Binary AI OS — teste", "Teste de notificação do dono. Se você recebeu, está tudo certo.")
        except notify.NotifyError as e:
            raise HTTPException(400, str(e)) from None
        store.audit(p.name, "notify.test", r.get("channel", "?"), {})
        return r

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

    # ------------------------------------ MCP remoto (Polímata + Forja) para o Claude
    from . import os_mcp

    def _stage_pt(pl) -> str:
        return assistant.STAGE_PT.get(pl.stage.value, pl.stage.value)

    def _pl_line(pl) -> str:
        pend = [a for a in orch.approvals(pl.id) if a.status == "pending"]
        flags = []
        if pl.id in factory.running:
            flags.append("rodando")
        if pl.terminal:
            flags.append("encerrada")
        if pend:
            flags.append(f"{len(pend)} aprovação(ões) pendente(s)")
        tail = f" ({', '.join(flags)})" if flags else ""
        return f"• {pl.id} — {pl.title} — {_stage_pt(pl)}{tail}"

    def _pl_detail(pl) -> str:
        lines = [f"IA {pl.id} — {pl.title}", f"Estágio: {_stage_pt(pl)} ({pl.stage.value})"]
        lines.append("Rodando agora: sim" if pl.id in factory.running else "Rodando agora: não")
        if pl.failure_reason:
            lines.append(f"Motivo da parada: {pl.failure_reason}")
        dep = deploy_info(pl.id)
        if dep:
            lines.append(f"No ar: {'sim' if dep['alive'] else 'não'} — {dep['public_url']}")
        pend = [a for a in orch.approvals(pl.id) if a.status == "pending"]
        if pend:
            lines.append("Aprovações pendentes:")
            for a in pend:
                lines.append(f"  - {a.id}: {a.kind}" + (f" — {a.details}" if a.details else ""))
        msgs = [e for e in factory.live.events(pl.id) if e.get("type") == "message" and e.get("text")]
        if msgs:
            lines.append("Últimas mensagens:")
            for e in msgs[-12:]:
                who = {"user": "você", "polimata": "Polímata"}.get(e.get("role"), e.get("role") or "?")
                lines.append(f"  [{who}] {e['text'][:400]}")
        return "\n".join(lines)

    class _OsExecutor:
        """Executa as ferramentas do MCP reaproveitando a orquestração, a fábrica e a Forja já montadas."""

        def __init__(self, principal: Principal):
            self.p = principal

        @staticmethod
        def _pl(pid: str):
            try:
                return orch.get(pid)
            except KeyError:
                raise os_mcp.ToolError("pipeline não encontrado")

        def status(self) -> str:
            pls = orch.list()
            by_stage: dict[str, int] = {}
            for pl in pls:
                by_stage[_stage_pt(pl)] = by_stage.get(_stage_pt(pl), 0) + 1
            pend = [a for a in orch.approvals() if a.status == "pending"]
            jobs = cpu_forja().list() if hasattr(forja, "list") else []
            jstat: dict[str, int] = {}
            for j in jobs:
                jstat[j.status] = jstat.get(j.status, 0) + 1
            out = ["Fábrica Binary AI OS (Polímata + Forja)",
                   f"IAs/pipelines: {len(pls)}" + (" — " + ", ".join(f"{k}: {v}" for k, v in by_stage.items()) if by_stage else ""),
                   f"Rodando agora: {len(factory.running)}",
                   f"Aprovações pendentes: {len(pend)}" + (" (" + ", ".join(a.pipeline_id for a in pend[:10]) + ")" if pend else ""),
                   f"Jobs da Forja: {len(jobs)}" + (" — " + ", ".join(f"{k}: {v}" for k, v in jstat.items()) if jstat else " (Forja desligada neste nó)" if not hasattr(forja, "list") else ""),
                   f"Kill switch global: {'LIGADO (nada roda)' if getattr(orch, 'global_killed', False) else 'desligado'}",
                   f"Modelo próprio (cérebro): {factory.brain.name if factory.brain else 'nenhum configurado'}"]
            return "\n".join(out)

        def list_pipelines(self) -> str:
            pls = orch.list()
            if not pls:
                return "Nenhuma IA ainda. Use 'criar_ia' para começar."
            return "\n".join(_pl_line(pl) for pl in pls)

        def pipeline(self, pid: str) -> str:
            return _pl_detail(self._pl(pid))

        def create_ia(self, ideia: str, nome: str | None) -> str:
            idea = Idea(text=ideia.strip())
            try:
                pl = orch.create(idea, actor=self.p.name, title=((nome or "").strip()[:80] or None))
            except TransitionError as e:
                raise os_mcp.ToolError("; ".join(e.problems))
            factory.live.emit(pl.id, "message", role="user", text=idea.text, by=self.p.name)
            return (f"IA criada: {pl.id} — {pl.title}\nEstágio: {_stage_pt(pl)}.\n"
                    f"Agora use 'rodar' com pipeline_id={pl.id} para o Polímata trabalhar.")

        def run(self, pid: str) -> str:
            pl = self._pl(pid)
            if pl.terminal:
                raise os_mcp.ToolError(f"pipeline encerrado em {pl.stage.value}")
            if pid in factory.running:
                raise os_mcp.ToolError("já está rodando")
            try:
                start_run(pid, self.p.name)
            except HTTPException as e:
                raise os_mcp.ToolError(str(e.detail))
            return f"Polímata trabalhando em {pid} (em segundo plano). Acompanhe com 'ver_pipeline'."

        def decide(self, pid: str, approve: bool, approval_id: str | None, motivo: str | None) -> str:
            self._pl(pid)
            try:
                a = orch.decide(pid, approve, actor=self.p.name, approval_id=approval_id, reason=motivo or "")
            except TransitionError as e:
                raise os_mcp.ToolError("; ".join(e.problems))
            if not approve:
                on_idle(pid)
            verbo = "aprovada" if approve else "rejeitada"
            return f"Etapa {verbo} ({a.kind}, id={a.id}) no pipeline {pid}.\n" + _pl_detail(orch.get(pid))

        def kill(self, pid: str, motivo: str | None) -> str:
            self._pl(pid)
            pl = orch.kill(pid, actor=self.p.name, reason=(motivo or "kill switch"))
            return f"Pipeline {pid} interrompido ({pl.stage.value})."

        def heartbeat(self, pid: str, ligar, max_replicas) -> str:
            self._pl(pid)
            if ligar is not None or max_replicas is not None:
                hb.set_policy(pid, replicacao=ligar, max_replicas=max_replicas)
                store.audit(self.p.name, "heartbeat.config", pid,
                            {"replicacao": ligar, "max_replicas": max_replicas})
            st = _hb_status(pid)
            pol = st["politica"]
            return ("\n".join([
                f"Heartbeat de {pid}:",
                f"• Replicação: {'ligada' if pol['replicacao'] else 'desligada'} "
                f"(usadas {len(pol['replicas'])}/{pol['max_replicas']})",
                f"• Réplicas: {', '.join(pol['replicas']) or '—'}",
                f"• Réplica de: {pol['replica_de'] or '—'}",
                f"• Pode replicar agora: {'sim' if st['pode_replicar'] else 'não — ' + st['motivo']}",
            ]))

        def replicar(self, pid: str, rodar) -> str:
            self._pl(pid)
            try:
                new = _hb_replicate(pid, self.p.name, bool(rodar))
            except HTTPException as e:
                raise os_mcp.ToolError(str(e.detail))
            return (f"Réplica criada: {new.id} — {new.title}." +
                    (" Já está trabalhando." if rodar else " Use 'rodar' para ela começar."))

        def encerrar_se(self, pid: str, motivo: str | None) -> str:
            self._pl(pid)
            pl = _hb_terminate(pid, self.p.name, motivo)
            return f"Agente {pid} encerrou a própria execução ({pl.stage.value})."

        def _propor(self, kind: str, params: dict, pipeline_id: str | None) -> str:
            if pipeline_id:
                self._pl(pipeline_id)
            try:
                a = acts.propose(kind, params, self.p.name, pipeline_id)
            except actions.ActionError as e:
                raise os_mcp.ToolError(str(e))
            store.audit(self.p.name, "action.propose", a["id"], {"kind": kind, "pipeline_id": pipeline_id})
            noti = _notify_action(a)
            aviso = ("Link de aprovação enviado ao dono por " + notifier.public_config()["channel"] + "."
                     if noti["sent"] else "O dono aprova no console (" + str(noti.get("reason", "")) + ").")
            return (f"Proposta criada: {a['id']} — {a['rotulo']}.\n"
                    f"Pendente de APROVAÇÃO do dono (nada acontece no mundo real até ele aprovar). {aviso}\n"
                    f"Parâmetros: {json.dumps(params, ensure_ascii=False)}")

        def contratar_humano(self, tarefa, orcamento, prazo, marketplace, pipeline_id) -> str:
            params = {"tarefa": tarefa, "orcamento": orcamento, "prazo": prazo,
                      "marketplace": marketplace or "a definir pelo dono"}
            return self._propor("contratar_humano", {k: v for k, v in params.items() if v is not None}, pipeline_id)

        def enviar_cripto(self, moeda, endereco, valor, pipeline_id) -> str:
            return self._propor("enviar_cripto",
                                 {"moeda": moeda, "endereco": endereco, "valor": valor}, pipeline_id)

        def gastar_cartao(self, valor, descricao, pipeline_id) -> str:
            return self._propor("gastar_cartao", {"valor": valor, "descricao": descricao}, pipeline_id)

        def escalar(self, instancias, regiao, pipeline_id) -> str:
            params = {"instancias": instancias, "regiao": regiao}
            return self._propor("escalar", {k: v for k, v in params.items() if v is not None}, pipeline_id)

        def acoes(self, status) -> str:
            lst = acts.list(status)
            if not lst:
                return "Nenhuma ação na fila." if not status else f"Nenhuma ação '{status}'."
            linhas = []
            for a in lst[:30]:
                linhas.append(f"• {a['id']} — {a['rotulo']} — {a['status']}"
                              + (f" (pipeline {a['pipeline_id']})" if a.get("pipeline_id") else "")
                              + f" — {json.dumps(a.get('params', {}), ensure_ascii=False)}")
            return "\n".join(linhas)

        def talk(self, pid: str, texto: str, intencao: str) -> str:
            pl = self._pl(pid)
            text = texto.strip()
            kind = assistant.intent(text) if intencao == "auto" else intencao
            if kind == "question":
                factory.live.emit(pid, "message", role="user", text=text, by=self.p.name, intent="question")
                factory.live.emit(pid, "thinking", on=True)

                async def reply():
                    try:
                        await asyncio.to_thread(answer_question, pid, text)
                    finally:
                        factory.live.emit(pid, "thinking", on=False)

                asyncio.get_running_loop().create_task(reply())
                return "Pergunta enviada. O time segue sem parar; a resposta aparece em 'ver_pipeline' em instantes."
            if pl.terminal or (pl.stage.value == "MONITOR" and pid not in factory.running):
                new_id = open_iteration(pid, text, self.p.name)
                return f"Ajuste aceito: abri a próxima iteração {new_id}, continuando de tudo que já foi construído."
            factory.live.emit(pid, "message", role="user", text=text, by=self.p.name, intent="change")
            items = queued().get(pid, []) + [text]
            set_queued(pid, items)
            if pid not in factory.running:
                flush_queue(pid)
            return (f"Ajuste anotado na fila ({len(items)}). Quando o ciclo atual terminar, entra na próxima "
                    "iteração mantendo tudo que foi construído.")

        def train(self, pipeline_id, tema, nome, sistema, n) -> str:
            f = cpu_forja()
            recipe: dict = {"name": nome, "topic": tema, "system": sistema, "examples": [], "documents": [],
                            "n": 24 if n is None else int(n), "min_gain": 0.0}
            if pipeline_id:
                pl = self._pl(pipeline_id)
                recipe["topic"] = recipe.get("topic") or pl.idea.text or pl.title
                recipe["name"] = recipe.get("name") or pl.title.split(" · iteração")[0]
                factory.live.emit(pl.id, "message", role="user", text="Ensinar esta IA na Forja.", by=self.p.name)
                recipe["data_sources"] = datasets.manifest(hub.root(pl.id))
                mat = datasets.sample(hub.root(pl.id))
                if mat["examples"] or mat["documents"]:
                    recipe["examples"] = recipe["examples"] + [{"prompt": e["prompt"], "response": e.get("response", "")}
                                                               for e in mat["examples"]]
                    recipe["documents"] = [{"text": d["text"]} for d in mat["documents"]]
            if not recipe.get("topic") and not recipe.get("examples"):
                raise os_mcp.ToolError("informe o tema (tema) ou ligue a um pipeline com dados")
            store.audit(self.p.name, "forja.submit", pipeline_id or "-", {"name": recipe.get("name"), "n": recipe["n"]})
            job = f.submit_recipe(recipe, pipeline_id=pipeline_id)
            return f"Job da Forja criado: {job.id} (status: {job.status}). Acompanhe com 'forja_status'."

        def forja(self, job_id: str | None) -> str:
            f = cpu_forja()
            if job_id:
                try:
                    j = f.get(job_id)
                except KeyError:
                    raise os_mcp.ToolError("job não encontrado")
                d = job_view(j, full=True)
                lines = [f"Job {j.id} — {j.name}", f"Status: {j.status} · etapa: {j.stage}"]
                if j.message:
                    lines.append(f"Mensagem: {j.message}")
                if d.get("log"):
                    lines.append("Fim do log:")
                    lines += [f"  {x}" for x in d["log"][-20:]]
                return "\n".join(lines)
            jobs = f.list()
            if not jobs:
                return "Nenhum job na Forja ainda. Use 'treinar_na_forja'."
            return "\n".join(f"• {j.id} — {j.name} — {j.status} ({j.stage})" for j in jobs)

        def models(self) -> str:
            d = models.describe()
            ms = d.get("models", d) if isinstance(d, dict) else d
            if isinstance(ms, list):
                return "\n".join(f"• {m.get('id', '?')} — {m.get('family', m.get('endpoint', ''))}"
                                 for m in ms) or "Catálogo vazio."
            return json.dumps(d, ensure_ascii=False)[:4000]

    def mcp_auth(authorization: str | None = Header(default=None),
                 x_api_key: str | None = Header(default=None)) -> Principal:
        """Operador via Authorization: Bearer (conector do Claude) ou x-api-key. Dependência do FastAPI."""
        key = x_api_key
        if not key and authorization and authorization.lower().startswith("bearer "):
            key = authorization[7:].strip()
        p = lookup(key)
        if p is None:
            raise HTTPException(401, "chave de operador ausente ou inválida")
        if ROLE_RANK[p.role] < ROLE_RANK["operator"]:
            raise HTTPException(403, "requer papel operador")
        return p

    @app.post("/os/mcp/rpc")
    async def os_mcp_rpc(request: Request, p: Principal = Depends(mcp_auth)):
        try:
            payload = await request.json()
        except Exception:  # noqa: BLE001
            return JSONResponse(os_mcp._err(None, -32700, "JSON inválido."), status_code=400)
        ex = _OsExecutor(p)
        if isinstance(payload, list):
            out = [r for r in (os_mcp.handle(item, ex) for item in payload) if r is not None]
            return JSONResponse(out) if out else Response(status_code=202)
        resp = os_mcp.handle(payload, ex)
        if resp is None:
            return Response(status_code=202)
        return JSONResponse(resp)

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

    # ------------------------------------------------------------------ Forja (ensinar IAs próprias)
    def cpu_forja():
        if not hasattr(forja, "list"):
            raise HTTPException(409, "Forja não conectada neste servidor (BAIOS_FORJA=cpu liga a Forja em CPU)")
        return forja

    def job_view(j, full: bool = False) -> dict:
        from dataclasses import asdict
        d = asdict(j)
        if full:
            jd = cpu_forja().job_dir(j)
            log = jd / "forja.log"
            d["log"] = log.read_text().splitlines()[-200:] if log.exists() else []
            for tag in ("eval_before", "eval_after"):
                f = jd / "out" / f"{tag}.json"
                d[tag] = json.loads(f.read_text())["rows"][:8] if f.exists() else []
        return d

    @app.get("/os/forja/jobs")
    def forja_jobs(_: Principal = Depends(viewer)):
        return [job_view(j) for j in cpu_forja().list()]

    @app.get("/os/forja/jobs/{job_id}")
    def forja_job(job_id: str, _: Principal = Depends(viewer)):
        try:
            return job_view(cpu_forja().get(job_id), full=True)
        except KeyError:
            raise HTTPException(404, "job não encontrado") from None

    @app.post("/os/forja/jobs", status_code=202)
    def forja_submit(body: ForjaIn, p: Principal = Depends(operator)):
        f = cpu_forja()
        recipe = body.model_dump(exclude={"pipeline_id"})
        if body.pipeline_id:
            pl = get_pipeline(body.pipeline_id)
            recipe["topic"] = recipe.get("topic") or pl.idea.text or pl.title
            recipe["name"] = recipe.get("name") or pl.title.split(" · iteração")[0]
            factory.live.emit(pl.id, "message", role="user", text="Ensinar esta IA na Forja.", by=p.name)
            # de onde vêm os dados (origem, licença, peso): vai com o modelo para o Abliterated
            recipe["data_sources"] = datasets.manifest(hub.root(pl.id))
            mat = datasets.sample(hub.root(pl.id))  # dados do dono, com peso
            if mat["examples"] or mat["documents"]:
                recipe["examples"] = recipe["examples"] + [{"prompt": e["prompt"], "response": e.get("response", "")}
                                                           for e in mat["examples"]]
                recipe["documents"] = [{"text": d["text"]} for d in mat["documents"]]
                factory.live.say(pl.id, f"Vou ensinar com os seus dados: {len(mat['examples'])} exemplos e "
                                        f"{len(mat['documents'])} trechos de conhecimento, já com os pesos que você deu.")
        if not recipe.get("topic") and not recipe.get("examples"):
            raise HTTPException(422, "informe o tema (topic) ou exemplos")
        store.audit(p.name, "forja.submit", body.pipeline_id or "-", {"name": recipe.get("name"), "n": body.n})
        job = f.submit_recipe(recipe, pipeline_id=body.pipeline_id)
        return {"job_id": job.id, "status": job.status}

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


def _review_html(a: dict | None, token: str, msg: str = "", done: bool = False) -> str:
    """Página isolada (tema escuro) para o dono aprovar/assinar pelo link do WhatsApp/e-mail."""
    e = _html.escape
    head = ("<!doctype html><html lang=pt-BR><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>Binary AI OS · Aprovação</title><style>"
            "body{margin:0;background:#07160f;color:#e8f5ee;font-family:'Inter Tight',system-ui,sans-serif;"
            "display:flex;min-height:100vh;align-items:center;justify-content:center;padding:24px}"
            ".card{background:#0e241a;border:1px solid #1d4a37;border-radius:20px;max-width:520px;width:100%;padding:28px 26px}"
            ".bd{font:600 11px/1 'JetBrains Mono',monospace;letter-spacing:.14em;color:#6fe7c0;"
            "border:1px solid #2a6a4e;border-radius:999px;padding:7px 12px;display:inline-block}"
            "h1{font-size:26px;margin:16px 0 4px;font-weight:600}.sub{color:#9ec9b4;margin:0 0 18px}"
            ".kv{font-size:14px;margin:4px 0;color:#cfeeDD}.kv b{color:#fff}"
            ".row{display:flex;gap:10px;margin-top:22px;flex-wrap:wrap}"
            "button{flex:1;min-width:140px;border:0;border-radius:12px;padding:14px;font-size:15px;font-weight:600;cursor:pointer}"
            ".ok{background:#49e2a6;color:#06231a}.no{background:transparent;color:#e8f5ee;border:1px solid #2a6a4e}"
            "a{color:#6fe7c0}.note{background:#13311f;border:1px solid #2a6a4e;border-radius:12px;padding:12px;margin:16px 0;font-size:14px}"
            "textarea{width:100%;box-sizing:border-box;background:#07160f;color:#e8f5ee;border:1px solid #2a6a4e;"
            "border-radius:10px;padding:10px;margin-top:14px;font-family:inherit}</style></head><body><div class=card>"
            "<span class=bd>BINARY AI OS · AÇÃO NO MUNDO REAL</span>")
    if a is None:
        return head + f"<h1>{e(msg or 'Link inválido')}</h1><p class=sub>Peça um novo link no console.</p></div></body></html>"
    rows = "".join(f"<div class=kv><b>{e(str(k))}:</b> {e(str(v))}</div>" for k, v in (a.get("params") or {}).items())
    body = [head, f"<h1>{e(a.get('rotulo', a.get('kind', '')))}</h1>",
            f"<p class=sub>Proposta por {e(str(a.get('proposta_por') or '—'))} · {e(a.get('id', ''))}</p>", rows]
    mk = (a.get("params") or {}).get("marketplace_url")
    if mk:
        body.append(f"<div class=note>Candidatos no marketplace: <a href='{e(str(mk))}' target=_blank rel=noopener>abrir no Fiverr ↗</a></div>")
    if a.get("kind") == "enviar_cripto" and not done:
        body.append("<div class=note>Ao aprovar, você ainda assina a transação na sua carteira para concluir o envio.</div>")
    if msg:
        body.append(f"<div class=note>{e(msg)}</div>")
    if not done and a.get("status") == "pending":
        body.append(
            f"<form method=post action='/os/actions/{e(a.get('id', ''))}/decide'>"
            f"<input type=hidden name=t value='{e(token)}'>"
            "<textarea name=motivo rows=2 placeholder='Motivo (opcional)'></textarea>"
            "<div class=row>"
            "<button class=ok name=decisao value=aprovar>Aprovar</button>"
            "<button class=no name=decisao value=rejeitar>Rejeitar</button>"
            "</div></form>")
    elif not done:
        body.append(f"<p class=sub>Esta ação já está <b>{e(a.get('status', ''))}</b>.</p>")
    body.append("</div></body></html>")
    return "".join(body)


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
