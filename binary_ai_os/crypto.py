"""Hashes, serialização canônica e assinaturas Ed25519."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_json(obj: Any) -> bytes:
    """JSON determinístico: chaves ordenadas, sem espaços, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode()


class Signer:
    """Par de chaves Ed25519 com nome (ex.: 'os', 'agent:qa_safety')."""

    def __init__(self, name: str, private_key: Ed25519PrivateKey):
        self.name = name
        self._key = private_key

    @classmethod
    def generate(cls, name: str) -> "Signer":
        return cls(name, Ed25519PrivateKey.generate())

    @classmethod
    def load_or_create(cls, name: str, key_dir: Path) -> "Signer":
        key_dir.mkdir(parents=True, exist_ok=True)
        path = key_dir / f"{name.replace(':', '_')}.ed25519"
        if path.exists():
            key = serialization.load_pem_private_key(path.read_bytes(), password=None)
            assert isinstance(key, Ed25519PrivateKey)
            return cls(name, key)
        signer = cls.generate(name)
        path.write_bytes(
            signer._key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        path.chmod(0o600)
        return signer

    @property
    def public_key_b64(self) -> str:
        raw = self._key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        return base64.b64encode(raw).decode()

    def sign(self, payload: bytes) -> str:
        return base64.b64encode(self._key.sign(payload)).decode()


class KeyRing:
    """Chaves públicas confiáveis. Só bundles assinados por elas são aceitos."""

    def __init__(self) -> None:
        self._trusted: dict[str, Ed25519PublicKey] = {}

    def trust(self, name: str, public_key_b64: str) -> None:
        self._trusted[name] = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))

    def trust_signer(self, signer: Signer) -> None:
        self.trust(signer.name, signer.public_key_b64)

    def is_trusted(self, name: str) -> bool:
        return name in self._trusted

    def verify(self, name: str, payload: bytes, signature_b64: str) -> bool:
        key = self._trusted.get(name)
        if key is None:
            return False
        try:
            key.verify(base64.b64decode(signature_b64), payload)
            return True
        except (InvalidSignature, ValueError):
            return False
