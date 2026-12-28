"""Banco do agente: saldo de verdade das carteiras (lido na blockchain) e dos cartões. Sem crédito de API aqui.

Saldo das carteiras: BTC no mempool.space (reserva: blockstream.info), ETH, USDC e USDT num nó público do Ethereum.
Monero é privado por desenho: o saldo não dá para ler pelo endereço, e a tela diz isso em vez de inventar número.
Quando uma fonte falha, a carteira aparece como "indisponível" e o total sai marcado como parcial.

Cartões, dois tipos:
- **salvo**: um cartão que o cliente já tem. Guardamos só apelido, bandeira, últimos 4 dígitos e validade. Número
  completo e CVV são recusados (nunca chegam ao banco de dados). O saldo é o que ele informar.
- **emitido**: cartão virtual real criado no Stripe Issuing da própria conta do cliente. Só o clique dele emite; o
  agente não tem ferramenta para isso. A chave do emissor fica no banco e nunca volta pela API.
"""
from __future__ import annotations

import re
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .payments import Prices
from .wallets import COIN_NAME, limit_state

BTC_APIS = ("https://mempool.space/api", "https://blockstream.info/api")
ETH_RPCS = ("https://ethereum-rpc.publicnode.com", "https://eth.drpc.org")
TOKENS = {"USDC": "0xA0b86991c6218b36c1d19D4a2e9Eb0Ce3606eB48", "USDT": "0xdAC17F958D2ee523a2206206994597C13D831ec7"}
STRIPE = "https://api.stripe.com/v1"
TTL = 60
BRANDS = ("visa", "mastercard", "elo", "amex", "hipercard", "outro")
COLORS = ("menta", "floresta", "grafite", "lima", "areia")
CURRENCIES = ("usd", "eur", "gbp")
PAN = re.compile(r"(?:\d[ .-]?){12,}")


def _no_pan(v: str | None) -> str | None:
    if v and PAN.search(v):
        raise ValueError("não escreva o número do cartão aqui")
    return v.strip() if v else v


class SaveCardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")  # number/cvc no corpo = pedido recusado
    nickname: str = Field(min_length=1, max_length=40)
    holder: str | None = Field(default=None, max_length=60)
    brand: str = Field(default="outro", max_length=12)
    last4: str = Field(pattern=r"^[0-9]{4}$")
    exp: str = Field(pattern=r"^(0[1-9]|1[0-2])/[0-9]{2}$")
    balance_usd: float | None = Field(default=None, ge=0, le=1e9)
    color: str = Field(default="floresta", max_length=12)
    _pan = field_validator("nickname", "holder")(_no_pan)


class PatchCardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nickname: str | None = Field(default=None, min_length=1, max_length=40)
    balance_usd: float | None = Field(default=None, ge=0, le=1e9)
    color: str | None = Field(default=None, max_length=12)
    _pan = field_validator("nickname")(_no_pan)


class IssueCardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nickname: str = Field(min_length=1, max_length=40)
    monthly_limit: float = Field(gt=0, le=1e6)
    color: str = Field(default="menta", max_length=12)
    request_id: str = Field(pattern=r"^[A-Za-z0-9-]{8,64}$")  # o mesmo clique nunca emite dois cartões
    _pan = field_validator("nickname")(_no_pan)


class IssuerIn(BaseModel):
    secret_key: str = Field(pattern=r"^(sk|rk)_(live|test)_[A-Za-z0-9_]{8,300}$")
    cardholder_id: str | None = Field(default=None, pattern=r"^ich_[A-Za-z0-9]{4,60}$")
    currency: str = Field(default="usd", max_length=3)


class StatusIn(BaseModel):
    frozen: bool


class IssuerError(Exception):
    pass


