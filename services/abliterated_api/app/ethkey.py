"""Geração de carteira Ethereum em Python puro, sem dependências.

Por quê em Python puro: o ambiente não tem eth-account/ecdsa/coincurve e o keccak-256 original não vem
no hashlib (lá só tem SHA3, que usa padding diferente). Então implementamos keccak-256 e a multiplicação
de ponto na curva secp256k1 aqui, pequeno e auditável (o repositório é público). Há um vetor de teste
conhecido em tests/ pra garantir que a derivação está correta.

IMPORTANTE (segurança): a plataforma NÃO guarda chave privada. `new_account()` devolve a chave uma vez,
pro dono anotar; só o endereço público é persistido. Isto casa com o pedido do dono ("gerar uma e ele
anota a chave privada") e com a regra de não custodiar nada.
"""
from __future__ import annotations

import secrets as _secrets

# ------------------------------------------------------------------ keccak-256 (Keccak original)
_RC = [
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
]
_ROT = [
    [0, 36, 3, 41, 18], [1, 44, 10, 45, 2], [62, 6, 43, 15, 61],
    [28, 55, 25, 21, 56], [27, 20, 39, 8, 14],
]
_MASK = (1 << 64) - 1


def _rotl(x: int, n: int) -> int:
    return ((x << n) | (x >> (64 - n))) & _MASK


def _keccak_f(a: list[list[int]]) -> None:
    for rnd in range(24):
        # θ
        c = [a[x][0] ^ a[x][1] ^ a[x][2] ^ a[x][3] ^ a[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rotl(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                a[x][y] ^= d[x]
        # ρ e π
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rotl(a[x][y], _ROT[x][y])
        # χ
        for x in range(5):
            for y in range(5):
                a[x][y] = b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y])
        # ι
        a[0][0] ^= _RC[rnd]


def keccak256(data: bytes) -> bytes:
    rate = 136  # 1088 bits
    # padding do Keccak original (não SHA3): 0x01 ... 0x80
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != 0:
        padded.append(0x00)
    padded[-1] ^= 0x80

    a = [[0] * 5 for _ in range(5)]
    for off in range(0, len(padded), rate):
        block = padded[off:off + rate]
        for i in range(rate // 8):
            lane = int.from_bytes(block[i * 8:i * 8 + 8], "little")
            a[i % 5][i // 5] ^= lane
        _keccak_f(a)

    out = bytearray()
    while len(out) < 32:
        for i in range(rate // 8):
            if len(out) >= 32:
                break
            out += a[i % 5][i // 5].to_bytes(8, "little")
    return bytes(out[:32])


# ------------------------------------------------------------------ secp256k1
_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8


def _inv(x: int, m: int) -> int:
    return pow(x, m - 2, m)


def _add(p, q):
    if p is None:
        return q
    if q is None:
        return p
    x1, y1 = p
    x2, y2 = q
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if x1 == x2 and y1 == y2:
        m = (3 * x1 * x1) * _inv(2 * y1, _P) % _P
    else:
        m = (y2 - y1) * _inv((x2 - x1) % _P, _P) % _P
    x3 = (m * m - x1 - x2) % _P
    y3 = (m * (x1 - x3) - y1) % _P
    return (x3, y3)


def _mul(k: int, point=None):
    point = point or (_GX, _GY)
    result = None
    addend = point
    while k:
        if k & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        k >>= 1
    return result


def privkey_to_address(priv: bytes) -> str:
    """Endereço Ethereum (com checksum EIP-55) a partir de uma chave privada de 32 bytes."""
    k = int.from_bytes(priv, "big")
    if not (1 <= k < _N):
        raise ValueError("chave privada fora do intervalo da curva")
    x, y = _mul(k)
    pub = x.to_bytes(32, "big") + y.to_bytes(32, "big")
    raw = keccak256(pub)[-20:]
    return to_checksum_address(raw)


def to_checksum_address(raw20: bytes) -> str:
    """EIP-55: maiúsculas/minúsculas pelo hash do endereço em minúsculas."""
    addr = raw20.hex()
    h = keccak256(addr.encode()).hex()
    out = "".join(c.upper() if c.isalpha() and int(h[i], 16) >= 8 else c for i, c in enumerate(addr))
    return "0x" + out


def new_account() -> dict:
    """Gera uma carteira nova. Devolve {private_key, address}. A chave privada só aparece aqui."""
    while True:
        priv = _secrets.token_bytes(32)
        k = int.from_bytes(priv, "big")
        if 1 <= k < _N:
            break
    return {"private_key": "0x" + priv.hex(), "address": privkey_to_address(priv)}
