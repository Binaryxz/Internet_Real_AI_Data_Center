"""Geração de carteira Ethereum em Python puro: vetores conhecidos de keccak-256 e endereço."""
from __future__ import annotations

from app import ethkey


def test_keccak256_known_vectors():
    assert ethkey.keccak256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    assert ethkey.keccak256(b"abc").hex() == "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"


def test_privkey_to_address_known_vectors():
    # priv=1 e priv=2 têm endereços conhecidos (com checksum EIP-55)
    assert ethkey.privkey_to_address((1).to_bytes(32, "big")) == "0x7E5F4552091A69125d5DfCb7b8C2659029395Bdf"
    assert ethkey.privkey_to_address((2).to_bytes(32, "big")) == "0x2B5AD5c4795c026514f8317c7a215E218DcCD6cF"


def test_new_account_shape_and_validity():
    a = ethkey.new_account()
    assert a["private_key"].startswith("0x") and len(a["private_key"]) == 66
    assert a["address"].startswith("0x") and len(a["address"]) == 42
    # a chave privada realmente deriva o endereço devolvido
    priv = bytes.fromhex(a["private_key"][2:])
    assert ethkey.privkey_to_address(priv) == a["address"]
    # duas gerações dão carteiras diferentes
    assert ethkey.new_account()["address"] != a["address"]
