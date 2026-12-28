"""Carteira cripto do cliente e do agente.

O dono pediu: conectar a MetaMask OU gerar uma carteira (ele anota a chave privada) e o agente
"operar" a carteira, mais um cartão cripto, tudo exposto como função de API pro agente.

Como fazemos isso com honestidade e sem risco (o repositório é público e a regra é não custodiar):

- **Conectar MetaMask**: a conta guarda o endereço conectado (não-custodial; quem assina é a MetaMask
  no navegador do dono). Só o endereço público fica guardado.
- **Gerar carteira**: geramos um par de chaves Ethereum (app/ethkey.py, Python puro). A chave privada
  aparece UMA vez na resposta, pro dono anotar — **não é gravada nem logada**. Só o endereço é guardado.
- **Agente opera**: o agente NUNCA gasta sozinho. Ele PROPÕE um envio (ou uma compra no cartão) e isso
  vira um PEDIDO pendente. O dono aprova (e, no caso cripto, assina na MetaMask) ou recusa. Isto respeita
  a regra do CLAUDE.md: gasto de dinheiro e aprovações são decisão do dono.
- **Cartão cripto**: agnóstico de emissor. O dono configura o nome do provedor; a compra do agente vira
  pedido pendente do mesmo jeito. Não integramos emissor nenhum por padrão (seria decisão/custo do dono).
- **Função de API pro agente**: `carteira_listar`, `carteira_enviar`, `cartao_gastar` (ferramentas do
  agente) e os endpoints REST `/v1/wallet/*` e `/v1/card/charge`.

O que NUNCA fazemos: guardar chave privada, mover fundos automaticamente, custodiar saldo.
"""
from __future__ import annotations

import html as _html
import json
import re
import secrets
import time
from urllib.parse import quote

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from . import ethkey
from . import notify as notify_mod

# Validação conservadora por moeda. Só o formato do endereço público; nada de chave privada.
COIN_RE = {
    "BTC": re.compile(r"^(bc1[0-9ac-hj-np-z]{11,71}|[13][1-9A-HJ-NP-Za-km-z]{25,39})$"),
    "XMR": re.compile(r"^[48][0-9A-Za-z]{94}$"),
    "ETH": re.compile(r"^0x[0-9a-fA-F]{40}$"),
}
COINS = list(COIN_RE)
COIN_NAME = {"BTC": "Bitcoin", "XMR": "Monero", "ETH": "Ethereum"}
KINDS = {"receive", "metamask", "generated"}
MAX_AMOUNT = 1e12

# Rótulos dos pedidos (mesmos conceitos do console do Polímata: ações no mundo real).
TYPE_LABEL = {
    "send": "Enviar cripto",
    "card": "Gastar no cartão cripto",
    "hire": "Contratar humano / delegar tarefa",
    "scale": "Escalar hospedagem",
}
FIVERR_SEARCH = "https://www.fiverr.com/search/gigs?query="
# Esquema de URI por moeda, pro QR de depósito (padrão BIP-21 e equivalentes).
COIN_URI = {"BTC": "bitcoin:", "ETH": "ethereum:", "XMR": "monero:"}
LIMIT_PERIODS = {"month", "total"}


