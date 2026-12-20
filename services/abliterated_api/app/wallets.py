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

import re
import secrets
import time

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import ethkey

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
def account_wallet_tools(store, user_id: str):
    """(tools, call_tool) pro agente. Ler endereços, PROPOR envio e PROPOR compra no cartão.
    Propor nunca gasta: cria um pedido pendente que o dono aprova. Nunca levanta."""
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
    ]

    def call_tool(nome: str, args: dict) -> str:
        args = args or {}
        try:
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
                rid = _new_request(store, user_id, "send", coin=coin, to_addr=to, amount=float(amount),
                                   note=str(args.get("nota") or args.get("note") or "")[:300], source="agent")
                return (f"Pedido de envio registrado ({rid}): {amount} {coin} para {to}. "
                        "AGUARDANDO APROVAÇÃO DO DONO — nada foi enviado ainda.")
            if nome == "cartao_gastar":
                amount = args.get("valor") if args.get("valor") is not None else args.get("amount")
                merchant = str(args.get("estabelecimento") or args.get("merchant") or "").strip()
                if amount is None or not merchant:
                    return "Erro: informe valor e estabelecimento."
                rid = _new_request(store, user_id, "card", amount=float(amount),
                                   currency=str(args.get("moeda") or args.get("currency") or "USD")[:6],
                                   merchant=merchant, note=str(args.get("nota") or args.get("note") or "")[:300],
                                   source="agent")
                return (f"Pedido de compra no cartão registrado ({rid}): {amount} em {merchant}. "
                        "AGUARDANDO APROVAÇÃO DO DONO — nada foi gasto ainda.")
            return f"Erro: ferramenta desconhecida '{nome}'."
        except Exception as e:  # noqa: BLE001 — ferramenta nunca derruba o agente
            return f"Erro na carteira: {e}"

    return tools, call_tool


def _new_request(store, user_id, rtype, *, coin=None, to_addr=None, amount=0.0, currency=None,
                 merchant=None, note=None, source="api") -> str:
    rid = "wreq_" + secrets.token_hex(6)
    store.q("INSERT INTO wallet_requests (id, user_id, type, coin, to_addr, amount, currency, merchant, note, "
            "source, status, tx_hash, created, decided) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, user_id, rtype, coin, to_addr, float(amount), currency, merchant, note, source,
             "pending", None, time.time(), None))
    return rid


def mount(app: FastAPI, *, store, current_user, csrf, require_key=None, owner_of=None) -> None:
    store.q("CREATE TABLE IF NOT EXISTS account_wallets (id TEXT PRIMARY KEY, user_id TEXT, coin TEXT, "
            "address TEXT, label TEXT, created REAL)")
    cols = {r[1] for r in store.q("PRAGMA table_info(account_wallets)")}
    if "kind" not in cols:
        store.q("ALTER TABLE account_wallets ADD COLUMN kind TEXT DEFAULT 'receive'")
    store.q("CREATE TABLE IF NOT EXISTS wallet_requests (id TEXT PRIMARY KEY, user_id TEXT, type TEXT, coin TEXT, "
            "to_addr TEXT, amount REAL, currency TEXT, merchant TEXT, note TEXT, source TEXT, status TEXT, "
            "tx_hash TEXT, created REAL, decided REAL)")
    store.q("CREATE TABLE IF NOT EXISTS card_config (user_id TEXT PRIMARY KEY, provider TEXT, note TEXT, updated REAL)")

    def wrow(r: tuple) -> dict:
        return {"id": r[0], "coin": r[1], "coin_name": COIN_NAME.get(r[1], r[1]), "address": r[2],
                "label": r[3], "created": r[4], "kind": (r[5] if len(r) > 5 and r[5] else "receive")}

    def rrow(r: tuple) -> dict:
        return {"id": r[0], "type": r[1], "coin": r[2], "to_addr": r[3], "amount": r[4], "currency": r[5],
                "merchant": r[6], "note": r[7], "source": r[8], "status": r[9], "tx_hash": r[10],
                "created": r[11], "decided": r[12]}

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

    # ---- pedidos (propostos pelo agente/API; o dono decide)
    @app.get("/account/wallet/requests")
    def my_requests(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, type, coin, to_addr, amount, currency, merchant, note, source, status, tx_hash, "
                       "created, decided FROM wallet_requests WHERE user_id=? ORDER BY created DESC", (user["id"],))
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
            rid = _new_request(store, oid, "send", coin=coin, to_addr=body.to.strip(), amount=body.amount,
                               note=body.note, source="api")
            return {"id": rid, "status": "pending",
                    "message": "Proposta registrada. Aguardando aprovação do dono — nada foi enviado."}

        @app.post("/v1/card/charge")
        def api_card(body: CardIn, key: dict = Depends(require_key)):
            oid = _owner(key)
            rid = _new_request(store, oid, "card", amount=body.amount, currency=body.currency,
                               merchant=body.merchant, note=body.note, source="api")
            return {"id": rid, "status": "pending",
                    "message": "Proposta registrada. Aguardando aprovação do dono — nada foi gasto."}
