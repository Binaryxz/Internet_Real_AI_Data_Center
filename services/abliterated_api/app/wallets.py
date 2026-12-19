"""Carteiras cripto de RECEBIMENTO da conta (o "dar carteiras para os agentes" do dono).

O que FAZ: a conta guarda os próprios endereços de recebimento (BTC, Monero, Ethereum) com um rótulo,
para exibir — por exemplo, o agente do cliente mostra onde receber. Endereço público não é segredo.

O que NÃO faz: não custodia, não guarda chave privada, não movimenta nem gasta nada. Gasto automático
por agente é decisão do dono (CLAUDE.md) e NÃO está implementado. Isto é só recebimento/exibição.
"""
from __future__ import annotations

import re
import secrets
import time

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

# Validação conservadora por moeda. Só o formato do endereço público; nada de chave privada.
COIN_RE = {
    "BTC": re.compile(r"^(bc1[0-9ac-hj-np-z]{11,71}|[13][1-9A-HJ-NP-Za-km-z]{25,39})$"),
    "XMR": re.compile(r"^[48][0-9A-Za-z]{94}$"),
    "ETH": re.compile(r"^0x[0-9a-fA-F]{40}$"),
}
COINS = list(COIN_RE)
COIN_NAME = {"BTC": "Bitcoin", "XMR": "Monero", "ETH": "Ethereum"}


class WalletIn(BaseModel):
    coin: str = Field(min_length=2, max_length=4)
    address: str = Field(min_length=10, max_length=120)
    label: str | None = Field(default=None, max_length=80)


def mount(app: FastAPI, *, store, current_user, csrf) -> None:
    store.q("CREATE TABLE IF NOT EXISTS account_wallets (id TEXT PRIMARY KEY, user_id TEXT, coin TEXT, "
            "address TEXT, label TEXT, created REAL)")

    def row(r: tuple) -> dict:
        return {"id": r[0], "coin": r[1], "coin_name": COIN_NAME.get(r[1], r[1]), "address": r[2],
                "label": r[3], "created": r[4]}

    def own(user: dict, wid: str) -> None:
        if not store.q("SELECT 1 FROM account_wallets WHERE id=? AND user_id=?", (wid, user["id"])):
            raise HTTPException(404, {"code": "wallet_not_found"})

    @app.get("/public/wallet-coins")
    def coins():
        return {"coins": [{"code": c, "name": COIN_NAME[c]} for c in COINS],
                "note": "Só endereços de recebimento. A Binary não custodia nem movimenta fundos; o endereço é seu."}

    @app.get("/account/wallets")
    def list_wallets(user: dict = Depends(current_user)):
        rows = store.q("SELECT id, coin, address, label, created FROM account_wallets WHERE user_id=? "
                       "ORDER BY created DESC", (user["id"],))
        return [row(r) for r in rows]

    @app.post("/account/wallets", dependencies=[Depends(csrf)], status_code=201)
    def add_wallet(body: WalletIn, user: dict = Depends(current_user)):
        coin = body.coin.upper()
        if coin not in COIN_RE:
            raise HTTPException(422, {"code": "unknown_coin", "coins": COINS})
        addr = body.address.strip()
        if not COIN_RE[coin].match(addr):
            raise HTTPException(422, {"code": "bad_address", "message": f"endereço {COIN_NAME[coin]} inválido"})
        wid = "wal_" + secrets.token_hex(6)
        store.q("INSERT INTO account_wallets (id, user_id, coin, address, label, created) VALUES (?,?,?,?,?,?)",
                (wid, user["id"], coin, addr, body.label, time.time()))
        return {"id": wid, "coin": coin, "address": addr}

    @app.delete("/account/wallets/{wid}", dependencies=[Depends(csrf)])
    def delete_wallet(wid: str, user: dict = Depends(current_user)):
        own(user, wid)
        store.q("DELETE FROM account_wallets WHERE id=?", (wid,))
        return {"id": wid, "deleted": True}