# ---------------------------------------------------------- limite de gasto do cartão (teto em USD)
def _month_start() -> float:
    import datetime as _dt
    now = _dt.datetime.now(_dt.timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()


def card_spent_usd(store, user_id: str, period: str) -> float:
    """Soma dos pedidos de cartão (USD) já propostos no período (pendentes + aprovados contam contra o teto)."""
    q = ("SELECT COALESCE(SUM(amount),0) FROM wallet_requests WHERE user_id=? AND type='card' "
         "AND status IN ('pending','approved')")
    params: list = [user_id]
    if period == "month":
        q += " AND created>=?"
        params.append(_month_start())
    return float(store.q(q, tuple(params))[0][0] or 0.0)


def get_limit(store, user_id: str) -> dict:
    row = store.q("SELECT enabled, usd_cap, period FROM wallet_limits WHERE user_id=?", (user_id,)) if user_id else []
    if not row:
        return {"enabled": False, "usd_cap": 0.0, "period": "month"}
    return {"enabled": bool(row[0][0]), "usd_cap": float(row[0][1] or 0.0), "period": row[0][2] or "month"}


def limit_state(store, user_id: str) -> dict:
    lim = get_limit(store, user_id)
    spent = card_spent_usd(store, user_id, lim["period"])
    remaining = max(0.0, lim["usd_cap"] - spent) if lim["enabled"] else None
    return {**lim, "spent_usd": spent, "remaining_usd": remaining}


def card_block_reason(store, user_id: str, amount: float) -> str | None:
    """Mensagem de bloqueio se a compra estourar o teto; None se liberado (ou limite desligado)."""
    lim = get_limit(store, user_id)
    if not lim["enabled"] or lim["usd_cap"] <= 0:
        return None
    spent = card_spent_usd(store, user_id, lim["period"])
    if spent + float(amount) > lim["usd_cap"] + 1e-9:
        p = "mês" if lim["period"] == "month" else "total"
        return (f"estoura o limite de gasto do cartão (teto {lim['usd_cap']:.2f} USD/{p}; "
                f"já reservado {spent:.2f}; este pedido {float(amount):.2f}).")
    return None


class LimitIn(BaseModel):
    enabled: bool | None = None
    usd_cap: float | None = Field(default=None, ge=0, le=MAX_AMOUNT)
    period: str | None = Field(default=None, max_length=8)


class WalletIn(BaseModel):
    coin: str = Field(min_length=2, max_length=4)
    address: str = Field(min_length=10, max_length=120)
    label: str | None = Field(default=None, max_length=80)
    kind: str = Field(default="receive", max_length=20)


class MetamaskIn(BaseModel):
    address: str = Field(min_length=10, max_length=120)
    label: str | None = Field(default=None, max_length=80)


class GenerateIn(BaseModel):
    label: str | None = Field(default=None, max_length=80)


class SendIn(BaseModel):
    coin: str = Field(min_length=2, max_length=4)
    to: str = Field(min_length=10, max_length=120)
    amount: float = Field(gt=0, le=MAX_AMOUNT)
    note: str | None = Field(default=None, max_length=300)


class CardIn(BaseModel):
    amount: float = Field(gt=0, le=MAX_AMOUNT)
    currency: str = Field(default="USD", max_length=6)
    merchant: str = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=300)


class CardConfigIn(BaseModel):
    provider: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=300)


class DecideIn(BaseModel):
    tx_hash: str | None = Field(default=None, max_length=120)


