"""Contas de cliente, console e painel do operador da Binary AI OS · Abliterated.

- Conta como no Mullvad: um número de 16 dígitos, sem email nem senha (`POST /account/create`).
  O servidor guarda só um HMAC do número; quem perde o número perde a conta. Aberto por padrão
  (`ABLIT_ANON_SIGNUP=0` fecha). Contas com email + senha (scrypt) continuam, criadas pelo operador.
- Login: número da conta ou email + senha. Sessão por cookie httpOnly, SameSite=Strict; rotas que mudam
  estado exigem também o header `x-bx-csrf: 1` (navegador não manda header próprio entre sites
  sem preflight).
- Modo privado por padrão: cadastro fechado (`ABLIT_SIGNUP_OPEN=0`); o operador cria as contas.
- Carteira por conta: chaves criadas pelo cliente debitam o saldo da conta.
- Pagamento: cartão, Bitcoin e Monero (app/payments.py). Sem provedor configurado, a recarga vira
  pedido e o operador credita à mão.
- Playground: usa uma chave da própria conta; o texto não é gravado (mesma regra da API).
"""


import hashlib
import hmac
import json
import re
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

MICRO = 1_000_000
SESSION_DAYS = 14
TERMS_VERSION = "2026-12-05"
WEB = Path(__file__).resolve().parent.parent / "web"
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return h.hex(), salt.hex()


def check_password(password: str, pw_hash: str, salt_hex: str) -> bool:
    h, _ = hash_password(password, bytes.fromhex(salt_hex))
    return hmac.compare_digest(h, pw_hash)


class SignupIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=256)
    accept_terms: bool
    over_18: bool


class LoginIn(BaseModel):
    email: str | None = Field(default=None, max_length=254)
    password: str | None = Field(default=None, max_length=256)
    account: str | None = Field(default=None, max_length=40)


class CreateAccountIn(BaseModel):
    accept_terms: bool
    over_18: bool


class CustomerKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    project: str = Field(default="default", max_length=80)
    models: list[str] | None = None
    rpm: int = Field(default=60, ge=1, le=600)


class PlaygroundIn(BaseModel):
    key_id: str
    model: str
    messages: list[dict] = Field(min_length=1, max_length=50)
    max_tokens: int = Field(default=512, ge=1, le=8192)
    temperature: float | None = Field(default=None, ge=0, le=2)
    prompt_id: str | None = None
    variables: dict[str, str] | None = None
    collection_ids: list[str] | None = Field(default=None, max_length=20)
    rag_top_k: int | None = Field(default=None, ge=1, le=12)
    stream: bool = False


class HistoryIn(BaseModel):
    enabled: bool


class TopUpRequestIn(BaseModel):
    usd: float = Field(ge=5, le=10_000)


class AdminAccountIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=12, max_length=256)
    credits_usd: float = Field(default=0, ge=0, le=1_000_000)


class AmountIn(BaseModel):
    usd: float = Field(gt=0, le=1_000_000)