class Bank:
    def __init__(self, store, http: httpx.Client):
        self.store, self.http, self.prices = store, http, Prices(http)
        self.cache: dict[tuple, tuple[dict, float]] = {}
        store.q("CREATE TABLE IF NOT EXISTS account_cards (id TEXT PRIMARY KEY, user_id TEXT, kind TEXT, nickname TEXT, "
                "holder TEXT, brand TEXT, last4 TEXT, exp TEXT, balance_usd REAL, color TEXT, status TEXT, "
                "external_id TEXT, monthly_limit REAL, currency TEXT, created REAL)")
        store.q("CREATE TABLE IF NOT EXISTS card_issuer (user_id TEXT PRIMARY KEY, secret TEXT, cardholder_id TEXT, "
                "cardholder_name TEXT, currency TEXT, updated REAL)")

    # ------------------------------------------------------------------ blockchain
    def _btc(self, addr: str) -> list[dict]:
        for base in BTC_APIS:
            try:
                r = self.http.get(f"{base}/address/{addr}", timeout=12)
                r.raise_for_status()
                d = r.json()
                sats = sum(d[k]["funded_txo_sum"] - d[k]["spent_txo_sum"] for k in ("chain_stats", "mempool_stats"))
                return [{"asset": "BTC", "amount": sats / 1e8}]
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue
        raise ConnectionError("btc")

    def _eth(self, addr: str) -> list[dict]:
        data = "0x70a08231" + addr[2:].lower().rjust(64, "0")  # balanceOf(address)
        calls = [("eth_getBalance", [addr, "latest"])] + [
            ("eth_call", [{"to": c, "data": data}, "latest"]) for c in TOKENS.values()]
        body = [{"jsonrpc": "2.0", "id": i, "method": m, "params": p} for i, (m, p) in enumerate(calls)]
        for url in ETH_RPCS:
            try:
                r = self.http.post(url, json=body, timeout=12)
                r.raise_for_status()
                got = {x["id"]: int(x["result"], 16) for x in r.json()}
                out = [{"asset": "ETH", "amount": got[0] / 1e18}]
                return out + [{"asset": t, "amount": got[i] / 1e6} for i, t in enumerate(TOKENS, 1) if got[i]]
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue
        raise ConnectionError("eth")

    def balance(self, coin: str, addr: str) -> dict:
        """{status, assets:[{asset, amount, usd}], usd}. status: ok | private | unavailable."""
        if coin == "XMR":
            return {"status": "private", "assets": [], "usd": None}
        hit = self.cache.get((coin, addr))
        if hit and time.time() - hit[1] < TTL:
            return hit[0]
        try:
            assets = self._btc(addr) if coin == "BTC" else self._eth(addr)
        except ConnectionError:
            return {"status": "unavailable", "assets": [], "usd": None}
        for a in assets:
            try:  # USDC e USDT valem 1 dólar por desenho
                a["usd"] = a["amount"] * (1.0 if a["asset"] in TOKENS or not a["amount"] else
                                          self.prices.usd({"BTC": "bitcoin", "ETH": "ethereum"}[a["asset"]]))
            except HTTPException:
                a["usd"] = None
        known = all(a["usd"] is not None for a in assets)
        out = {"status": "ok", "assets": assets, "usd": sum(a["usd"] for a in assets) if known else None}
        if known:
            if len(self.cache) > 5000:
                self.cache.clear()
            self.cache[(coin, addr)] = (out, time.time())
        return out

    # ------------------------------------------------------------------ emissor (Stripe Issuing do cliente)
    def stripe(self, secret: str, method: str, path: str, *, idem: str | None = None, **kw) -> dict:
        try:
            r = self.http.request(method, STRIPE + path, timeout=20, headers={
                "authorization": f"Bearer {secret}", **({"idempotency-key": idem} if idem else {})}, **kw)
            data = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise IssuerError("o Stripe não respondeu") from e
        if r.status_code >= 400:
            raise IssuerError(str((data.get("error") or {}).get("message") or f"HTTP {r.status_code}")[:300])
        return data

    def issuer(self, user_id: str) -> dict | None:
        got = self.store.q("SELECT secret, cardholder_id, cardholder_name, currency FROM card_issuer WHERE user_id=?",
                           (user_id,))
        return dict(zip(("secret", "cardholder_id", "name", "currency"), got[0])) if got else None

    def issuer_view(self, user_id: str) -> dict:
        i = self.issuer(user_id)
        if not i:
            return {"configured": False, "provider": "Stripe Issuing"}
        return {"configured": True, "provider": "Stripe Issuing", "holder": i["name"], "currency": i["currency"],
                "test": "_test_" in i["secret"][:8]}

    def issuer_balance(self, user_id: str) -> dict | None:
        """Saldo disponível para os cartões emitidos: é um só para todos, não por cartão."""
        i = self.issuer(user_id)
        if not i:
            return None
        hit = self.cache.get(("issuer", user_id))
        if hit and time.time() - hit[1] < TTL:
            return hit[0]
        try:
            d = self.stripe(i["secret"], "GET", "/balance")
        except IssuerError as e:
            return {"status": "unavailable", "amount": None, "currency": i["currency"], "message": str(e)}
        avail = (d.get("issuing") or {}).get("available") or []
        amount = sum(x["amount"] for x in avail if x.get("currency") == i["currency"]) / 100
        out = {"status": "ok", "amount": amount, "currency": i["currency"]}
        self.cache[("issuer", user_id)] = (out, time.time())
        return out

    # ------------------------------------------------------------------ visão geral
    def cards(self, user_id: str) -> list[dict]:
        keys = ("id", "kind", "nickname", "holder", "brand", "last4", "exp", "balance_usd", "color", "status",
                "monthly_limit", "currency", "created")
        rows = self.store.q(f"SELECT {', '.join(keys)} FROM account_cards WHERE user_id=? ORDER BY created DESC", (user_id,))
        return [dict(zip(keys, r)) for r in rows]

    def summary(self, user_id: str) -> dict:
        rows = self.store.q("SELECT id, coin, address, label, kind FROM account_wallets WHERE user_id=? ORDER BY created",
                            (user_id,))
        uniq = list(dict.fromkeys((r[1], r[2].lower() if r[1] == "ETH" else r[2]) for r in rows))
        with ThreadPoolExecutor(6) as pool:
            issuer_job = pool.submit(self.issuer_balance, user_id)
            bal = dict(zip(uniq, pool.map(lambda x: self.balance(*x), uniq)))
            iss = issuer_job.result()
        cards = self.cards(user_id)
        saved = sum(c["balance_usd"] or 0 for c in cards if c["kind"] == "saved")
        test = self.issuer_view(user_id).get("test")
        issued = iss["amount"] if iss and iss["status"] == "ok" and iss["currency"] == "usd" and not test else 0
        crypto = sum(b["usd"] or 0 for b in bal.values())  # endereço repetido conta uma vez só
        missing = [c for (c, _a), b in bal.items() if b["usd"] is None]
        if iss and (iss["status"] != "ok" or (iss["currency"] != "usd" and iss["amount"])):
            missing.append("cartões emitidos")
        wallets = [{"id": r[0], "coin": r[1], "coin_name": COIN_NAME.get(r[1], r[1]), "address": r[2], "label": r[3],
                    "kind": r[4] or "receive", **bal[(r[1], r[2].lower() if r[1] == "ETH" else r[2])]} for r in rows]
        return {"total_usd": crypto + saved + issued, "crypto_usd": crypto, "cards_usd": saved + issued,
                "partial": sorted(set(missing)), "wallets": wallets, "cards": cards,
                "issuer": {**self.issuer_view(user_id), "balance": iss}, "limit": limit_state(self.store, user_id),
                "updated": time.time()}

    def summary_text(self, user_id: str) -> str:
        s = self.summary(user_id)
        lines = [f"Saldo total: US$ {s['total_usd']:.2f}" + (" (parcial)" if s["partial"] else "")]
        for w in s["wallets"]:
            if w["status"] == "ok":
                val = ", ".join(f"{a['amount']:.8g} {a['asset']}" for a in w["assets"])
            else:
                val = "saldo privado" if w["status"] == "private" else "saldo indisponível agora"
            lines.append(f"- {w['label'] or w['coin_name']}: {val}")
        for c in s["cards"]:
            info = f"US$ {c['balance_usd']:.2f} (informado pelo dono)" if c["balance_usd"] is not None else "sem saldo próprio"
            lines.append(f"- Cartão {c['nickname']} final {c['last4']}: {info}")
        return "\n".join(lines)