# --------------------------------------------------------------------- ferramentas do agente
def account_wallet_tools(store, user_id: str, notify=None, saldo=None):
    """(tools, call_tool) pro agente: ações no mundo real. Ler endereços, PROPOR envio de cripto,
    compra no cartão, contratação de humano e escala de hospedagem. Propor NUNCA executa: cria um pedido
    pendente que o dono aprova (e, no cripto, assina). `notify(req)` avisa o dono (link). Nunca levanta."""
    def _after(rid: str, token: str, rtype: str, **extra) -> None:
        if notify is None:
            return
        try:
            notify({"id": rid, "token": token, "type": rtype, "rotulo": TYPE_LABEL.get(rtype, rtype),
                    "resumo": extra.get("resumo", "")})
        except Exception:  # noqa: BLE001 — aviso nunca derruba o agente
            pass

    tools = [
        {"nome": "carteira_listar", "descricao": "Lista os endereços/carteiras cripto da conta (recebimento, "
         "MetaMask conectada, carteira gerada). Use pra saber onde receber ou de onde enviar.",
         "schema": {"type": "object", "properties": {}}},
        {"nome": "carteira_enviar", "descricao": "PROPÕE um envio de cripto. Não envia na hora: cria um pedido "
         "que o dono precisa aprovar e assinar. Args: moeda (BTC/XMR/ETH), para (endereço), valor (número), nota.",
         "schema": {"type": "object", "properties": {"moeda": {"type": "string"}, "para": {"type": "string"},
                    "valor": {"type": "number"}, "nota": {"type": "string"}}, "required": ["moeda", "para", "valor"]}},
        {"nome": "cartao_gastar", "descricao": "PROPÕE uma compra no cartão cripto. Não compra na hora: cria um "
         "pedido que o dono precisa aprovar. Args: valor (número), moeda, estabelecimento, nota.",
         "schema": {"type": "object", "properties": {"valor": {"type": "number"}, "moeda": {"type": "string"},
                    "estabelecimento": {"type": "string"}, "nota": {"type": "string"}}, "required": ["valor", "estabelecimento"]}},
        {"nome": "contratar_humano", "descricao": "PROPÕE contratar um humano / delegar uma tarefa num "
         "marketplace (Fiverr). Não contrata na hora: cria um pedido que o dono aprova; o link já traz os "
         "candidatos no Fiverr. Args: tarefa (texto), orcamento, prazo, nota.",
         "schema": {"type": "object", "properties": {"tarefa": {"type": "string"}, "orcamento": {"type": "string"},
                    "prazo": {"type": "string"}, "nota": {"type": "string"}}, "required": ["tarefa"]}},
        {"nome": "escalar", "descricao": "PROPÕE escalar a hospedagem (mais instâncias). Não escala na hora: "
         "cria um pedido que o dono aprova (custo é decisão dele). Args: instancias (número), regiao, nota.",
         "schema": {"type": "object", "properties": {"instancias": {"type": "number"}, "regiao": {"type": "string"},
                    "nota": {"type": "string"}}, "required": ["instancias"]}},
    ]

    if saldo is not None:
        tools.insert(1, {"nome": "carteira_saldo", "descricao": "Mostra o saldo das carteiras cripto e dos cartões "
                         "da conta, em dólar. Só leitura.", "schema": {"type": "object", "properties": {}}})

    def call_tool(nome: str, args: dict) -> str:
        args = args or {}
        try:
            if nome == "carteira_saldo" and saldo is not None:
                return saldo()
            if nome == "carteira_listar":
                rows = store.q("SELECT coin, address, label, kind FROM account_wallets WHERE user_id=? ORDER BY created",
                               (user_id,))
                if not rows:
                    return "Nenhuma carteira cadastrada. Peça ao dono para conectar a MetaMask ou gerar uma."
                return "\n".join(f"- {r[3]} {r[0]} {('('+r[2]+') ' if r[2] else '')}{r[1]}" for r in rows)
            if nome == "carteira_enviar":
                coin = str(args.get("moeda") or args.get("coin") or "").upper()
                to = str(args.get("para") or args.get("to") or "").strip()
                amount = args.get("valor") if args.get("valor") is not None else args.get("amount")
                if coin not in COIN_RE or not to or amount is None:
                    return "Erro: informe moeda (BTC/XMR/ETH), para (endereço) e valor."
                if not COIN_RE[coin].match(to):
                    return f"Erro: endereço {COIN_NAME.get(coin, coin)} inválido."
                rid, tok = _new_request(store, user_id, "send", coin=coin, to_addr=to, amount=float(amount),
                                        note=str(args.get("nota") or args.get("note") or "")[:300], source="agent")
                _after(rid, tok, "send", resumo=f"{amount} {coin} para {to}")
                return (f"Pedido de envio registrado ({rid}): {amount} {coin} para {to}. "
                        "AGUARDANDO APROVAÇÃO DO DONO — nada foi enviado ainda.")
            if nome == "cartao_gastar":
                amount = args.get("valor") if args.get("valor") is not None else args.get("amount")
                merchant = str(args.get("estabelecimento") or args.get("merchant") or "").strip()
                if amount is None or not merchant:
                    return "Erro: informe valor e estabelecimento."
                blk = card_block_reason(store, user_id, float(amount))
                if blk:
                    return f"Não foi possível propor a compra: {blk} Peça ao dono para aumentar ou desligar o limite."
                rid, tok = _new_request(store, user_id, "card", amount=float(amount),
                                        currency=str(args.get("moeda") or args.get("currency") or "USD")[:6],
                                        merchant=merchant, note=str(args.get("nota") or args.get("note") or "")[:300],
                                        source="agent")
                _after(rid, tok, "card", resumo=f"{amount} em {merchant}")
                return (f"Pedido de compra no cartão registrado ({rid}): {amount} em {merchant}. "
                        "AGUARDANDO APROVAÇÃO DO DONO — nada foi gasto ainda.")
            if nome == "contratar_humano":
                tarefa = str(args.get("tarefa") or "").strip()
                if not tarefa:
                    return "Erro: informe a tarefa."
                extra = {"tarefa": tarefa, "orcamento": str(args.get("orcamento") or ""),
                         "prazo": str(args.get("prazo") or ""), "marketplace_url": FIVERR_SEARCH + quote(tarefa)}
                rid, tok = _new_request(store, user_id, "hire", merchant=tarefa[:120],
                                        note=str(args.get("nota") or "")[:300], source="agent", extra=extra)
                _after(rid, tok, "hire", resumo=tarefa)
                return (f"Pedido de contratação registrado ({rid}): {tarefa}. Candidatos no Fiverr no link. "
                        "AGUARDANDO APROVAÇÃO DO DONO — nada foi contratado ainda.")
            if nome == "escalar":
                inst = args.get("instancias") if args.get("instancias") is not None else args.get("instances")
                if inst is None:
                    return "Erro: informe o número de instâncias."
                regiao = str(args.get("regiao") or args.get("region") or "")
                extra = {"instancias": inst, "regiao": regiao}
                rid, tok = _new_request(store, user_id, "scale", amount=float(inst), merchant=regiao[:120] or None,
                                        note=str(args.get("nota") or "")[:300], source="agent", extra=extra)
                _after(rid, tok, "scale", resumo=f"{inst} instâncias {('em '+regiao) if regiao else ''}".strip())
                return (f"Pedido de escala registrado ({rid}): {inst} instâncias. "
                        "AGUARDANDO APROVAÇÃO DO DONO — nada foi escalado ainda.")
            return f"Erro: ferramenta desconhecida '{nome}'."
        except Exception as e:  # noqa: BLE001 — ferramenta nunca derruba o agente
            return f"Erro na ação: {e}"

    return tools, call_tool


