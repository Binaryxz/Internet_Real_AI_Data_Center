"""Artifact store endereçado por conteúdo (sha256)."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from .crypto import sha256_bytes


class Artifact(BaseModel):
    name: str
    kind: str = Field(description="Tipo semântico, ex.: spec, plan, tasks, test_report, deploy")
    sha256: str
    size: int
    media_type: str = "application/octet-stream"


class ArtifactStore:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, digest: str) -> Path:
        return self.root / digest[:2] / digest

    def put(self, data: bytes, *, name: str, kind: str, media_type: str = "application/octet-stream") -> Artifact:
        digest = sha256_bytes(data)
        path = self._path(digest)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        return Artifact(name=name, kind=kind, sha256=digest, size=len(data), media_type=media_type)

    def get(self, digest: str) -> bytes:
        return self._path(digest).read_bytes()

    def verify(self, artifact: Artifact) -> bool:
        """True se o blob existe e o hash recalculado bate com o declarado."""
        path = self._path(artifact.sha256)
        if not path.exists():
            return False
        data = path.read_bytes()
        return len(data) == artifact.size and sha256_bytes(data) == artifact.sha256
