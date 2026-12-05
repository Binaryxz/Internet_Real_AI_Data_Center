from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from binary_ai_os.artifacts import ArtifactStore  # noqa: E402
from binary_ai_os.polimata import Orchestrator  # noqa: E402
from binary_ai_os.crypto import KeyRing, Signer  # noqa: E402
from binary_ai_os.store import Store  # noqa: E402


class Env:
    def __init__(self, tmp: Path):
        self.store = Store(":memory:")
        self.artifacts = ArtifactStore(tmp / "artifacts")
        self.signer = Signer.generate("agent:test")
        self.keyring = KeyRing()
        self.keyring.trust_signer(self.signer)
        self.orch = Orchestrator(self.store, self.artifacts, self.keyring,
                                 blueprint_exists=lambda n: n in {"llm_gateway", "ai_observability"})


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)