def _new_request(store, user_id, rtype, *, coin=None, to_addr=None, amount=0.0, currency=None,
                 merchant=None, note=None, source="api", extra=None) -> tuple[str, str]:
    rid = "wreq_" + secrets.token_hex(6)
    token = secrets.token_urlsafe(24)
    store.q("INSERT INTO wallet_requests (id, user_id, type, coin, to_addr, amount, currency, merchant, note, "
            "source, status, tx_hash, created, decided, token, extra) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, user_id, rtype, coin, to_addr, float(amount), currency, merchant, note, source,
             "pending", None, time.time(), None, token, json.dumps(extra) if extra else None))
    return rid, token


def mount(app: FastAPI, *, store, current_user, csrf, require_key=None, owner_of=None) -> None:
    store.q("CREATE TABLE IF NOT EXISTS account_wallets (id TEXT PRIMARY KEY, user_id TEXT, coin TEXT, "
            "address TEXT, label TEXT, created REAL)")
    cols = {r[1] for r in store.q("PRAGMA table_info(account_wallets)")}
    if "kind" not in cols:
        store.q("ALTER TABLE account_wallets ADD COLUMN kind TEXT DEFAULT 'receive'")
    store.q("CREATE TABLE IF NOT EXISTS wallet_requests (id TEXT PRIMARY KEY, user_id TEXT, type TEXT, coin TEXT, "
            "to_addr TEXT, amount REAL, currency TEXT, merchant TEXT, note TEXT, source TEXT, status TEXT, "
            "tx_hash TEXT, created REAL, decided REAL)")
    rcols = {r[1] for r in store.q("PRAGMA table_info(wallet_requests)")}
    if "token" not in rcols:
        store.q("ALTER TABLE wallet_requests ADD COLUMN token TEXT")
    if "extra" not in rcols:
        store.q("ALTER TABLE wallet_requests ADD COLUMN extra TEXT")
    store.q("CREATE TABLE IF NOT EXISTS card_config (user_id TEXT PRIMARY KEY, provider TEXT, note TEXT, updated REAL)")
    store.q("CREATE TABLE IF NOT EXISTS wallet_limits (user_id TEXT PRIMARY KEY, enabled INTEGER, usd_cap REAL, "
            "period TEXT, updated REAL)")

    def wrow(r: tuple) -> dict:
        return {"id": r[0], "coin": r[1], "coin_name": COIN_NAME.get(r[1], r[1]), "address": r[2],
                "label": r[3], "created": r[4], "kind": (r[5] if len(r) > 5 and r[5] else "receive")}

    def rrow(r: tuple) -> dict:
        extra = {}
        if len(r) > 13 and r[13]:
            try:
                extra = json.loads(r[13])
            except (ValueError, TypeError):
                extra = {}
        return {"id": r[0], "type": r[1], "rotulo": TYPE_LABEL.get(r[1], r[1]), "coin": r[2], "to_addr": r[3],
                "amount": r[4], "currency": r[5], "merchant": r[6], "note": r[7], "source": r[8], "status": r[9],
                "tx_hash": r[10], "created": r[11], "decided": r[12], "extra": extra}

    REQ_SELECT = ("SELECT id, type, coin, to_addr, amount, currency, merchant, note, source, status, tx_hash, "
                  "created, decided, extra FROM wallet_requests")

    def own(user: dict, wid: str) -> None:
        if not store.q("SELECT 1 FROM account_wallets WHERE id=? AND user_id=?", (wid, user["id"])):
            raise HTTPException(404, {"code": "wallet_not_found"})

    def add_addr(user_id: str, coin: str, addr: str, label: str | None, kind: str) -> dict:
        coin = coin.upper()
        if coin not in COIN_RE:
            raise HTTPException(422, {"code": "unknown_coin", "coins": COINS})
        addr = addr.strip()
        if not COIN_RE[coin].match(addr):
            raise HTTPException(422, {"code": "bad_address", "message": f"endereço {COIN_NAME[coin]} inválido"})
        if kind not in KINDS:
            kind = "receive"
        wid = "wal_" + secrets.token_hex(6)
        store.q("INSERT INTO account_wallets (id, user_id, coin, address, label, created, kind) VALUES (?,?,?,?,?,?,?)",
                (wid, user_id, coin, addr, label, time.time(), kind))
        return {"id": wid, "coin": coin, "address": addr, "kind": kind}

    @app.get("/public/wallet-coins")
    def coins():
        return {"coins": [{"code": c, "name": COIN_NAME[c]} for c in COINS],
                "note": "A Binary NÃO custodia nem guarda chave privada. MetaMask: quem assina é você no "
                        "navegador. Carteira gerada: a chave privada aparece uma vez pra você anotar e não é "
                        "guardada. O agente só PROPÕE gastos; você aprova."}

    @app.get("/account/wallets")
    def list_wallets(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, coin, address, label, created, kind FROM account_wallets WHERE user_id=? "
                       "ORDER BY created DESC", (user["id"],))
        return [wrow(r) for r in rows]

    @app.post("/account/wallets", dependencies=[Depends(csrf)], status_code=201)
    def add_wallet(body: WalletIn, user: dict = Depends(current_user)):
        return add_addr(user["id"], body.coin, body.address, body.label, body.kind)

    @app.post("/account/wallets/metamask", dependencies=[Depends(csrf)], status_code=201)
    def connect_metamask(body: MetamaskIn, user: dict = Depends(current_user)):
        return add_addr(user["id"], "ETH", body.address, body.label or "MetaMask", "metamask")

    @app.post("/account/wallets/generate", dependencies=[Depends(csrf)], status_code=201)
    def generate_wallet(body: GenerateIn, user: dict = Depends(current_user)):
        acct = ethkey.new_account()  # chave privada só nesta resposta; NÃO é guardada
        saved = add_addr(user["id"], "ETH", acct["address"], body.label or "Carteira gerada", "generated")
        return {"id": saved["id"], "address": acct["address"], "private_key": acct["private_key"],
                "warning": "Anote a chave privada AGORA. Ela aparece só desta vez e não é guardada pela Binary. "
                           "Quem tiver essa chave controla a carteira."}

    @app.delete("/account/wallets/{wid}", dependencies=[Depends(csrf)])
    def delete_wallet(wid: str, user: dict = Depends(current_user)):
        own(user, wid)
        store.q("DELETE FROM account_wallets WHERE id=?", (wid,))
        return {"id": wid, "deleted": True}

    # ---- cartão (config agnóstica de emissor)
    @app.get("/account/card")
    def get_card(user: dict = Depends(current_user)):
        got = store.q("SELECT provider, note, updated FROM card_config WHERE user_id=?", (user["id"],))
        if not got:
            return {"provider": None, "note": None, "configured": False}
        return {"provider": got[0][0], "note": got[0][1], "updated": got[0][2], "configured": bool(got[0][0])}

    @app.post("/account/card", dependencies=[Depends(csrf)])
    def set_card(body: CardConfigIn, user: dict = Depends(current_user)):
        store.q("INSERT INTO card_config (user_id, provider, note, updated) VALUES (?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider, note=excluded.note, updated=excluded.updated",
                (user["id"], body.provider, body.note, time.time()))
        return {"provider": body.provider, "configured": bool(body.provider)}

    # ---- limite de gasto do cartão (liga/desliga + teto em USD) — mostra quanto já foi usado
    def _save_limit(user_id: str, body: LimitIn) -> dict:
        cur = get_limit(store, user_id)
        enabled = cur["enabled"] if body.enabled is None else bool(body.enabled)
        usd_cap = cur["usd_cap"] if body.usd_cap is None else float(body.usd_cap)
        period = cur["period"] if body.period is None else body.period
        if period not in LIMIT_PERIODS:
            raise HTTPException(422, {"code": "bad_period", "message": "período deve ser 'month' ou 'total'"})
        store.q("INSERT INTO wallet_limits (user_id, enabled, usd_cap, period, updated) VALUES (?,?,?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled, usd_cap=excluded.usd_cap, "
                "period=excluded.period, updated=excluded.updated",
                (user_id, 1 if enabled else 0, usd_cap, period, time.time()))
        return limit_state(store, user_id)

    @app.get("/account/wallet/limit")
    def get_wallet_limit(user: dict = Depends(current_user)):
        return limit_state(store, user["id"])

    @app.put("/account/wallet/limit", dependencies=[Depends(csrf)])
    def put_wallet_limit(body: LimitIn, user: dict = Depends(current_user)):
        return _save_limit(user["id"], body)

    # ---- QR de depósito: SVG do endereço (padrão bitcoin:/ethereum:/monero:). Nada secreto; só recebimento.
    def _qr_svg(payload: str) -> bytes:
        import segno
        import io
        buf = io.BytesIO()
        segno.make(payload, error="m").save(buf, kind="svg", scale=6, border=2, dark="#0b0f0c", light="#ffffff")
        return buf.getvalue()

    @app.get("/account/wallet/{wid}/qr.svg")
    def wallet_qr(wid: str, amount: float | None = None, user: dict = Depends(current_user)):
        got = store.q("SELECT coin, address FROM account_wallets WHERE id=? AND user_id=?", (wid, user["id"]))
        if not got:
            raise HTTPException(404, {"code": "wallet_not_found"})
        coin, addr = got[0]
        uri = COIN_URI.get(coin, "") + addr
        if amount and amount > 0:
            uri += f"?amount={amount:g}"
        return Response(_qr_svg(uri), media_type="image/svg+xml",
                        headers={"Cache-Control": "private, max-age=60"})

    # ---- pedidos (propostos pelo agente/API; o dono decide)
    @app.get("/account/wallet/requests")
    def my_requests(user: dict = Depends(current_user)):
        rows = store.q(REQ_SELECT + " WHERE user_id=? ORDER BY created DESC", (user["id"],))
        return [rrow(r) for r in rows]

    def _decide(user_id: str, rid: str, status: str, tx_hash: str | None = None):
        got = store.q("SELECT status FROM wallet_requests WHERE id=? AND user_id=?", (rid, user_id))
        if not got:
            raise HTTPException(404, {"code": "request_not_found"})
        if got[0][0] != "pending":
            raise HTTPException(409, {"code": "already_decided", "status": got[0][0]})
        store.q("UPDATE wallet_requests SET status=?, tx_hash=?, decided=? WHERE id=?",
                (status, tx_hash, time.time(), rid))
        return {"id": rid, "status": status, "tx_hash": tx_hash}

    @app.post("/account/wallet/requests/{rid}/approve", dependencies=[Depends(csrf)])
    def approve_request(rid: str, body: DecideIn, user: dict = Depends(current_user)):
        # aprovar = aval do dono. O envio em si é assinado por fora (MetaMask); o dono pode colar o tx_hash.
        return _decide(user["id"], rid, "approved", (body.tx_hash or None))

    @app.post("/account/wallet/requests/{rid}/reject", dependencies=[Depends(csrf)])
    def reject_request(rid: str, user: dict = Depends(current_user)):
        return _decide(user["id"], rid, "rejected")

    @app.post("/account/wallet/requests/{rid}/send-link", dependencies=[Depends(csrf)])
    def send_link(rid: str, request: Request, user: dict = Depends(current_user)):
        got = store.q("SELECT type, token FROM wallet_requests WHERE id=? AND user_id=?", (rid, user["id"]))
        if not got:
            raise HTTPException(404, {"code": "request_not_found"})
        rtype, token = got[0]
        noti = notify_mod.notify_request(store, user["id"],
                                         {"id": rid, "token": token, "type": rtype,
                                          "rotulo": TYPE_LABEL.get(rtype, rtype)}, str(request.base_url))
        return {"sent": noti["sent"], "reason": noti.get("reason"), "link": noti["link"],
                "channel": notify_mod.public(store, user["id"])["channel"]}

    # ---- página pública de aprovação/assinatura (magic link: autoriza pelo token do pedido)
    REQ_SELECT_TOK = REQ_SELECT.replace(" FROM wallet_requests", ", user_id, token FROM wallet_requests")

    def _row_by_token(rid: str, token: str) -> tuple | None:
        got = store.q(REQ_SELECT_TOK + " WHERE id=?", (rid,))
        if not got:
            return None
        r = got[0]  # ...rrow cols..., user_id (r[-2]), token (r[-1])
        if not (token and r[-1] and secrets.compare_digest(str(token), str(r[-1]))):
            return None
        return r

    @app.get("/account/requests/{rid}/review", response_class=HTMLResponse)
    def review(rid: str, t: str | None = None):
        r = _row_by_token(rid, t or "")
        if r is None:
            return HTMLResponse(_review_html(None, "", "Link inválido ou expirado."), status_code=403)
        return HTMLResponse(_review_html(rrow(r), t))

    @app.post("/account/requests/{rid}/decide", response_class=HTMLResponse)
    def review_decide(rid: str, t: str = Form(...), decisao: str = Form(...), tx_hash: str = Form(default="")):
        r = _row_by_token(rid, t)
        if r is None:
            return HTMLResponse(_review_html(None, "", "Link inválido ou expirado."), status_code=403)
        uid = r[-2]
        approve = decisao == "aprovar"
        try:
            _decide(uid, rid, "approved" if approve else "rejected", (tx_hash.strip() or None))
        except HTTPException as e:
            detail = e.detail.get("code") if isinstance(e.detail, dict) else e.detail
            return HTMLResponse(_review_html(None, "", f"Não foi possível: {detail}"), status_code=e.status_code)
        verbo = "aprovada" if approve else "rejeitada"
        extra = ""
        if approve and r[1] == "send" and not tx_hash.strip():
            extra = "Agora assine a transação na sua carteira (MetaMask) para concluir o envio."
        return HTMLResponse(_review_html(rrow(r), t, f"Ação {verbo}. {extra}".strip(), done=True))

    # ---- API pro agente/cliente (chave bx_): PROPÕE; nunca gasta
    if require_key is not None and owner_of is not None:
        def _owner(key: dict) -> str:
            oid = key.get("owner") or owner_of(key)
            if not oid:
                raise HTTPException(422, {"code": "account_required",
                                          "message": "esta função de carteira precisa de uma chave de conta"})
            return oid

        @app.get("/v1/wallet/addresses")
        def api_addresses(key: dict = Depends(require_key)):
            oid = _owner(key)
            rows = store.q("SELECT id, coin, address, label, created, kind FROM account_wallets WHERE user_id=? "
                           "ORDER BY created DESC", (oid,))
            return {"wallets": [wrow(r) for r in rows]}

        @app.post("/v1/wallet/send")
        def api_send(body: SendIn, key: dict = Depends(require_key)):
            oid = _owner(key)
            coin = body.coin.upper()
            if coin not in COIN_RE:
                raise HTTPException(422, {"code": "unknown_coin", "coins": COINS})
            if not COIN_RE[coin].match(body.to.strip()):
                raise HTTPException(422, {"code": "bad_address"})
            rid, tok = _new_request(store, oid, "send", coin=coin, to_addr=body.to.strip(), amount=body.amount,
                                    note=body.note, source="api")
            notify_mod.notify_request(store, oid, {"id": rid, "token": tok, "type": "send",
                                      "rotulo": TYPE_LABEL["send"], "resumo": f"{body.amount} {coin} para {body.to.strip()}"})
            return {"id": rid, "status": "pending",
                    "message": "Proposta registrada. Aguardando aprovação do dono — nada foi enviado."}

        @app.get("/v1/wallet/limit")
        def api_get_limit(key: dict = Depends(require_key)):
            return limit_state(store, _owner(key))

        @app.put("/v1/wallet/limit")
        def api_put_limit(body: LimitIn, key: dict = Depends(require_key)):
            oid = _owner(key)
            enabled = body.enabled
            cur = get_limit(store, oid)
            period = body.period if body.period is not None else cur["period"]
            if period not in LIMIT_PERIODS:
                raise HTTPException(422, {"code": "bad_period"})
            store.q("INSERT INTO wallet_limits (user_id, enabled, usd_cap, period, updated) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(user_id) DO UPDATE SET enabled=excluded.enabled, usd_cap=excluded.usd_cap, "
                    "period=excluded.period, updated=excluded.updated",
                    (oid, 1 if (cur["enabled"] if enabled is None else enabled) else 0,
                     cur["usd_cap"] if body.usd_cap is None else float(body.usd_cap), period, time.time()))
            return limit_state(store, oid)

        @app.post("/v1/card/charge")
        def api_card(body: CardIn, key: dict = Depends(require_key)):
            oid = _owner(key)
            blk = card_block_reason(store, oid, body.amount)
            if blk:
                raise HTTPException(409, {"code": "limit_exceeded", "message": f"Proposta recusada: {blk}"})
            rid, tok = _new_request(store, oid, "card", amount=body.amount, currency=body.currency,
                                    merchant=body.merchant, note=body.note, source="api")
            notify_mod.notify_request(store, oid, {"id": rid, "token": tok, "type": "card",
                                      "rotulo": TYPE_LABEL["card"], "resumo": f"{body.amount} em {body.merchant}"})
            return {"id": rid, "status": "pending",
                    "message": "Proposta registrada. Aguardando aprovação do dono — nada foi gasto."}


