"""Pagamentos: cartão (Stripe Checkout), Bitcoin (xpub do operador) e Monero (carteira só de visualização).

Como o Mullvad: a conta é só um número, e o crédito entra quando o pagamento é confirmado.

- Nenhuma chave de pagamento vai para variável de ambiente (a spec da Flux é pública). O operador
  configura pelo painel; os valores ficam no banco, no volume persistente, e a API só devolve se
  estão configurados (nunca o valor).
- Bitcoin: o servidor nunca tem chave privada. Cada fatura deriva um endereço novo da xpub/zpub
  (BIP84, m/0/i) e o saldo é conferido no mempool.space.
- Monero: o servidor roda o monero-wallet-rpc com uma carteira só de visualização (endereço + chave
  privada de visualização), cria um subendereço por fatura e lê as entradas. Não consegue gastar.
- Endereço fixo (sem xpub/chave de visualização): cada fatura pede um valor único (alguns satoshis
  ou piconeros a mais), que identifica quem pagou. Bitcoin é conferido sozinho pelo valor exato no
  mempool.space; Monero sem chave de visualização não dá para ver de fora, então o operador confirma.
- Cartão: Stripe Checkout. O crédito entra pelo webhook assinado ou quando a fatura é consultada.
- Cotação travada por 60 min. Valor recebido depois disso é creditado pela cotação do momento.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import shutil
import subprocess
import tarfile
import threading
import time
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from .qr import qr_data_uri

MICRO = 1_000_000
QUOTE_MIN = 60
WATCH_HOURS = 72
SCALE = {"bitcoin": 10 ** 8, "monero": 10 ** 12}
COIN = {"bitcoin": "BTC", "monero": "XMR"}
MONERO_VERSION = "v0.18.5.4"
MONERO_TARBALL = f"monero-linux-x64-{MONERO_VERSION}.tar.bz2"
MONERO_SHA256 = "ba2928962c101b609434bf8c1b43ad59ebe96c5525977284ca599d8bf0f02d10"
BTC_ADDR = __import__("re").compile(r"^(bc1[02-9ac-hj-np-z]{11,87}|tb1[02-9ac-hj-np-z]{11,87}|[13][1-9A-HJ-NP-Za-km-z]{25,34})$")
DEFAULT_XMR_DAEMON = "xmr-node.cakewallet.com:18081"

# ===================================================================== Bitcoin: derivação de endereços
_P = 2 ** 256 - 2 ** 32 - 977
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
      0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_BECH = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
# versão do xpub → (rede, observação). Todos viram P2WPKH (bc1q…/tb1q…): use a zpub/vpub da carteira (BIP84).
_XPUB_VERSIONS = {"0488b21e": "main", "04b24746": "main", "043587cf": "test", "045f1cf6": "test"}


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    if p[0] == q[0] and (p[1] + q[1]) % _P == 0:
        return None
    if p == q:
        lam = 3 * p[0] * p[0] * pow(2 * p[1], -1, _P) % _P
    else:
        lam = (q[1] - p[1]) * pow(q[0] - p[0], -1, _P) % _P
    x = (lam * lam - p[0] - q[0]) % _P
    return x, (lam * (p[0] - x) - p[1]) % _P


def _mul(k: int, pt=_G):
    out = None
    while k:
        if k & 1:
            out = _add(out, pt)
        pt = _add(pt, pt)
        k >>= 1
    return out


def _decompress(b: bytes):
    x = int.from_bytes(b[1:], "big")
    y = pow((pow(x, 3, _P) + 7) % _P, (_P + 1) // 4, _P)
    if y % 2 != b[0] % 2:
        y = _P - y
    return x, y


def _compress(pt) -> bytes:
    return bytes([2 + (pt[1] & 1)]) + pt[0].to_bytes(32, "big")


def _b58check_decode(s: str) -> bytes:
    n = 0
    for ch in s:
        if ch not in _B58:
            raise ValueError("caractere inválido")
        n = n * 58 + _B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    raw = b"\0" * (len(s) - len(s.lstrip("1"))) + raw
    data, chk = raw[:-4], raw[-4:]
    if hashlib.sha256(hashlib.sha256(data).digest()).digest()[:4] != chk:
        raise ValueError("checksum inválido")
    return data


def _ripemd160(data: bytes) -> bytes:
    try:
        return hashlib.new("ripemd160", data).digest()
    except ValueError:  # OpenSSL 3 sem o provedor legado
        return _ripemd160_py(data)


def _ripemd160_py(msg: bytes) -> bytes:
    rl = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8,
          3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12, 1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2,
          4, 0, 5, 9, 7, 12, 2, 10, 14, 1, 3, 8, 11, 6, 15, 13]
    rr = [5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12, 6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2,
          15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13, 8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14,
          12, 15, 10, 4, 1, 5, 8, 7, 6, 2, 13, 14, 0, 3, 9, 11]
    sl = [11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8, 7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13, 12,
          11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5, 11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6, 5, 12,
          9, 15, 5, 11, 6, 8, 13, 12, 5, 12, 13, 14, 11, 8, 5, 6]
    sr = [8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6, 9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13, 11,
          9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5, 15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5, 15, 8,
          8, 5, 12, 9, 12, 5, 14, 6, 8, 13, 6, 5, 15, 13, 11, 11]
    kl = [0x00000000, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E]
    kr = [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0x00000000]
    M = 0xFFFFFFFF

    def f(j, x, y, z):
        if j < 16:
            return x ^ y ^ z
        if j < 32:
            return (x & y) | (~x & z)
        if j < 48:
            return (x | ~y) ^ z
        if j < 64:
            return (x & z) | (y & ~z)
        return x ^ (y | ~z)

    def rol(x, n):
        return ((x << n) | (x >> (32 - n))) & M

    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    ml = len(msg) * 8
    msg = msg + b"\x80" + b"\0" * ((55 - len(msg)) % 64) + ml.to_bytes(8, "little")
    for off in range(0, len(msg), 64):
        x = [int.from_bytes(msg[off + 4 * i: off + 4 * i + 4], "little") for i in range(16)]
        al, bl, cl, dl, el = h
        ar, br, cr, dr, er = h
        for j in range(80):
            t = (rol((al + (f(j, bl, cl, dl) & M) + x[rl[j]] + kl[j // 16]) & M, sl[j]) + el) & M
            al, el, dl, cl, bl = el, dl, rol(cl, 10), bl, t
            t = (rol((ar + (f(79 - j, br, cr, dr) & M) + x[rr[j]] + kr[j // 16]) & M, sr[j]) + er) & M
            ar, er, dr, cr, br = er, dr, rol(cr, 10), br, t
        t = (h[1] + cl + dr) & M
        h[1] = (h[2] + dl + er) & M
        h[2] = (h[3] + el + ar) & M
        h[3] = (h[4] + al + br) & M
        h[4] = (h[0] + bl + cr) & M
        h[0] = t
    return b"".join(v.to_bytes(4, "little") for v in h)


def _polymod(values) -> int:
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        b = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i in range(5):
            chk ^= gen[i] if (b >> i) & 1 else 0
    return chk


def _segwit_v0(hrp: str, prog: bytes) -> str:
    acc, bits, data = 0, 0, [0]
    for b in prog:
        acc = (acc << 8) | b
        bits += 8
        while bits >= 5:
            bits -= 5
            data.append((acc >> bits) & 31)
    if bits:
        data.append((acc << (5 - bits)) & 31)
    hx = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    poly = _polymod(hx + data + [0] * 6) ^ 1
    return hrp + "1" + "".join(_BECH[d] for d in data + [(poly >> 5 * (5 - i)) & 31 for i in range(6)])


def parse_xpub(xpub: str) -> dict:
    """Lê a chave pública estendida da conta (m/84'/0'/0'). Recusa ypub (P2SH) e chave privada."""
    try:
        raw = _b58check_decode(xpub.strip())
    except ValueError as e:
        raise ValueError(f"xpub inválida: {e}") from None
    if len(raw) != 78:
        raise ValueError("xpub inválida: tamanho")
    ver = raw[:4].hex()
    if ver not in _XPUB_VERSIONS:
        raise ValueError("use a zpub (ou xpub) da carteira BIP84 nativa segwit; ypub e chaves privadas não servem")
    key = raw[45:]
    if key[0] not in (2, 3):
        raise ValueError("isto é uma chave privada: envie só a chave pública")
    return {"net": _XPUB_VERSIONS[ver], "chain": raw[13:45], "key": key}


def _ckd_pub(key: bytes, chain: bytes, i: int) -> tuple[bytes, bytes]:
    digest = hmac.new(chain, key + i.to_bytes(4, "big"), hashlib.sha512).digest()
    il = int.from_bytes(digest[:32], "big")
    if il >= _N:
        raise ValueError("índice inválido")
    return _compress(_add(_mul(il), _decompress(key))), digest[32:]


def btc_address(xpub: str, index: int) -> str:
    x = parse_xpub(xpub)
    key, chain = _ckd_pub(x["key"], x["chain"], 0)  # cadeia de recebimento
    key, _ = _ckd_pub(key, chain, index)
    return _segwit_v0("bc" if x["net"] == "main" else "tb",
                      _ripemd160(hashlib.sha256(key).digest()))


# ===================================================================== serviços externos
class Prices:
    """Cotação em dólar, com cache de 2 min e duas fontes."""

    def __init__(self, http: httpx.Client):
        self.http, self.cache = http, {}

    def usd(self, method: str) -> float:
        hit = self.cache.get(method)
        if hit and time.time() - hit[1] < 120:
            return hit[0]
        price = None
        try:
            ids = {"bitcoin": "bitcoin", "monero": "monero", "ethereum": "ethereum"}[method]
            r = self.http.get("https://api.coingecko.com/api/v3/simple/price",
                              params={"ids": ids, "vs_currencies": "usd"}, timeout=15)
            r.raise_for_status()
            price = float(r.json()[ids]["usd"])
        except Exception:  # noqa: BLE001
            pair = {"bitcoin": "XBTUSD", "monero": "XMRUSD", "ethereum": "ETHUSD"}[method]
            try:
                r = self.http.get("https://api.kraken.com/0/public/Ticker", params={"pair": pair}, timeout=15)
                r.raise_for_status()
                price = float(next(iter(r.json()["result"].values()))["c"][0])
            except Exception:  # noqa: BLE001
                price = None
        if not price or price <= 0:
            raise HTTPException(503, {"code": "price_unavailable", "message": "cotação indisponível agora"})
        self.cache[method] = (price, time.time())
        return price


class Mempool:
    """Saldo recebido por um endereço Bitcoin (confirmado com N confirmações e pendente)."""

    def __init__(self, http: httpx.Client):
        self.http = http

    def received(self, address: str, min_conf: int) -> tuple[int, int]:
        base = "https://mempool.space/api" if address.startswith("bc1") else "https://mempool.space/testnet4/api"
        txs = self.http.get(f"{base}/address/{address}/txs", timeout=20)
        txs.raise_for_status()
        tip = int(self.http.get(f"{base}/blocks/tip/height", timeout=20).text)
        conf = pend = 0
        for tx in txs.json():
            got = sum(o.get("value", 0) for o in tx.get("vout", []) if o.get("scriptpubkey_address") == address)
            st = tx.get("status", {})
            if st.get("confirmed") and tip - st.get("block_height", tip) + 1 >= min_conf:
                conf += got
            else:
                pend += got
        return conf, pend


    def find_exact(self, address: str, amount: int, since: float, min_conf: int, taken: set[str]) -> tuple[int, int, str | None]:
        """Endereço fixo: procura uma saída com exatamente `amount` sats, vista depois de `since`."""
        base = "https://mempool.space/api" if address.startswith("bc1") else "https://mempool.space/testnet4/api"
        txs = self.http.get(f"{base}/address/{address}/txs", timeout=20)
        txs.raise_for_status()
        tip = int(self.http.get(f"{base}/blocks/tip/height", timeout=20).text)
        for tx in txs.json():
            if tx.get("txid") in taken:
                continue
            if not any(o.get("scriptpubkey_address") == address and o.get("value") == amount for o in tx.get("vout", [])):
                continue
            st = tx.get("status", {})
            if st.get("confirmed") and st.get("block_time", since) < since - 900:
                continue  # anterior à fatura
            if st.get("confirmed") and tip - st.get("block_height", tip) + 1 >= min_conf:
                return amount, 0, tx["txid"]
            return 0, amount, tx["txid"]
        return 0, 0, None


class Stripe:
    API = "https://api.stripe.com/v1"

    def __init__(self, http: httpx.Client):
        self.http = http

    def create(self, secret: str, usd: float, invoice_id: str, success: str, cancel: str) -> tuple[str, str]:
        form = {"mode": "payment", "success_url": success, "cancel_url": cancel, "client_reference_id": invoice_id,
                "metadata[invoice]": invoice_id, "line_items[0][quantity]": "1",
                "line_items[0][price_data][currency]": "usd",
                "line_items[0][price_data][unit_amount]": str(int(round(usd * 100))),
                "line_items[0][price_data][product_data][name]": "Créditos Binary AI OS · Abliterated"}
        r = self.http.post(f"{self.API}/checkout/sessions", content=urlencode(form), timeout=30,
                           headers={"authorization": f"Bearer {secret}",
                                    "content-type": "application/x-www-form-urlencoded"})
        if r.status_code >= 400:
            raise HTTPException(502, {"code": "card_provider_error", "message": "o Stripe recusou criar o pagamento"})
        d = r.json()
        return d["id"], d["url"]

    def paid_cents(self, secret: str, session_id: str) -> int:
        r = self.http.get(f"{self.API}/checkout/sessions/{session_id}", timeout=30,
                          headers={"authorization": f"Bearer {secret}"})
        r.raise_for_status()
        d = r.json()
        return int(d.get("amount_total") or 0) if d.get("payment_status") == "paid" else 0

    @staticmethod
    def verify(payload: bytes, header: str, secret: str, tolerance: int = 300) -> dict:
        parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
        ts = next((v for k, v in parts if k == "t"), None)
        sigs = [v for k, v in parts if k == "v1"]
        if not ts or not sigs or abs(time.time() - int(ts)) > tolerance:
            raise ValueError("assinatura ausente ou velha")
        want = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
        if not any(hmac.compare_digest(want, s) for s in sigs):
            raise ValueError("assinatura inválida")
        return json.loads(payload)


class MoneroWallet:
    """monero-wallet-rpc local com carteira só de visualização. Sobe sob demanda."""

    def __init__(self, data_dir: Path, http: httpx.Client, port: int = 18083):
        self.dir, self.http, self.port = data_dir / "xmr", http, port
        self.proc: subprocess.Popen | None = None
        self.cfg: dict = {}
        self.state, self.lock = "desligada", threading.Lock()

    # -- instalação
    def binary(self) -> Path | None:
        env = os.environ.get("ABLIT_MONERO_WALLET_RPC")
        if env and Path(env).exists():
            return Path(env)
        for p in (shutil.which("monero-wallet-rpc"), self.dir / "bin" / "monero-wallet-rpc"):
            if p and Path(p).exists():
                return Path(p)
        return None

    def install(self) -> Path:
        self.state = "baixando a carteira Monero"
        (self.dir / "bin").mkdir(parents=True, exist_ok=True)
        tar = self.dir / MONERO_TARBALL
        with httpx.stream("GET", f"https://downloads.getmonero.org/cli/{MONERO_TARBALL}", follow_redirects=True,
                          timeout=600) as r:
            r.raise_for_status()
            h = hashlib.sha256()
            with open(tar, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    h.update(chunk)
                    f.write(chunk)
        if h.hexdigest() != MONERO_SHA256:
            tar.unlink(missing_ok=True)
            raise RuntimeError("sha256 do Monero não confere")
        with tarfile.open(tar) as t:
            m = next(m for m in t.getmembers() if m.name.endswith("/monero-wallet-rpc") and m.isfile())
            src = t.extractfile(m)
            dst = self.dir / "bin" / "monero-wallet-rpc"
            dst.write_bytes(src.read())
            dst.chmod(0o755)
        tar.unlink(missing_ok=True)
        return dst

    # -- RPC
    def rpc(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        r = self.http.post(f"http://127.0.0.1:{self.port}/json_rpc", timeout=timeout,
                           json={"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}})
        r.raise_for_status()
        d = r.json()
        if "error" in d:
            raise RuntimeError(d["error"].get("message") or f"erro do monero-wallet-rpc em {method}")
        return d.get("result", {})

    def configure(self, cfg: dict) -> None:
        changed = {k: cfg.get(k) for k in ("xmr_address", "xmr_view_key", "xmr_daemon", "xmr_restore_height")} != \
                  {k: self.cfg.get(k) for k in ("xmr_address", "xmr_view_key", "xmr_daemon", "xmr_restore_height")}
        self.cfg = dict(cfg)
        if changed and self.proc:
            self.stop()

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def ensure(self) -> None:
        with self.lock:
            if self.proc and self.proc.poll() is None:
                return
            if not (self.cfg.get("xmr_address") and self.cfg.get("xmr_view_key")):
                raise RuntimeError("Monero não configurado")
            exe = self.binary() or self.install()
            wallets = self.dir / "wallets"
            wallets.mkdir(parents=True, exist_ok=True)
            self.state = "ligando a carteira"
            log = open(self.dir / "wallet-rpc.log", "ab")  # noqa: SIM115
            self.proc = subprocess.Popen(
                [str(exe), "--wallet-dir", str(wallets), "--rpc-bind-ip", "127.0.0.1", "--rpc-bind-port",
                 str(self.port), "--disable-rpc-login", "--daemon-address",
                 self.cfg.get("xmr_daemon") or DEFAULT_XMR_DAEMON, "--untrusted-daemon", "--non-interactive",
                 "--log-file", str(self.dir / "monero-wallet-rpc.log"), "--max-log-file-size", "5000000"],
                stdout=log, stderr=log)
            for _ in range(60):
                try:
                    self.rpc("get_version", timeout=3)
                    break
                except Exception:  # noqa: BLE001
                    if self.proc.poll() is not None:
                        raise RuntimeError("monero-wallet-rpc não subiu; veja xmr/wallet-rpc.log") from None
                    time.sleep(1)
            name = "pagamentos-" + hashlib.sha256(self.cfg["xmr_address"].encode()).hexdigest()[:12]
            try:
                self.rpc("open_wallet", {"filename": name, "password": ""})
            except RuntimeError:
                self.rpc("generate_from_keys", {
                    "filename": name, "address": self.cfg["xmr_address"], "viewkey": self.cfg["xmr_view_key"],
                    "password": "", "restore_height": int(self.cfg.get("xmr_restore_height") or 0),
                    "autosave_current": True}, timeout=120)
            self.rpc("auto_refresh", {"enable": True, "period": 60})
            self.state = "no ar"

    def new_address(self, label: str) -> tuple[str, int]:
        self.ensure()
        r = self.rpc("create_address", {"account_index": 0, "label": label})
        self.rpc("store")
        return r["address"], int(r["address_index"])

    def received(self, index: int, min_conf: int) -> tuple[int, int]:
        self.ensure()
        q = {"in": True, "pool": True, "account_index": 0, "subaddr_indices": [index]}
        try:
            r = self.rpc("get_transfers", q)
        except RuntimeError:  # sem nó, o mempool não responde: fica só o que já está nos blocos
            r = self.rpc("get_transfers", {**q, "pool": False})
        conf = sum(t["amount"] for t in r.get("in", []) if int(t.get("confirmations", 0)) >= min_conf)
        pend = sum(t["amount"] for t in r.get("in", []) if int(t.get("confirmations", 0)) < min_conf)
        pend += sum(t["amount"] for t in r.get("pool", []))
        return conf, pend

    def status(self) -> dict:
        out = {"state": self.state}
        if self.proc and self.proc.poll() is None:
            try:
                out["height"] = self.rpc("get_height", timeout=5).get("height")
            except Exception:  # noqa: BLE001
                pass
        return out


# ===================================================================== rotas
# Pacotes de crédito com bônus. Recarga recorrente em cripto não é viável, então "passe" e
# "mensalidade" são pacotes: você paga o preço e recebe mais em crédito (bônus). O preço por
# token continua sendo o mais barato do mercado — os pacotes só adoçam quem usa mais.
PLANS = {
    "passe_dia": {"label": "Passe diário", "price_usd": 10.0, "credit_usd": 12.0, "tag": "Dia"},
    "dev_mes": {"label": "Mensalidade Dev", "price_usd": 20.0, "credit_usd": 25.0, "tag": "Dev"},
}


def plan_catalog() -> list[dict]:
    return [{"id": pid, **p, "bonus_usd": round(p["credit_usd"] - p["price_usd"], 2)} for pid, p in PLANS.items()]


class InvoiceIn(BaseModel):
    method: Literal["card", "bitcoin", "monero"]
    usd: float = Field(ge=5, le=10_000)
    plan: str | None = Field(default=None, max_length=32)


class PayConfigIn(BaseModel):
    stripe_secret: str | None = Field(default=None, max_length=300)
    stripe_webhook_secret: str | None = Field(default=None, max_length=300)
    btc_xpub: str | None = Field(default=None, max_length=200)
    btc_address: str | None = Field(default=None, max_length=100)
    btc_confirmations: int | None = Field(default=None, ge=0, le=12)
    xmr_address: str | None = Field(default=None, max_length=120)
    xmr_view_key: str | None = Field(default=None, max_length=80)
    xmr_restore_height: int | None = Field(default=None, ge=0)
    xmr_daemon: str | None = Field(default=None, max_length=200)
    xmr_confirmations: int | None = Field(default=None, ge=0, le=20)
    public_url: str | None = Field(default=None, max_length=200)


class ManualCreditIn(BaseModel):
    usd: float | None = Field(default=None, gt=0, le=10_000)


SECRET_FIELDS = ("stripe_secret", "stripe_webhook_secret", "xmr_view_key")


class Payments:
    def __init__(self, store, credit_user, data_dir: Path, http: httpx.Client | None = None):
        self.store, self.credit_user = store, credit_user
        self.http = http or httpx.Client(timeout=30)
        self.prices, self.chain, self.stripe = Prices(self.http), Mempool(self.http), Stripe(self.http)
        self.wallet = MoneroWallet(data_dir, self.http)
        self.lock = threading.Lock()
        store.db.executescript("""
            CREATE TABLE IF NOT EXISTS pay_config (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS invoices (id TEXT PRIMARY KEY, user_id TEXT, method TEXT, usd REAL,
              status TEXT, created REAL, expires REAL, address TEXT, addr_index INTEGER, expected INTEGER,
              external_id TEXT, url TEXT, received INTEGER DEFAULT 0, pending INTEGER DEFAULT 0,
              credited_units INTEGER DEFAULT 0, credited_micro INTEGER DEFAULT 0, first_seen REAL, checked REAL);
        """)
        cols = {r[1] for r in store.db.execute("PRAGMA table_info(invoices)")}
        for col, typ in (("mode", "TEXT DEFAULT 'auto'"), ("txid", "TEXT"),
                         ("plan", "TEXT"), ("bonus_micro", "INTEGER DEFAULT 0"), ("bonus_done", "INTEGER DEFAULT 0")):
            if col not in cols:
                store.db.execute(f"ALTER TABLE invoices ADD COLUMN {col} {typ}")
        store.db.commit()
        self.wallet.configure(self.config())

    # -- configuração
    def config(self) -> dict:
        return {k: v for k, v in self.store.q("SELECT k, v FROM pay_config")}

    def set_config(self, body: PayConfigIn) -> None:
        vals = body.model_dump(exclude_none=True)
        if "btc_xpub" in vals and vals["btc_xpub"]:
            try:
                btc_address(vals["btc_xpub"], 0)
            except ValueError as e:
                raise HTTPException(422, {"code": "bad_xpub", "message": str(e)}) from None
        if vals.get("btc_address") and not BTC_ADDR.match(vals["btc_address"].strip()):
            raise HTTPException(422, {"code": "bad_btc_address", "message": "endereço Bitcoin inválido"})
        if vals.get("xmr_address") and not (vals["xmr_address"][0] in "48" and len(vals["xmr_address"]) == 95):
            raise HTTPException(422, {"code": "bad_xmr_address", "message": "endereço Monero inválido"})
        xmr_addr = vals.get("xmr_address", self.config().get("xmr_address", ""))
        if vals.get("xmr_view_key") and xmr_addr.startswith("8"):
            raise HTTPException(422, {"code": "bad_xmr_address",
                                      "message": "para conferir sozinho, use o endereço principal (começa com 4)"})
        if vals.get("xmr_view_key") and not (len(vals["xmr_view_key"]) == 64 and
                                             all(c in "0123456789abcdef" for c in vals["xmr_view_key"].lower())):
            raise HTTPException(422, {"code": "bad_view_key", "message": "a chave de visualização tem 64 hex"})
        for k, v in vals.items():
            v = str(v).strip()
            if v:
                self.store.q("INSERT INTO pay_config VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
            else:
                self.store.q("DELETE FROM pay_config WHERE k=?", (k,))
        self.wallet.configure(self.config())
        if self.enabled()["monero"]:
            threading.Thread(target=self._warm_wallet, daemon=True).start()

    def _warm_wallet(self) -> None:
        try:
            self.wallet.ensure()
        except Exception as e:  # noqa: BLE001
            self.wallet.state = f"erro: {e}"[:200]

    def enabled(self) -> dict:
        c = self.config()
        return {"card": bool(c.get("stripe_secret")), "bitcoin": bool(c.get("btc_xpub") or c.get("btc_address")),
                "monero": bool(c.get("xmr_address"))}

    def modes(self) -> dict:
        c = self.config()
        return {"bitcoin": "auto" if c.get("btc_xpub") else "static",
                "monero": "auto" if c.get("xmr_view_key") and c.get("xmr_address", "").startswith("4") else "manual"}

    def public_config(self) -> dict:
        c = self.config()
        out = {k: ("configurado" if c.get(k) else None) for k in SECRET_FIELDS}
        out.update({k: c.get(k) for k in ("btc_xpub", "btc_address", "btc_confirmations", "xmr_address", "xmr_restore_height",
                                           "xmr_daemon", "xmr_confirmations", "public_url")})
        out["btc_next_index"] = int(c.get("btc_next_index", 0))
        out["enabled"] = self.enabled()
        out["modes"] = self.modes()
        out["monero_wallet"] = self.wallet.status()
        return out

    # -- faturas
    def create(self, user_id: str, body: InvoiceIn, base_url: str) -> dict:
        if not self.enabled()[body.method]:
            raise HTTPException(409, {"code": "method_disabled", "message": "forma de pagamento não configurada"})
        bonus_micro = 0
        if body.plan:
            plan = PLANS.get(body.plan)
            if not plan:
                raise HTTPException(422, {"code": "unknown_plan"})
            body.usd = plan["price_usd"]  # paga o preço do pacote
            bonus_micro = int(round((plan["credit_usd"] - plan["price_usd"]) * MICRO))  # bônus entra quando pago
        open_n = self.store.q("SELECT COUNT(*) FROM invoices WHERE user_id=? AND status IN ('open','detected') "
                              "AND expires > ?", (user_id, time.time()))[0][0]
        if open_n >= 5:
            raise HTTPException(429, {"code": "too_many_open_invoices"})
        iid, now, c = "inv_" + secrets.token_hex(6), time.time(), self.config()
        addr = url = ext = None
        index, expected, mode = None, 0, "auto"
        if body.method == "card":
            base = (c.get("public_url") or base_url).rstrip("/")
            ext, url = self.stripe.create(c["stripe_secret"], body.usd, iid, f"{base}/abliterated#/console/creditos",
                                          f"{base}/abliterated#/console/creditos")
            expires = now + 24 * 3600
        else:
            price = self.prices.usd(body.method)
            expected = math.ceil(body.usd / price * SCALE[body.method])
            mode = self.modes()[body.method]
            if body.method == "monero":
                expected = math.ceil(expected / 10 ** 4) * 10 ** 4  # 8 casas
                if mode == "auto":
                    addr, index = self.wallet.new_address(iid)
                else:
                    addr, expected = c["xmr_address"], self._unique(c["xmr_address"], expected, 10 ** 4)
            elif mode == "auto":
                with self.lock:
                    index = int(self.config().get("btc_next_index", 0))
                    self.store.q("INSERT INTO pay_config VALUES ('btc_next_index', ?) "
                                 "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(index + 1),))
                addr = btc_address(c["btc_xpub"], index)
            else:
                addr = c["btc_address"].strip()
                expected = self._unique(addr, expected, 1)
            expires = now + QUOTE_MIN * 60
        self.store.q("INSERT INTO invoices (id, user_id, method, usd, status, created, expires, address, addr_index, "
                     "expected, external_id, url, mode, plan, bonus_micro) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (iid, user_id, body.method, body.usd, "open", now, expires, addr, index, expected, ext, url, mode,
                      body.plan, bonus_micro))
        return self.get(user_id, iid, refresh=False)

    def _apply_bonus(self, iid: str) -> None:
        """Credita o bônus do pacote uma única vez, quando a fatura fica paga. Chamado com o lock tomado."""
        rows = self._row("WHERE id=?", (iid,))
        if not rows:
            return
        inv = rows[0]
        if inv.get("plan") and inv.get("bonus_micro") and not inv.get("bonus_done") and inv["status"] == "paid":
            self.store.q("UPDATE invoices SET bonus_done=1 WHERE id=?", (iid,))
            self.credit_user(inv["user_id"], inv["bonus_micro"], f"bônus {inv['plan']} {iid}")

    def _unique(self, address: str, base: int, step: int) -> int:
        """Valor único entre as faturas ainda vigiadas deste endereço fixo: base + k·step, k de 1 a 9999."""
        since = time.time() - WATCH_HOURS * 3600
        used = {r[0] for r in self.store.q("SELECT expected FROM invoices WHERE address=? AND created > ?",
                                           (address, since))}
        for _ in range(200):
            v = base + secrets.randbelow(9999) * step + step
            if v not in used:
                return v
        raise HTTPException(503, {"code": "busy", "message": "muitas faturas abertas; tente em instantes"})

    def _row(self, where: str, args: tuple) -> list[dict]:
        cols = ("id", "user_id", "method", "usd", "status", "created", "expires", "address", "addr_index", "expected",
                "external_id", "url", "received", "pending", "credited_units", "credited_micro", "first_seen",
                "checked", "mode", "txid", "plan", "bonus_micro", "bonus_done")
        return [dict(zip(cols, r)) for r in self.store.q(f"SELECT {', '.join(cols)} FROM invoices {where}", args)]

    def view(self, inv: dict) -> dict:
        out = {k: inv[k] for k in ("id", "method", "usd", "status", "created", "expires", "address", "url", "mode")}
        out["credited_usd"] = inv["credited_micro"] / MICRO
        if inv["method"] in SCALE:
            s, coin = SCALE[inv["method"]], COIN[inv["method"]]
            amount = f"{inv['expected'] / s:.8f}".rstrip("0").rstrip(".")
            out.update(coin=coin, amount=amount, received=inv["received"] / s, pending=inv["pending"] / s,
                       uri=(f"bitcoin:{inv['address']}?amount={amount}" if inv["method"] == "bitcoin"
                            else f"monero:{inv['address']}?tx_amount={amount}"))
            out["qr"] = qr_data_uri(out["uri"], inv["method"])
        return out

    def get(self, user_id: str, iid: str, refresh: bool = True) -> dict:
        rows = self._row("WHERE id=? AND user_id=?", (iid, user_id))
        if not rows:
            raise HTTPException(404, {"code": "invoice_not_found"})
        if refresh:
            try:
                self.check(rows[0])
            except Exception:  # noqa: BLE001  (provedor fora do ar: mostra o último estado)
                pass
            rows = self._row("WHERE id=?", (iid,))
        return self.view(rows[0])

    def list(self, user_id: str) -> list[dict]:
        return [self.view(r) for r in self._row("WHERE user_id=? ORDER BY created DESC LIMIT 50", (user_id,))]

    def check(self, inv: dict) -> None:
        """Confere o provedor e credita a diferença. Idempotente (trava + créditos já dados ficam gravados)."""
        with self.lock:
            inv = self._row("WHERE id=?", (inv["id"],))[0]
            now, c = time.time(), self.config()
            if inv["method"] == "card":
                if inv["status"] == "paid" or not c.get("stripe_secret"):
                    return
                cents = self.stripe.paid_cents(c["stripe_secret"], inv["external_id"])
                if cents > 0:
                    micro = cents * MICRO // 100
                    self.store.q("UPDATE invoices SET status='paid', received=?, credited_micro=?, first_seen=?, "
                                 "checked=? WHERE id=?", (cents, micro, now, now, inv["id"]))
                    self.credit_user(inv["user_id"], micro, f"cartão {inv['id']}")
                    self._apply_bonus(inv["id"])
                elif now > inv["expires"]:
                    self.store.q("UPDATE invoices SET status='expired', checked=? WHERE id=?", (now, inv["id"]))
                return
            if inv["mode"] == "manual":  # o operador confirma; aqui só vence
                if inv["status"] == "open" and now > inv["expires"]:
                    self.store.q("UPDATE invoices SET status='expired', checked=? WHERE id=?", (now, inv["id"]))
                return
            if inv["method"] == "bitcoin" and inv["mode"] == "static":
                taken = {r[0] for r in self.store.q("SELECT txid FROM invoices WHERE txid IS NOT NULL AND id<>?",
                                                    (inv["id"],))}
                conf, pend, txid = self.chain.find_exact(inv["address"], inv["expected"], inv["created"],
                                                         int(c.get("btc_confirmations", 1)), taken)
                if txid and txid != inv["txid"]:
                    self.store.q("UPDATE invoices SET txid=? WHERE id=?", (txid, inv["id"]))
                if not txid and inv["txid"]:  # já casado antes: mantém o que foi creditado
                    conf, pend = inv["received"], 0
            elif inv["method"] == "bitcoin":
                conf, pend = self.chain.received(inv["address"], int(c.get("btc_confirmations", 1)))
            else:
                conf, pend = self.wallet.received(inv["addr_index"], int(c.get("xmr_confirmations", 10)))
            first_seen = inv["first_seen"] or (now if conf + pend > 0 else None)
            delta = conf - inv["credited_units"]
            credited_micro, status = inv["credited_micro"], inv["status"]
            full = conf >= inv["expected"] * 0.99
            if delta > 0 and (full or now > inv["expires"]):
                if first_seen and first_seen <= inv["expires"]:
                    rate = inv["usd"] * MICRO / inv["expected"]  # cotação travada
                else:
                    rate = self.prices.usd(inv["method"]) * MICRO / SCALE[inv["method"]]
                micro = int(delta * rate)
                credited_micro += micro
                self.store.q("UPDATE invoices SET credited_units=? WHERE id=?", (conf, inv["id"]))
                self.credit_user(inv["user_id"], micro, f"{COIN[inv['method']]} {inv['id']}")
            if credited_micro > 0:
                status = "paid" if full else "partial"
            elif pend > 0 or conf > 0:
                status = "detected"
            elif now > inv["expires"]:
                status = "expired"
            self.store.q("UPDATE invoices SET status=?, received=?, pending=?, credited_micro=?, first_seen=?, "
                         "checked=? WHERE id=?", (status, conf, pend, credited_micro, first_seen, now, inv["id"]))
            if status == "paid":
                self._apply_bonus(inv["id"])

    def manual_credit(self, iid: str, usd: float | None) -> dict:
        with self.lock:
            rows = self._row("WHERE id=?", (iid,))
            if not rows:
                raise HTTPException(404, {"code": "invoice_not_found"})
            inv = rows[0]
            if inv["status"] == "paid":
                raise HTTPException(409, {"code": "already_decided"})
            micro = int(round((usd if usd is not None else inv["usd"]) * MICRO))
            self.store.q("UPDATE invoices SET status='paid', received=expected, credited_units=expected, "
                         "credited_micro=credited_micro+?, checked=? WHERE id=?", (micro, time.time(), iid))
            self.credit_user(inv["user_id"], micro, f"{COIN.get(inv['method'], inv['method'])} {iid} (operador)")
            self._apply_bonus(iid)
        return self.view(self._row("WHERE id=?", (iid,))[0])

    def watch_list(self) -> list[dict]:
        since = time.time() - WATCH_HOURS * 3600
        return self._row("WHERE created > ? AND COALESCE(mode,'auto') <> 'manual' "
                         "AND NOT (method='card' AND status IN ('paid','expired'))", (since,))

    def poll_once(self) -> None:
        for inv in self.watch_list():
            try:
                self.check(inv)
            except Exception:  # noqa: BLE001
                continue

    def start_poller(self, every: float = 60) -> None:
        def loop():
            while True:
                time.sleep(every)
                self.poll_once()
        threading.Thread(target=loop, daemon=True, name="pagamentos").start()


def mount(app: FastAPI, *, store, require_admin, current_user, csrf, credit_user, data_dir: Path, env) -> Payments:
    pay = Payments(store, credit_user, data_dir)
    app.state.payments = pay
    if env.get("ABLIT_PAY_POLL", "1") != "0":
        pay.start_poller()
    adm = [Depends(require_admin)]

    @app.get("/public/payments")
    def public_payments():
        return {"methods": pay.enabled(), "min_usd": 5, "max_usd": 10_000, "quote_minutes": QUOTE_MIN}

    @app.get("/public/plans")
    def public_plans():
        return {"plans": plan_catalog()}

    @app.post("/account/invoices", dependencies=[Depends(csrf)], status_code=201)
    def create_invoice(body: InvoiceIn, request: Request, user: dict = Depends(current_user)):
        return pay.create(user["id"], body, str(request.base_url))

    @app.get("/account/invoices")
    def list_invoices(user: dict = Depends(current_user)):
        return pay.list(user["id"])

    @app.get("/account/invoices/{iid}")
    def get_invoice(iid: str, user: dict = Depends(current_user)):
        return pay.get(user["id"], iid)

    @app.post("/payments/stripe/webhook")
    async def stripe_webhook(request: Request):
        secret = pay.config().get("stripe_webhook_secret")
        if not secret:
            raise HTTPException(404, {"code": "webhook_disabled"})
        try:
            event = Stripe.verify(await request.body(), request.headers.get("stripe-signature", ""), secret)
        except ValueError as e:
            raise HTTPException(400, {"code": "bad_signature", "message": str(e)}) from None
        if event.get("type") in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
            obj = event.get("data", {}).get("object", {})
            iid = (obj.get("metadata") or {}).get("invoice") or obj.get("client_reference_id")
            rows = pay._row("WHERE id=? AND method='card'", (iid,)) if iid else []
            if rows:
                pay.check(rows[0])
        return {"received": True}

    @app.get("/admin/payments", dependencies=adm)
    def admin_payments():
        return pay.public_config()

    @app.post("/admin/payments", dependencies=adm)
    def admin_set_payments(body: PayConfigIn):
        pay.set_config(body)
        return pay.public_config()

    @app.post("/admin/invoices/{iid}/credit", dependencies=adm)
    def admin_credit_invoice(iid: str, body: ManualCreditIn | None = None):
        return pay.manual_credit(iid, body.usd if body else None)

    @app.get("/admin/invoices", dependencies=adm)
    def admin_invoices():
        rows = pay._row("ORDER BY created DESC LIMIT 200", ())
        return [{**pay.view(r), "user_id": r["user_id"]} for r in rows]

    return pay