def mount(app: FastAPI, *, store, models: dict, run_chat, require_admin, load_key, policy_model, patch_model,
          chat_model, env, data_dir: Path) -> None:
    store.db.executescript("""
        CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, email TEXT UNIQUE, pw_hash TEXT, pw_salt TEXT,
          credits_micro INTEGER DEFAULT 0, active INTEGER DEFAULT 1, terms_version TEXT, over_18 INTEGER,
          created REAL);
        CREATE TABLE IF NOT EXISTS sessions (token_sha256 TEXT PRIMARY KEY, user_id TEXT, created REAL, expires REAL);
        CREATE TABLE IF NOT EXISTS topups (id TEXT PRIMARY KEY, user_id TEXT, usd REAL, status TEXT, created REAL,
          decided REAL);
    """)
    cols = {r[1] for r in store.db.execute("PRAGMA table_info(users)")}
    for col in ("acct_hash", "acct_last4"):
        if col not in cols:
            store.db.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT")
    for col in ("usage_history", "spent_micro"):  # sem logs: histórico só por opt-in; gasto como total corrente
        if col not in cols:
            store.db.execute(f"ALTER TABLE users ADD COLUMN {col} INTEGER DEFAULT 0")
    store.db.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_acct ON users(acct_hash)")
    store.db.commit()
    pepper_file = data_dir / "account_pepper"
    if not pepper_file.exists():
        pepper_file.write_bytes(secrets.token_bytes(32))
        pepper_file.chmod(0o600)
    pepper = pepper_file.read_bytes()
    signup_open = env.get("ABLIT_SIGNUP_OPEN", "0") == "1"
    anon_signup = env.get("ABLIT_ANON_SIGNUP", "1") == "1"
    created: dict[str, deque] = defaultdict(deque)
    secure_cookie = env.get("ABLIT_COOKIE_SECURE", "0") == "1"
    signup_credit = int(round(float(env.get("ABLIT_SIGNUP_CREDIT_USD", "0")) * MICRO))
    fails: dict[str, deque] = defaultdict(deque)

    # ------------------------------------------------------------- sessão
    def current_user(bx_session: str | None = Cookie(default=None)) -> dict:
        if not bx_session:
            raise HTTPException(401, {"code": "not_logged_in"})
        rows = store.q("SELECT u.id, u.email, u.credits_micro, u.active, u.created, u.acct_last4, "
                       "COALESCE(u.usage_history, 0), COALESCE(u.spent_micro, 0) FROM sessions s "
                       "JOIN users u ON u.id = s.user_id WHERE s.token_sha256=? AND s.expires > ?",
                       (_sha(bx_session), time.time()))
        if not rows or not rows[0][3]:
            raise HTTPException(401, {"code": "not_logged_in"})
        r = rows[0]
        return {"id": r[0], "email": r[1], "credits": r[2], "created": r[4], "last4": r[5], "history": bool(r[6]),
                "spent": r[7]}

    def csrf(x_bx_csrf: str | None = Header(default=None)):
        if x_bx_csrf != "1":
            raise HTTPException(403, {"code": "csrf", "message": "header x-bx-csrf ausente"})

    def start_session(resp: Response, user_id: str) -> None:
        token = secrets.token_urlsafe(32)
        store.q("INSERT INTO sessions VALUES (?,?,?,?)",
                (_sha(token), user_id, time.time(), time.time() + SESSION_DAYS * 86400))
        resp.set_cookie("bx_session", token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict",
                        secure=secure_cookie, path="/")

    def create_user(email: str, password: str, credits: int, over_18: bool) -> str:
        email = email.strip().lower()
        if not EMAIL_RE.match(email):
            raise HTTPException(422, {"code": "bad_email"})
        if store.q("SELECT 1 FROM users WHERE email=?", (email,)):
            raise HTTPException(409, {"code": "email_taken"})
        pw, salt = hash_password(password)
        uid = "usr_" + secrets.token_hex(6)
        store.q("INSERT INTO users (id, email, pw_hash, pw_salt, credits_micro, terms_version, over_18, created) "
                "VALUES (?,?,?,?,?,?,?,?)", (uid, email, pw, salt, credits, TERMS_VERSION, int(over_18), time.time()))
        if credits:
            store.q("INSERT INTO ledger VALUES (?,?,?,?,?)", (time.time(), uid, "topup", credits, "abertura"))
        return uid

    def acct_hash(number: str) -> str:
        return hmac.new(pepper, number.encode(), hashlib.sha256).hexdigest()

    def client_ip(request: Request) -> str:
        fwd = request.headers.get("x-forwarded-for", "")
        return fwd.split(",")[0].strip() or (request.client.host if request.client else "")

    def throttle(key: str) -> None:
        now = time.monotonic()
        w = fails[key]
        while w and now - w[0] > 900:
            w.popleft()
        if len(w) >= 5:
            raise HTTPException(429, {"code": "too_many_attempts", "message": "tente de novo em 15 minutos"})

    # ------------------------------------------------------------- público
    @app.get("/public/info")
    def public_info():
        return {"signup_open": signup_open, "anon_signup": anon_signup, "terms_version": TERMS_VERSION}

    @app.get("/public/models")
    def public_models():
        return [{"id": mid, "name": m.get("name", mid), "aliases": m.get("aliases", []),
                 "description": m.get("description", ""), "status": m.get("status"), "kind": m.get("kind"),
                 "pricing_usd_per_mtok": m["price"]}
                for mid, m in models.items() if not m.get("forja")]  # comunidade fica em /public/community

    @app.get("/public/transparency")
    def public_transparency():
        """Transparência honesta sobre logs e privacidade. Sem promessa de hardware (TEE) que não temos.

        Os fatos verificáveis (sem log por pedido, histórico opt-in, conta sem identificação) saem do
        código; os links apontam para os arquivos exatos no repositório público. `commit` só aparece se
        o deploy injetar ABLIT_COMMIT — nunca inventamos um."""
        repo = env.get("ABLIT_REPO_URL", "https://github.com/Binaryxz/Internet_Real_AI_Data_Center").rstrip("/")
        commit = env.get("ABLIT_COMMIT") or None
        tree = f"{repo}/blob/{commit}" if commit else f"{repo}/blob/deploy"
        return {
            "no_logs": True,
            "per_request_logging_default": False,
            "anon_accounts": anon_signup,
            "tee": False,
            "tee_note": ("Não usamos TEE nem atestação de hardware: seria uma promessa que não podemos provar. "
                         "A garantia aqui é outra — o código é público e auditável, e o que guardamos (abaixo) "
                         "é mínimo por desenho, não por confiança."),
            "retained": [
                "Saldo de cada chave e conta (um número).",
                "Gasto acumulado por chave e por conta (um número).",
                "Totais anônimos por dia e por modelo (usage_daily: sem chave, conta, hora ou IP).",
                "Só se a conta PEDIR: prompts salvos, bases de RAG e histórico por pedido (desligar apaga).",
                "Recargas e pagamentos (são registros financeiros).",
                "Chave de API que o servidor não reconhece: hash, começo e fim da chave, dia e número de tentativas, por até "
                "30 dias, para reativar clientes se os dados se perderem. Sem IP, hora ou conteúdo.",
                "Cópia de segurança criptografada dos dados desta lista, feita de hora em hora num repositório privado no "
                "GitHub, para as contas não sumirem se o servidor mudar de máquina. O que você apaga some do servidor na "
                "hora e das cópias em até 15 dias. O texto das tarefas longas não entra na cópia.",
                "Tarefas longas que a conta criar: o texto fica enquanto a tarefa existe, para ela poder continuar. O pedido "
                "some quando conclui; o resultado, no prazo escolhido (padrão 24 h) ou quando a conta apaga.",
            ],
            "not_retained": [
                "O conteúdo dos pedidos e das respostas (padrão: nada é guardado; a exceção são as tarefas longas).",
                "IP, hora exata e user-agent por pedido.",
                "Qualquer ligação entre um pedido e uma pessoa.",
            ],
            "operator_can_see": ("A rede (o provedor do nó no Flux) vê a conexão acontecer — isso nenhum servidor "
                                 "esconde. O conteúdo vai cifrado (HTTPS). Para esconder também a conexão, use VPN ou Tor."),
            "repo_url": repo,
            "commit": commit,
            "source_files": [
                {"path": "services/abliterated_api/app/main.py", "what": "roteamento, cobrança e a gravação só de totais anônimos (usage_daily)",
                 "url": f"{tree}/services/abliterated_api/app/main.py"},
                {"path": "services/abliterated_api/app/accounts.py", "what": "contas (inclusive sem identificação) e o opt-in de histórico que, ao desligar, apaga",
                 "url": f"{tree}/services/abliterated_api/app/accounts.py"},
                {"path": "deploy/orbit/start.sh", "what": "subida do servidor e filtragem das linhas de log por pedido do motor",
                 "url": f"{tree}/deploy/orbit/start.sh"},
            ],
        }

    # ------------------------------------------------------------- conta
    @app.post("/account/signup", dependencies=[Depends(csrf)], status_code=201)
    def signup(body: SignupIn, response: Response):
        if not signup_open:
            raise HTTPException(403, {"code": "signup_closed", "message": "cadastro fechado: peça acesso ao operador"})
        if not (body.accept_terms and body.over_18):
            raise HTTPException(422, {"code": "terms_required"})
        uid = create_user(body.email, body.password, signup_credit, True)
        start_session(response, uid)
        return {"id": uid}

    @app.post("/account/create", dependencies=[Depends(csrf)], status_code=201)
    def create_account(body: CreateAccountIn, request: Request, response: Response):
        """Conta sem email: devolve o número uma única vez."""
        if not anon_signup:
            raise HTTPException(403, {"code": "signup_closed", "message": "cadastro fechado: peça acesso ao operador"})
        if not (body.accept_terms and body.over_18):
            raise HTTPException(422, {"code": "terms_required"})
        now = time.monotonic()
        for k, limit in ((client_ip(request), 10), ("*", 300)):  # por IP e no total, por hora
            w = created[k]
            while w and now - w[0] > 3600:
                w.popleft()
            if len(w) >= limit:
                raise HTTPException(429, {"code": "too_many_accounts", "message": "muitas contas criadas; tente mais tarde"})
        number = "".join(secrets.choice("0123456789") for _ in range(16))
        uid = "usr_" + secrets.token_hex(6)
        store.q("INSERT INTO users (id, email, credits_micro, terms_version, over_18, created, acct_hash, acct_last4) "
                "VALUES (?,?,?,?,?,?,?,?)", (uid, None, signup_credit, TERMS_VERSION, 1, time.time(),
                                             acct_hash(number), number[-4:]))
        if signup_credit:
            store.q("INSERT INTO ledger VALUES (?,?,?,?,?)", (time.time(), uid, "topup", signup_credit, "abertura"))
        for k in (client_ip(request), "*"):
            created[k].append(now)
        start_session(response, uid)
        return {"id": uid, "account": " ".join(number[i:i + 4] for i in range(0, 16, 4)),
                "note": "anote o número: é a única forma de entrar e não dá para recuperar"}

    @app.post("/account/login", dependencies=[Depends(csrf)])
    def login(body: LoginIn, request: Request, response: Response):
        if body.account is not None:
            number = re.sub(r"\D", "", body.account)
            tkey = f"acct|{client_ip(request)}"
            throttle(tkey)
            rows = store.q("SELECT id, active FROM users WHERE acct_hash=?", (acct_hash(number),)) \
                if len(number) == 16 else []
            if not rows or not rows[0][1]:
                fails[tkey].append(time.monotonic())
                raise HTTPException(401, {"code": "bad_account"})
            fails.pop(tkey, None)
            start_session(response, rows[0][0])
            return {"id": rows[0][0]}
        if not body.email or body.password is None:
            raise HTTPException(422, {"code": "login_fields"})
        email = body.email.strip().lower()
        tkey = f"{email}|{client_ip(request)}"
        throttle(tkey)
        rows = store.q("SELECT id, pw_hash, pw_salt, active FROM users WHERE email=?", (email,))
        ok = bool(rows) and bool(rows[0][1]) and check_password(body.password, rows[0][1], rows[0][2]) \
            and bool(rows[0][3])
        if not ok:
            fails[tkey].append(time.monotonic())
            raise HTTPException(401, {"code": "bad_credentials"})
        fails.pop(tkey, None)
        start_session(response, rows[0][0])
        return {"id": rows[0][0]}

    @app.post("/account/logout", dependencies=[Depends(csrf)])
    def logout(response: Response, bx_session: str | None = Cookie(default=None)):
        if bx_session:
            store.q("DELETE FROM sessions WHERE token_sha256=?", (_sha(bx_session),))
        response.delete_cookie("bx_session", path="/")
        return {"ok": True}

    @app.get("/account/me")
    def me(user: dict = Depends(current_user)):
        return {"id": user["id"], "email": user["email"], "balance_usd": user["credits"] / MICRO,
                "created": user["created"], "account_hint": f"•••• {user['last4']}" if user["last4"] else None,
                "usage_history": user["history"], "spent_usd": user["spent"] / MICRO}

    # ------------------------------------------------------------- chaves do cliente
    def own_key(user: dict, kid: str) -> None:
        if not store.q("SELECT 1 FROM keys WHERE id=? AND owner_id=?", (kid, user["id"])):
            raise HTTPException(404, {"code": "key_not_found"})

    @app.get("/account/keys")
    def list_keys(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, name, project, rpm, models, active, created FROM keys WHERE owner_id=? "
                       "ORDER BY created DESC", (user["id"],))
        return [{"id": r[0], "name": r[1], "project": r[2], "rpm": r[3], "models": json.loads(r[4]) if r[4] else None,
                 "active": bool(r[5]), "created": r[6]} for r in rows]

    @app.post("/account/keys", dependencies=[Depends(csrf)], status_code=201)
    def create_key(body: CustomerKeyIn, user: dict = Depends(current_user)):
        if body.models is not None and (unknown := {x for x in body.models if x not in models}):
            raise HTTPException(422, {"code": "unknown_model", "models": sorted(unknown)})
        plain = "bx_" + secrets.token_urlsafe(32)
        kid = "key_" + secrets.token_hex(6)
        store.q("INSERT INTO keys (id, name, project, key_sha256, credits_micro, rpm, models, created, owner_id) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (kid, body.name, body.project, _sha(plain), None, body.rpm,
                 json.dumps(body.models) if body.models is not None else None, time.time(), user["id"]))
        return {"id": kid, "key": plain, "note": "guarde agora: a chave não será mostrada de novo"}

    @app.post("/account/keys/{kid}/revoke", dependencies=[Depends(csrf)])
    def revoke_key(kid: str, user: dict = Depends(current_user)):
        own_key(user, kid)
        store.q("UPDATE keys SET active=0 WHERE id=?", (kid,))
        return {"id": kid, "active": False}

    app.state.account_deps = {"current_user": current_user, "csrf": csrf, "own_key": own_key}

    # ------------------------------------------------------------- uso do cliente (só metadados)
    @app.get("/account/usage")
    def usage(days: int = 30, user: dict = Depends(current_user)):
        days = max(1, min(days, 90))
        if not user["history"]:  # sem logs (padrão): não existe histórico para mostrar
            return {"days": days, "history": False, "spent_usd": user["spent"] / MICRO, "by_day": [], "recent": []}
        since = time.time() - days * 86400
        by_day = store.q("SELECT CAST(ts/86400 AS INTEGER), model, COUNT(*), SUM(prompt_tokens), "
                         "SUM(completion_tokens), SUM(cost_micro), SUM(status=403) FROM usage "
                         "WHERE owner_id=? AND ts>=? GROUP BY 1, 2 ORDER BY 1", (user["id"], since))
        recent = store.q("SELECT ts, key_id, model, api, status, prompt_tokens, completion_tokens, cost_micro, "
                         "latency_ms, error FROM usage WHERE owner_id=? ORDER BY ts DESC LIMIT 50", (user["id"],))
        return {
            "days": days, "history": True, "spent_usd": user["spent"] / MICRO,
            "by_day": [{"day": d * 86400, "model": m, "requests": n, "prompt_tokens": pt or 0,
                        "completion_tokens": ct or 0, "cost_usd": (c or 0) / MICRO, "blocked": b or 0}
                       for d, m, n, pt, ct, c, b in by_day],
            "recent": [{"ts": r[0], "key_id": r[1], "model": r[2], "api": r[3], "status": r[4],
                        "prompt_tokens": r[5], "completion_tokens": r[6], "cost_usd": (r[7] or 0) / MICRO,
                        "latency_ms": round(r[8] or 0), "error": r[9]} for r in recent],
        }

    @app.post("/account/usage/history", dependencies=[Depends(csrf)])
    def usage_history(body: HistoryIn, user: dict = Depends(current_user)):
        """Liga ou desliga o histórico por pedido da conta. Desligar apaga o que havia (e o extrato de uso)."""
        store.q("UPDATE users SET usage_history=? WHERE id=?", (int(body.enabled), user["id"]))
        if not body.enabled:
            store.q("DELETE FROM usage WHERE owner_id=?", (user["id"],))
            store.q("DELETE FROM ledger WHERE key_id=? AND kind='usage'", (user["id"],))
            with store.lock:
                store.db.execute("VACUUM")
        return {"usage_history": body.enabled}

    # ------------------------------------------------------------- políticas do cliente
    @app.get("/account/policies")
    def list_policies(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, name, question, kind, pattern, evaluates, mode, state, applies_to, projects "
                       "FROM policies WHERE owner_id=?", (user["id"],))
        return [dict(zip(("id", "name", "question", "kind", "pattern", "evaluates", "mode", "state", "applies_to",
                          "projects"), r)) for r in rows]

    @app.post("/account/policies", dependencies=[Depends(csrf)], status_code=201)
    def create_policy(body: policy_model, user: dict = Depends(current_user)):  # type: ignore[valid-type]
        if body.kind == "regex":
            if not body.pattern:
                raise HTTPException(422, {"code": "pattern_required"})
            try:
                re.compile(body.pattern)
            except re.error as e:
                raise HTTPException(422, {"code": "bad_pattern", "message": str(e)}) from None
        pid = "pol_" + secrets.token_hex(5)
        store.q("INSERT INTO policies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, body.name, body.question, body.kind, body.pattern, body.evaluates, body.mode, body.state,
                 body.applies_to, json.dumps(body.projects), time.time(), user["id"]))
        return {"id": pid}

    def own_policy(user: dict, pid: str) -> None:
        if not store.q("SELECT 1 FROM policies WHERE id=? AND owner_id=?", (pid, user["id"])):
            raise HTTPException(404, {"code": "policy_not_found"})

    @app.patch("/account/policies/{pid}", dependencies=[Depends(csrf)])
    def patch_policy(pid: str, body: patch_model, user: dict = Depends(current_user)):  # type: ignore[valid-type]
        own_policy(user, pid)
        if body.state:
            store.q("UPDATE policies SET state=? WHERE id=?", (body.state, pid))
        if body.mode:
            store.q("UPDATE policies SET mode=? WHERE id=?", (body.mode, pid))
        return {"id": pid, "updated": True}

    @app.delete("/account/policies/{pid}", dependencies=[Depends(csrf)])
    def delete_policy(pid: str, user: dict = Depends(current_user)):
        own_policy(user, pid)
        store.q("DELETE FROM policies WHERE id=?", (pid,))
        return {"id": pid, "deleted": True}

    # ------------------------------------------------------------- playground
    @app.post("/account/playground", dependencies=[Depends(csrf)])
    def playground(body: PlaygroundIn, user: dict = Depends(current_user)):
        own_key(user, body.key_id)
        key = load_key("k.id=?", body.key_id)
        if key is None:
            raise HTTPException(403, {"code": "key_inactive"})
        extra = {"temperature": body.temperature} if body.temperature is not None else {}
        extra.update({k: v for k in ("prompt_id", "variables", "collection_ids", "rag_top_k")
                      if (v := getattr(body, k)) is not None})
        # Streaming: tokens escorrem um a um. Mantém a conexão viva (o proxy da borda corta o não-stream
        # longo com 504 por volta de 100s) e o usuário vê a resposta surgindo — resposta completa, sem corte.
        if body.stream:
            req = chat_model(model=body.model, messages=body.messages, max_tokens=body.max_tokens, stream=True, **extra)
            gen = run_chat(key, req, "playground", stream=True)

            def sse():
                for ev in gen:
                    yield ": keepalive\n\n" if ev is None else f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                yield "data: [DONE]\n\n"
            return StreamingResponse(sse(), media_type="text/event-stream",
                                     headers={"cache-control": "no-cache", "x-accel-buffering": "no"})
        req = chat_model(model=body.model, messages=body.messages, max_tokens=body.max_tokens, **extra)
        data, headers = run_chat(key, req, "playground")
        return JSONResponse(data, headers=headers)

    # ------------------------------------------------------------- créditos
    @app.get("/account/topups")
    def list_topups(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, usd, status, created, decided FROM topups WHERE user_id=? ORDER BY created DESC",
                       (user["id"],))
        ledger = store.q("SELECT ts, kind, micro, ref FROM ledger WHERE key_id=? ORDER BY ts DESC LIMIT 50",
                         (user["id"],))
        return {"requests": [{"id": r[0], "usd": r[1], "status": r[2], "created": r[3], "decided": r[4]} for r in rows],
                "ledger": [{"ts": t, "kind": k, "usd": m / MICRO, "ref": ref} for t, k, m, ref in ledger],
                "payment_provider": [m for m, on in pay.enabled().items() if on] or None}

    @app.post("/account/topups", dependencies=[Depends(csrf)], status_code=201)
    def request_topup(body: TopUpRequestIn, user: dict = Depends(current_user)):
        if store.q("SELECT COUNT(*) FROM topups WHERE user_id=? AND status='pending'", (user["id"],))[0][0] >= 3:
            raise HTTPException(429, {"code": "too_many_pending"})
        tid = "top_" + secrets.token_hex(5)
        store.q("INSERT INTO topups VALUES (?,?,?,?,?,?)", (tid, user["id"], body.usd, "pending", time.time(), None))
        return {"id": tid, "status": "pending",
                "message": "pagamento online ainda não está ligado; o operador confirma e credita"}

    # ------------------------------------------------------------- operador
    adm = [Depends(require_admin)]

    def credit_user(uid: str, micro: int, ref: str) -> float:
        store.q("UPDATE users SET credits_micro = credits_micro + ? WHERE id=?", (micro, uid))
        store.q("INSERT INTO ledger VALUES (?,?,?,?,?)", (time.time(), uid, "topup", micro, ref))
        return store.q("SELECT credits_micro FROM users WHERE id=?", (uid,))[0][0] / MICRO

    @app.get("/admin/accounts", dependencies=adm)
    def admin_accounts():
        rows = store.q("SELECT u.id, COALESCE(u.email, '•••• ' || u.acct_last4), u.credits_micro, u.active, "
                       "u.created, "
                       "(SELECT COUNT(*) FROM keys k WHERE k.owner_id=u.id AND k.active=1), "
                       "COALESCE(u.spent_micro, 0) "
                       "FROM users u ORDER BY u.created DESC")
        return [{"id": r[0], "email": r[1], "balance_usd": r[2] / MICRO, "active": bool(r[3]), "created": r[4],
                 "active_keys": r[5], "spent_usd": r[6] / MICRO} for r in rows]

    @app.post("/admin/accounts", dependencies=adm, status_code=201)
    def admin_create_account(body: AdminAccountIn):
        uid = create_user(body.email, body.password, int(round(body.credits_usd * MICRO)), True)
        return {"id": uid}

    def user_exists(uid: str) -> None:
        if not store.q("SELECT 1 FROM users WHERE id=?", (uid,)):
            raise HTTPException(404, {"code": "account_not_found"})

    @app.post("/admin/accounts/{uid}/credits", dependencies=adm)
    def admin_credit(uid: str, body: AmountIn):
        user_exists(uid)
        return {"id": uid, "balance_usd": credit_user(uid, int(round(body.usd * MICRO)), "operador")}

    @app.post("/admin/accounts/{uid}/active", dependencies=adm)
    def admin_set_active(uid: str, active: bool):
        user_exists(uid)
        store.q("UPDATE users SET active=? WHERE id=?", (int(active), uid))
        if not active:
            store.q("DELETE FROM sessions WHERE user_id=?", (uid,))
        return {"id": uid, "active": active}

    @app.get("/admin/topups", dependencies=adm)
    def admin_topups(status: Literal["pending", "credited", "rejected", "all"] = "pending"):
        q = "SELECT t.id, t.user_id, COALESCE(u.email, '•••• ' || u.acct_last4), t.usd, t.status, t.created, t.decided FROM topups t " \
            "JOIN users u ON u.id = t.user_id"
        rows = store.q(q + ("" if status == "all" else " WHERE t.status=?") + " ORDER BY t.created DESC",
                       () if status == "all" else (status,))
        return [{"id": r[0], "user_id": r[1], "email": r[2], "usd": r[3], "status": r[4], "created": r[5],
                 "decided": r[6]} for r in rows]

    @app.post("/admin/topups/{tid}/{decision}", dependencies=adm)
    def admin_decide_topup(tid: str, decision: Literal["credit", "reject"]):
        rows = store.q("SELECT user_id, usd, status FROM topups WHERE id=?", (tid,))
        if not rows:
            raise HTTPException(404, {"code": "topup_not_found"})
        if rows[0][2] != "pending":
            raise HTTPException(409, {"code": "already_decided"})
        status = "credited" if decision == "credit" else "rejected"
        store.q("UPDATE topups SET status=?, decided=? WHERE id=?", (status, time.time(), tid))
        out = {"id": tid, "status": status}
        if decision == "credit":
            out["balance_usd"] = credit_user(rows[0][0], int(round(rows[0][1] * MICRO)), f"recarga {tid}")
        return out

    from . import community, payments
    community.mount(app, store=store, models=models, sync_models=app.state.sync_models, current_user=current_user,
                    csrf=csrf, require_admin=require_admin)
    pay = payments.mount(app, store=store, require_admin=require_admin, current_user=current_user, csrf=csrf,
                         credit_user=credit_user, data_dir=data_dir, env=env)

    # ------------------------------------------------------------- site
    if WEB.is_dir():
        app.mount("/static", StaticFiles(directory=WEB), name="static")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(WEB / "index.html", headers={
                "content-security-policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; "
                                           "script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
                "x-content-type-options": "nosniff", "referrer-policy": "no-referrer"})