def _review_rows(a: dict) -> list[tuple[str, str]]:
    t, ex = a.get("type"), (a.get("extra") or {})
    if t == "send":
        return [("moeda", a.get("coin")), ("valor", a.get("amount")), ("para", a.get("to_addr")),
                ("nota", a.get("note"))]
    if t == "card":
        return [("valor", a.get("amount")), ("moeda", a.get("currency")),
                ("estabelecimento", a.get("merchant")), ("nota", a.get("note"))]
    if t == "hire":
        return [("tarefa", ex.get("tarefa") or a.get("merchant")), ("orçamento", ex.get("orcamento")),
                ("prazo", ex.get("prazo")), ("nota", a.get("note"))]
    if t == "scale":
        return [("instâncias", ex.get("instancias") or a.get("amount")), ("região", ex.get("regiao")),
                ("nota", a.get("note"))]
    return [("nota", a.get("note"))]


def _review_html(a: dict | None, token: str, msg: str = "", done: bool = False) -> str:
    """Página isolada (tema escuro) p/ o dono aprovar/assinar pelo link do WhatsApp/e-mail.
    Mesmo visual do console do Polímata, replicado p/ não acoplar os serviços."""
    e = _html.escape
    head = ("<!doctype html><html lang=pt-BR><head><meta charset=utf-8>"
            "<meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>Binary · Aprovação</title><style>"
            "body{margin:0;background:#07160f;color:#e8f5ee;font-family:'Inter Tight',system-ui,sans-serif;"
            "display:flex;min-height:100vh;align-items:center;justify-content:center;padding:24px}"
            ".card{background:#0e241a;border:1px solid #1d4a37;border-radius:20px;max-width:520px;width:100%;padding:28px 26px}"
            ".bd{font:600 11px/1 'JetBrains Mono',monospace;letter-spacing:.14em;color:#6fe7c0;"
            "border:1px solid #2a6a4e;border-radius:999px;padding:7px 12px;display:inline-block}"
            "h1{font-size:26px;margin:16px 0 4px;font-weight:600}.sub{color:#9ec9b4;margin:0 0 18px}"
            ".kv{font-size:14px;margin:4px 0;color:#cfeedd}.kv b{color:#fff}"
            ".row{display:flex;gap:10px;margin-top:22px;flex-wrap:wrap}"
            "button{flex:1;min-width:140px;border:0;border-radius:12px;padding:14px;font-size:15px;font-weight:600;cursor:pointer}"
            ".ok{background:#49e2a6;color:#06231a}.no{background:transparent;color:#e8f5ee;border:1px solid #2a6a4e}"
            "a{color:#6fe7c0}.note{background:#13311f;border:1px solid #2a6a4e;border-radius:12px;padding:12px;margin:16px 0;font-size:14px}"
            "input{width:100%;box-sizing:border-box;background:#07160f;color:#e8f5ee;border:1px solid #2a6a4e;"
            "border-radius:10px;padding:10px;margin-top:14px;font-family:inherit}</style></head><body><div class=card>"
            "<span class=bd>BINARY · AÇÃO NO MUNDO REAL</span>")
    if a is None:
        return head + f"<h1>{e(msg or 'Link inválido')}</h1><p class=sub>Peça um novo link no console.</p></div></body></html>"
    rows = "".join(f"<div class=kv><b>{e(str(k))}:</b> {e(str(v))}</div>"
                   for k, v in _review_rows(a) if v not in (None, "", "None"))
    body = [head, f"<h1>{e(a.get('rotulo', a.get('type', '')))}</h1>",
            f"<p class=sub>Pedido {e(a.get('id', ''))} · origem {e(a.get('source') or '—')}</p>", rows]
    mk = (a.get("extra") or {}).get("marketplace_url")
    if mk:
        body.append(f"<div class=note>Candidatos no marketplace: <a href='{e(str(mk))}' target=_blank rel=noopener>abrir no Fiverr ↗</a></div>")
    if a.get("type") == "send" and not done:
        body.append("<div class=note>Ao aprovar, você ainda assina a transação na sua carteira (MetaMask). "
                    "Pode colar o hash da transação abaixo (opcional).</div>")
    if msg:
        body.append(f"<div class=note>{e(msg)}</div>")
    if not done and a.get("status") == "pending":
        txf = "<input name=tx_hash placeholder='Hash da transação (opcional)'>" if a.get("type") == "send" else ""
        body.append(
            f"<form method=post action='/account/requests/{e(a.get('id', ''))}/decide'>"
            f"<input type=hidden name=t value='{e(token)}'>{txf}"
            "<div class=row>"
            "<button class=ok name=decisao value=aprovar>Aprovar</button>"
            "<button class=no name=decisao value=rejeitar>Rejeitar</button>"
            "</div></form>")
    elif not done:
        body.append(f"<p class=sub>Este pedido já está <b>{e(a.get('status', ''))}</b>.</p>")
    body.append("</div></body></html>")
    return "".join(body)
