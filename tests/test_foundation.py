from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from binary_ai_os import catalog
from binary_ai_os.artifacts import ArtifactStore
from binary_ai_os.crypto import KeyRing, Signer, canonical_json, sha256_bytes
from binary_ai_os.forja import LocalForjaStub
from binary_ai_os.registry import Blueprint, Registry, license_problems
from binary_ai_os.store import Store

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------- crypto
def test_canonical_json_is_deterministic():
    assert canonical_json({"b": 1, "a": "ç"}) == canonical_json({"a": "ç", "b": 1}) == '{"a":"ç","b":1}'.encode()


def test_signer_persist_and_verify(tmp_path):
    s1 = Signer.load_or_create("agent:x", tmp_path)
    s2 = Signer.load_or_create("agent:x", tmp_path)
    assert s1.public_key_b64 == s2.public_key_b64
    assert (tmp_path / "agent_x.ed25519").stat().st_mode & 0o777 == 0o600
    kr = KeyRing()
    kr.trust_signer(s1)
    sig = s2.sign(b"payload")
    assert kr.verify("agent:x", b"payload", sig)
    assert not kr.verify("agent:x", b"other", sig)
    assert not kr.verify("agent:x", b"payload", "lixo!!")
    assert not kr.verify("desconhecido", b"payload", sig)


# ---------------------------------------------------------------- artifacts
def test_artifact_store_roundtrip_and_tamper(tmp_path):
    st = ArtifactStore(tmp_path)
    a = st.put(b"hello", name="h.txt", kind="spec")
    assert a.sha256 == sha256_bytes(b"hello") and st.get(a.sha256) == b"hello"
    assert st.put(b"hello", name="again", kind="spec").sha256 == a.sha256  # dedupe
    assert st.verify(a)
    (tmp_path / a.sha256[:2] / a.sha256).write_bytes(b"HELLO")
    assert not st.verify(a)
    assert not st.verify(a.model_copy(update={"sha256": "0" * 64}))


# -------------------------------------------------------------------- audit
def test_audit_chain_detects_tampering():
    s = Store(":memory:")
    for i in range(5):
        s.audit("ana", "acao", "pl_1", {"i": i})
    s.audit("bia", "outra", "pl_2")
    assert s.verify_audit_chain() == (True, None)
    assert len(s.audit_entries("pl_1")) == 5
    s._db.execute("UPDATE audit SET payload = ? WHERE seq = 3", (json.dumps({"i": 99}),))
    assert s.verify_audit_chain() == (False, 3)


def test_audit_chain_detects_deletion():
    s = Store(":memory:")
    for i in range(4):
        s.audit("ana", "acao", "t", {"i": i})
    s._db.execute("DELETE FROM audit WHERE seq = 2")
    assert s.verify_audit_chain() == (False, 3)


def test_store_documents():
    s = Store(":memory:")
    assert s.get_pipeline("x") is None and s.get_approval("x") is None
    s.put_approval("a1", "p1", {"id": "a1"})
    s.put_approval("a2", "p2", {"id": "a2"})
    assert len(s.list_approvals()) == 2 and len(s.list_approvals("p1")) == 1
    s.close()


# ----------------------------------------------------------------- registry
def test_repo_registry_is_valid():
    r = Registry(ROOT / "roles", ROOT / "blueprints")
    assert r.problems == []
    assert set(r.roles) == {"polimata", "ml_engineer", "data_scientist", "llm_engineer", "data_engineer",
                            "mlops", "product_designer", "qa_safety"}
    assert len(r.blueprints) == 12
    assert "Skills" in r.skills(ROOT / "roles", "qa_safety")
    labels = {b.label for b in r.blueprints.values()}
    assert {"Vídeo com avatar", "Gateway de LLMs", "LLM local", "Contabilidade autônoma"} <= labels


def _bp(**comp) -> Blueprint:
    base = {"id": "c", "name": "C", "url": "https://x", "code_license": "MIT"}
    base.update(comp)
    return Blueprint(id="b", label="B", icon="x", description="d", modalities=["texto"], hardware="cpu",
                     phase=1, specialist="s", components=[base])


@pytest.mark.parametrize("comp, fragment", [
    ({"id": "wav2lip"}, "bloqueado"),
    ({"code_license": "CC-BY-NC-4.0"}, "não permitida"),
    ({"weights_license": "CC-BY-NC-4.0"}, "pesos"),
    ({"code_license": "AGPL-3.0"}, "isolated_service"),
    ({"verification": "talvez"}, "verification inválido"),
    ({"verification": "verified"}, "verified_ref"),
])
def test_license_gate_blocks(comp, fragment):
    assert any(fragment in p for p in license_problems(_bp(**comp)))


def test_license_gate_allows_isolated_agpl_and_verified():
    assert license_problems(_bp(code_license="AGPL-3.0", isolated_service=True)) == []
    assert license_problems(_bp(verification="verified", verified_ref="v1.2.3")) == []


def test_invalid_hardware():
    with pytest.raises(ValueError):
        Blueprint(id="b", label="B", icon="x", description="d", modalities=[], hardware="tpu",
                  phase=1, specialist="s", components=[])


def test_role_policy_web_reader_cannot_write(tmp_path):
    roles = tmp_path / "roles" / "spy"
    roles.mkdir(parents=True)
    (roles / "role.yaml").write_text(yaml.safe_dump({
        "id": "spy", "label": "Spy", "mission": "m", "responsibilities": [], "tools": ["web_fetch", "write"],
        "budget": {"tokens": 1, "gpu_hours": 0, "wall_clock_s": 1, "usd": 0}, "eval_suite": "e",
        "reads_untrusted_web": True,
    }))
    (tmp_path / "bps").mkdir()
    r = Registry(tmp_path / "roles", tmp_path / "bps")
    assert any("não pode ter ferramentas de escrita" in p for p in r.problems)
    assert any("skills ausente" in p for p in r.problems)


# ---------------------------------------------------------- catalog / forja
def test_catalog_matches_design():
    m = catalog.meta()
    assert m["name"] == "Binary AI OS" and m["badge"] == "MULTIMODAL"
    assert [s["label"] for s in m["pipeline_steps"]] == ["Ideia", "App base", "Montagem", "Provas", "No ar"]
    assert [l["label"] for l in m["engine"]["layers"]] == ["Dados + Ensinar", "Provas + Segurança", "Teste + Produção"]
    assert catalog.app_rank("avatar_video") == 0 and catalog.app_rank("x") == 12
    assert catalog.step_for_stage("APPROVAL") == 4 and catalog.step_for_stage("KILLED") is None


def test_forja_stub_is_explicit():
    f = LocalForjaStub()
    job = f.submit_recipe({"stage": "sft"})
    assert job.status == "stub" and "nada foi treinado" in job.message
    assert f.job(job.id) is job
    assert f.transcribe(b"x", "audio/wav") is None
    assert f.engine_status()["connected"] is False