def mount(app: FastAPI, *, store, http, current_user, csrf, require_key, owner_of) -> Bank:
    bank = Bank(store, http)
    app.state.bank = bank

    def color(v: str) -> str:
        return v if v in COLORS else COLORS[0]

    def find(user: dict, cid: str) -> tuple:
        got = store.q("SELECT kind, external_id FROM account_cards WHERE id=? AND user_id=?", (cid, user["id"]))
        if not got:
            raise HTTPException(404, {"code": "card_not_found", "message": "cartão não encontrado"})
        return got[0]

    def card(user_id: str, cid: str) -> dict:
        return next(c for c in bank.cards(user_id) if c["id"] == cid)

    def issuer_call(user: dict, *a, **kw) -> dict:
        i = bank.issuer(user["id"])
        if not i:
            raise HTTPException(409, {"code": "issuer_missing", "message": "ligue o seu emissor (Stripe Issuing) primeiro"})
        try:
            return bank.stripe(i["secret"], *a, **kw)
        except IssuerError as e:
            raise HTTPException(502, {"code": "issuer_error", "message": f"Stripe: {e}"}) from None

    @app.get("/account/bank")
    def overview(user: dict = Depends(current_user)):
        return bank.summary(user["id"])

    @app.post("/account/cards", dependencies=[Depends(csrf)], status_code=201)
    def save_card(body: SaveCardIn, user: dict = Depends(current_user)):
        if body.brand not in BRANDS:
            raise HTTPException(422, {"code": "bad_brand", "message": "bandeira inválida"})
        cid = "card_" + secrets.token_hex(6)
        store.q("INSERT INTO account_cards VALUES (?,?,'saved',?,?,?,?,?,?,?,'active',NULL,NULL,'usd',?)",
                (cid, user["id"], body.nickname, body.holder, body.brand, body.last4, body.exp, body.balance_usd,
                 color(body.color), time.time()))
        return card(user["id"], cid)

    @app.patch("/account/cards/{cid}", dependencies=[Depends(csrf)])
    def patch_card(cid: str, body: PatchCardIn, user: dict = Depends(current_user)):
        kind, _ = find(user, cid)
        vals = body.model_dump(exclude_unset=True)
        if kind == "issued" and "balance_usd" in vals:
            raise HTTPException(422, {"code": "issuer_balance", "message": "o saldo deste cartão vem do emissor"})
        if "color" in vals:
            vals["color"] = color(vals["color"] or "")
        for k in ("nickname", "balance_usd", "color"):  # nomes de coluna fixos, nunca do pedido
            if k in vals and not (k == "nickname" and not vals[k]):
                store.q(f"UPDATE account_cards SET {k}=? WHERE id=?", (vals[k], cid))
        return card(user["id"], cid)

    @app.post("/account/cards/issue", dependencies=[Depends(csrf)], status_code=201)
    def issue_card(body: IssueCardIn, user: dict = Depends(current_user)):
        i = bank.issuer(user["id"])
        cur = i["currency"] if i else "usd"
        d = issuer_call(user, "POST", "/issuing/cards", idem=f"{user['id']}-{body.request_id}", data={
            "cardholder": i["cardholder_id"] if i else "", "currency": cur, "type": "virtual", "status": "active",
            "spending_controls[spending_limits][0][amount]": str(round(body.monthly_limit * 100)),
            "spending_controls[spending_limits][0][interval]": "monthly"})
        dup = store.q("SELECT id FROM account_cards WHERE user_id=? AND external_id=?", (user["id"], d["id"]))
        if dup:
            return card(user["id"], dup[0][0])
        cid = "card_" + secrets.token_hex(6)
        store.q("INSERT INTO account_cards VALUES (?,?,'issued',?,?,?,?,?,NULL,?,?,?,?,?,?)",
                (cid, user["id"], body.nickname, i["name"], str(d.get("brand") or "visa").lower(), d["last4"],
                 f"{int(d['exp_month']):02d}/{int(d['exp_year']) % 100:02d}", color(body.color),
                 d.get("status") or "active", d["id"], body.monthly_limit, cur, time.time()))
        return card(user["id"], cid)

    @app.post("/account/cards/{cid}/freeze", dependencies=[Depends(csrf)])
    def freeze(cid: str, body: StatusIn, user: dict = Depends(current_user)):
        kind, ext = find(user, cid)
        if kind != "issued":
            raise HTTPException(422, {"code": "saved_card", "message": "bloqueie este cartão no app do seu banco"})
        d = issuer_call(user, "POST", f"/issuing/cards/{ext}", data={"status": "inactive" if body.frozen else "active"})
        store.q("UPDATE account_cards SET status=? WHERE id=?", (d.get("status"), cid))
        return card(user["id"], cid)

    @app.delete("/account/cards/{cid}", dependencies=[Depends(csrf)])
    def delete_card(cid: str, user: dict = Depends(current_user)):
        kind, ext = find(user, cid)
        if kind == "issued":  # cancelar no emissor é definitivo; a tela pede confirmação
            issuer_call(user, "POST", f"/issuing/cards/{ext}", data={"status": "canceled"})
        store.q("DELETE FROM account_cards WHERE id=?", (cid,))
        return {"id": cid, "deleted": True}

    @app.put("/account/card-issuer", dependencies=[Depends(csrf)])
    def set_issuer(body: IssuerIn, user: dict = Depends(current_user)):
        if body.currency not in CURRENCIES:
            raise HTTPException(422, {"code": "bad_currency", "message": "moeda do emissor: usd, eur ou gbp"})
        try:
            if body.cardholder_id:
                h = bank.stripe(body.secret_key, "GET", f"/issuing/cardholders/{body.cardholder_id}")
            else:
                got = bank.stripe(body.secret_key, "GET", "/issuing/cardholders",
                                  params={"status": "active", "limit": 1}).get("data") or []
                if not got:
                    raise IssuerError("crie um titular (cardholder) no painel do Stripe Issuing e tente de novo")
                h = got[0]
        except IssuerError as e:
            raise HTTPException(422, {"code": "issuer_rejected", "message": f"Stripe: {e}"}) from None
        store.q("INSERT INTO card_issuer VALUES (?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET secret=excluded.secret, "
                "cardholder_id=excluded.cardholder_id, cardholder_name=excluded.cardholder_name, "
                "currency=excluded.currency, updated=excluded.updated",
                (user["id"], body.secret_key, h["id"], h.get("name"), body.currency, time.time()))
        bank.cache.pop(("issuer", user["id"]), None)
        return bank.issuer_view(user["id"])

    @app.delete("/account/card-issuer", dependencies=[Depends(csrf)])
    def del_issuer(user: dict = Depends(current_user)):
        if store.q("SELECT 1 FROM account_cards WHERE user_id=? AND kind='issued'", (user["id"],)):
            raise HTTPException(409, {"code": "issuer_in_use", "message": "cancele os cartões emitidos antes de desligar o emissor"})
        store.q("DELETE FROM card_issuer WHERE user_id=?", (user["id"],))
        bank.cache.pop(("issuer", user["id"]), None)
        return {"configured": False}

    def owner(key: dict) -> str:
        oid = key.get("owner") or owner_of(key)
        if not oid:
            raise HTTPException(422, {"code": "account_required", "message": "use uma chave de conta"})
        return oid

    @app.get("/v1/wallet/balance")
    def api_balance(key: dict = Depends(require_key)):
        s = bank.summary(owner(key))
        return {k: s[k] for k in ("total_usd", "crypto_usd", "cards_usd", "partial", "wallets", "updated")}

    @app.get("/v1/cards")
    def api_cards(key: dict = Depends(require_key)):
        return {"cards": bank.cards(owner(key))}

    return bank
