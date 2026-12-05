"""Registros de papéis (role.yaml) e blueprints (blueprint.yaml) + política de licenças."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field, field_validator

# Licenças permitidas em código/pesos de blueprints (uso comercial, sem copyleft de rede no núcleo).
ALLOWED_LICENSES = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "MPL-2.0", "PostgreSQL"}
# Permitidas só como serviço isolado (processo/container separado, sem link de código).
ISOLATED_ONLY = {"AGPL-3.0", "GPL-3.0", "LGPL-3.0"}
# Bloqueadas: não comerciais ou com restrição de receita/uso.
DENIED_COMPONENTS = {
    "wav2lip": "licença não comercial",
    "xtts-v2": "Coqui Public Model License (não comercial)",
    "fish-speech-weights": "pesos CC-BY-NC",
    "flux.2-dev": "FLUX [dev] não comercial",
    "flux.1-kontext-dev": "FLUX Kontext [dev] não comercial",
    "ltx-video": "gratuito só abaixo de US$10 mi de receita",
}
VERIFICATION_STATES = {"verified", "unverified"}


class Budget(BaseModel):
    tokens: int
    gpu_hours: float
    wall_clock_s: float
    usd: float


class Role(BaseModel):
    id: str
    label: str
    mission: str
    responsibilities: list[str]
    tools: list[str] = Field(description="Allowlist de ferramentas MCP")
    budget: Budget
    eval_suite: str
    skills_file: str = "skills.md"
    skills_version: str = "0.1.0"
    can_deploy: bool = False
    reads_untrusted_web: bool = False
    mcp: dict[str, list[str]] = Field(default_factory=dict, description="servidor MCP -> ferramentas permitidas")


class Component(BaseModel):
    id: str
    name: str
    url: str
    code_license: str
    weights_license: str | None = None
    isolated_service: bool = False
    verification: str = "unverified"
    verified_ref: str | None = Field(default=None, description="commit/versão verificados")
    notes: str = ""


class Blueprint(BaseModel):
    id: str
    label: str
    icon: str
    description: str
    modalities: list[str]
    hardware: str  # cpu | gpu | cpu+gpu
    phase: int
    specialist: str
    components: list[Component]
    risk_flags: list[str] = Field(default_factory=list)

    @field_validator("hardware")
    @classmethod
    def _hw(cls, v: str) -> str:
        if v not in {"cpu", "gpu", "cpu+gpu"}:
            raise ValueError(f"hardware inválido: {v}")
        return v


def license_problems(bp: Blueprint) -> list[str]:
    problems = []
    for c in bp.components:
        if c.id in DENIED_COMPONENTS:
            problems.append(f"{bp.id}/{c.id}: bloqueado ({DENIED_COMPONENTS[c.id]})")
        for kind, lic in (("código", c.code_license), ("pesos", c.weights_license)):
            if lic is None:
                continue
            if lic in ALLOWED_LICENSES:
                continue
            if lic in ISOLATED_ONLY and c.isolated_service:
                continue
            if lic in ISOLATED_ONLY:
                problems.append(f"{bp.id}/{c.id}: {kind} {lic} exige isolated_service: true")
            else:
                problems.append(f"{bp.id}/{c.id}: licença de {kind} não permitida: {lic}")
        if c.verification not in VERIFICATION_STATES:
            problems.append(f"{bp.id}/{c.id}: verification inválido: {c.verification}")
        if c.verification == "verified" and not c.verified_ref:
            problems.append(f"{bp.id}/{c.id}: 'verified' exige verified_ref")
    return problems


ROLE_POLICY_ERRORS = "papel que lê web não confiável não pode ter ferramentas de escrita/deploy"
WRITE_TOOLS = {"write", "edit", "bash", "deploy", "flux_deploy", "email_send"}


def role_problems(role: Role, role_dir: Path) -> list[str]:
    problems = []
    if role.reads_untrusted_web and (role.can_deploy or WRITE_TOOLS & set(role.tools)):
        problems.append(f"{role.id}: {ROLE_POLICY_ERRORS}")
    if not (role_dir / role.skills_file).is_file():
        problems.append(f"{role.id}: arquivo de skills ausente ({role.skills_file})")
    return problems


class Registry:
    def __init__(self, roles_dir: Path, blueprints_dir: Path):
        self.roles: dict[str, Role] = {}
        self.blueprints: dict[str, Blueprint] = {}
        self.problems: list[str] = []
        for f in sorted(roles_dir.glob("*/role.yaml")):
            role = Role.model_validate(yaml.safe_load(f.read_text()))
            self.problems += role_problems(role, f.parent)
            self.roles[role.id] = role
        for f in sorted(blueprints_dir.glob("*/blueprint.yaml")):
            bp = Blueprint.model_validate(yaml.safe_load(f.read_text()))
            self.problems += license_problems(bp)
            self.blueprints[bp.id] = bp

    def skills(self, roles_dir: Path, role_id: str) -> str:
        return (roles_dir / role_id / self.roles[role_id].skills_file).read_text()
