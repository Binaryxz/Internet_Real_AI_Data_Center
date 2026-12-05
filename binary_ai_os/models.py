"""Catálogo de modelos, política de uso e spec de inferência no Flux.

Todos os provedores (Bedrock, roteador do Hugging Face, Ollama) falam Chat
Completions no formato da OpenAI. Um modelo é: endpoint + nome do modelo.
Além do catálogo, qualquer modelo pode ser referenciado na hora:

  ollama:<tag>              ex.: ollama:llama3.2:3b
  hf:<repo>[:<quant>]       GGUF do Hugging Face servido pelo Ollama (hf.co/...)
  hf-router:<repo>          Hugging Face Inference Providers (pago, por token)

Referências dinâmicas entram como `unverified`, sem revisão fixada.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

# Limites de um componente no Flux (do schema de registro de apps, versão 8).
FLUX_MAX_RAM_MB = 59000
FLUX_MAX_CPU = 15
FLUX_MAX_HDD_GB = 820
OLLAMA_IMAGE = "ollama/ollama:0.40.21"  # tag estável mais recente em 2026-12-05 no Docker Hub

ALLOWED_MODEL_LICENSES = {"apache-2.0", "mit", "bsd-3-clause", "llama3.1", "llama3.2", "llama3.3", "gemma"}
ABLITERATED_RE = re.compile(r"abliterat|obliterat|uncensored|heretic", re.I)
# Papel que julga segurança não pode usar modelo sem recusas.
NO_ABLITERATED_ROLES = {"qa_safety"}

_ENV_RE = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


def expand(value: str, env: Mapping[str, str]) -> str:
    return _ENV_RE.sub(lambda m: env.get(m.group(1)) or (m.group(2) or ""), value)


class Endpoint(BaseModel):
    id: str = ""
    label: str
    base_url: str
    key_env: str | None = None
    key_required: bool = True
    enabled_env: str | None = Field(default=None, description="só fica ativo se esta variável existir")
    billing: str  # paid | self_hosted
    where: str  # api | self_hosted
    kind: str = "openai"  # openai (Chat Completions) | k3c (binário kimi-k3-in-c)

    def configured(self, env: Mapping[str, str]) -> bool:
        if self.enabled_env and not env.get(self.enabled_env):
            return False
        return not (self.key_required and not (self.key_env and env.get(self.key_env)))

    def url(self, env: Mapping[str, str]) -> str:
        return expand(self.base_url, env).rstrip("/")

    def key(self, env: Mapping[str, str]) -> str | None:
        return env.get(self.key_env) if self.key_env else None


class ModelSpec(BaseModel):
    id: str
    label: str
    endpoint: str
    model: str
    vendor: str = ""
    hf_repo: str | None = None
    hf_revision: str | None = None
    base_model: str | None = None
    params: str | None = None
    weights_gb: float | None = None
    disk_gb: float | None = None
    min_ram_gb: float | None = None
    license: str = "unknown"
    abliterated: bool = False
    strengths: list[str] = Field(default_factory=list)
    notes: str = ""
    verification: str = "unverified"
    dynamic: bool = False

    def flux_fit(self) -> bool | None:
        """Cabe num componente do Flux? None = modelo usado via API, a pergunta não se aplica."""
        if self.disk_gb is not None and self.disk_gb > FLUX_MAX_HDD_GB:
            return False
        if self.endpoint == "ollama" and self.weights_gb is not None:
            # Ollama carrega os pesos na RAM: pesos + 20% + 2 GB de folga
            return self.weights_gb * 1.2 + 2 <= FLUX_MAX_RAM_MB / 1000
        if self.min_ram_gb is not None and self.disk_gb is not None:
            return self.min_ram_gb <= FLUX_MAX_RAM_MB / 1000
        return None


class ModelCatalog:
    def __init__(self, path: Path, env: Mapping[str, str] | None = None):
        self.path = path
        self.env = env if env is not None else os.environ
        raw = yaml.safe_load(path.read_text()) if path.exists() else {}
        raw = raw or {}
        self.endpoints = {k: Endpoint(id=k, **v) for k, v in (raw.get("endpoints") or {}).items()}
        self.models = {m["id"]: ModelSpec(**m) for m in raw.get("models") or []}
        self.routing: dict[str, list[str]] = raw.get("routing") or {}
        self.problems = self._check()

    # ------------------------------------------------------------- política
    def model_problems(self, m: ModelSpec) -> list[str]:
        out = []
        if m.endpoint not in self.endpoints:
            out.append(f"{m.id}: endpoint desconhecido {m.endpoint}")
        if m.abliterated and not m.dynamic:
            if not m.hf_revision:
                out.append(f"{m.id}: modelo obliterado precisa de revisão fixada (hf_revision)")
            if not m.base_model:
                out.append(f"{m.id}: modelo obliterado precisa declarar base_model (a licença vem dele)")
        if ABLITERATED_RE.search(f"{m.id} {m.model} {m.hf_repo or ''}") and not m.abliterated:
            out.append(f"{m.id}: nome indica modelo obliterado, mas abliterated=false")
        return out

    def _check(self) -> list[str]:
        out = [p for m in self.models.values() for p in self.model_problems(m)]
        for role, chain in self.routing.items():
            for mid in chain:
                m = self.models.get(mid)
                if m is None:
                    out.append(f"routing.{role}: modelo inexistente {mid}")
                elif m.abliterated and role in NO_ABLITERATED_ROLES:
                    out.append(f"routing.{role}: {mid} é obliterado; o papel de segurança não pode usá-lo")
        return out

    def license_status(self, m: ModelSpec) -> str:
        lic = m.license.split()[0].lower()
        return "permitida" if lic in ALLOWED_MODEL_LICENSES else "revisar"

    # ------------------------------------------------------------- consulta
    def resolve(self, ref: str) -> ModelSpec:
        if ref in self.models:
            return self.models[ref]
        kind, _, rest = ref.partition(":")
        if not rest or not re.fullmatch(r"[\w./:@-]+", rest):
            raise KeyError(f"referência de modelo inválida: {ref!r}")
        if kind == "ollama":
            ep, model, repo = "ollama", rest, None
        elif kind == "hf":
            repo = rest.split(":", 1)[0]
            ep, model = "ollama", f"hf.co/{rest}"
        elif kind == "hf-router":
            ep, model, repo = "hf_router", rest, rest.split(":", 1)[0]
        else:
            raise KeyError(f"referência de modelo inválida: {ref!r}")
        return ModelSpec(id=ref, label=rest, endpoint=ep, model=model, hf_repo=repo, dynamic=True,
                         abliterated=bool(ABLITERATED_RE.search(rest)),
                         notes="referência dinâmica: revisão não fixada, licença não conferida")

    def configured(self, m: ModelSpec) -> bool:
        ep = self.endpoints.get(m.endpoint)
        return bool(ep and ep.configured(self.env))

    def chain(self, role: str) -> list[ModelSpec]:
        return [self.models[i] for i in self.routing.get(role, []) if i in self.models]

    def describe(self) -> dict:
        return {
            "endpoints": [{"id": e.id, "label": e.label, "billing": e.billing, "where": e.where,
                           "key_env": e.key_env, "enabled_env": e.enabled_env,
                           "configured": e.configured(self.env)} for e in self.endpoints.values()],
            "models": [{**m.model_dump(), "flux_fit": m.flux_fit(), "configured": self.configured(m),
                        "license_status": self.license_status(m),
                        "roles": sorted(r for r, c in self.routing.items() if m.id in c)}
                       for m in self.models.values()],
            "routing": self.routing,
            "problems": self.problems,
            "flux_limits": {"ram_mb": FLUX_MAX_RAM_MB, "cpu": FLUX_MAX_CPU, "hdd_gb": FLUX_MAX_HDD_GB},
        }


def flux_inference_spec(models: list[ModelSpec], name: str = "baiosinference", cpu: float = 8.0,
                        instances: int = 1) -> dict:
    """Spec Flux (versão 8) de um servidor Ollama só de CPU para os modelos dados.

    Sem porta pública: o Ollama não tem autenticação, e variáveis de ambiente de
    uma spec Flux são públicas. Quem consome precisa estar no mesmo app (outro
    componente) ou atrás de um proxy com spec criptografada (enterprise).
    Os pesos são baixados depois, pela API do Ollama (/api/pull), não na imagem.
    """
    if not models:
        raise ValueError("nenhum modelo")
    bad = [m.id for m in models if m.flux_fit() is not True]
    if bad:
        raise ValueError(f"não cabem num componente do Flux: {', '.join(bad)}")
    biggest = max(m.weights_gb or 0 for m in models)
    ram = min(FLUX_MAX_RAM_MB, int(math.ceil((biggest * 1.2 + 2) * 10)) * 100)
    hdd = min(FLUX_MAX_HDD_GB, int(math.ceil(sum(m.weights_gb or 0 for m in models) + 10)))
    return {
        "version": 8,
        "name": name,
        "description": "Binary AI OS · inferência CPU (Ollama): " + ", ".join(m.id for m in models),
        "instances": instances,
        "compose": [{
            "name": "ollama",
            "description": "servidor Ollama (CPU)",
            "repotag": OLLAMA_IMAGE,
            "ports": [],
            "containerPorts": [],
            "domains": [],
            "environmentParameters": ["OLLAMA_HOST=0.0.0.0:11434", "OLLAMA_MAX_LOADED_MODELS=1",
                                      "OLLAMA_KEEP_ALIVE=30m", "OLLAMA_NUM_PARALLEL=2"],
            "commands": [],
            "containerData": "/root/.ollama",
            "cpu": min(cpu, FLUX_MAX_CPU),
            "ram": ram,
            "hdd": hdd,
        }],
        "x_baios": {"pull": [m.model for m in models], "public_port": False},
    }


def ollama_pull(base_url: str, model: str, post=None, timeout: float = 3600.0) -> dict:
    """Baixa um modelo no servidor Ollama (`base_url` sem /v1). Bloqueia até terminar."""
    import httpx

    r = (post or httpx.post)(f"{base_url.rstrip('/')}/api/pull", json={"model": model, "stream": False},
                             timeout=timeout)
    r.raise_for_status()
    return r.json()


# Tabela do Flux Cloud (flux_get_pricing, 2026-12-05). Só estimativa: a cotação oficial exige Flux ID.
FLUX_RATES = {"per01Cpu": 0.15, "per100MbRam": 0.05, "perGbSsd": 0.02, "minimumPerApp": 0.99}


def flux_estimate_usd(spec: dict, rates: dict = FLUX_RATES) -> dict:
    """Estimativa mensal em USD pela fórmula pública do Flux, com descontos de app pequeno/médio."""
    cpu = sum(c["cpu"] for c in spec["compose"])
    ram = sum(c["ram"] for c in spec["compose"])
    hdd = sum(c["hdd"] for c in spec["compose"])
    inst = spec.get("instances", 3)
    raw = cpu * rates["per01Cpu"] * 10 + ram * rates["per100MbRam"] / 100 + hdd * rates["perGbSsd"]
    per = math.ceil(round(raw / 3 * 100, 6)) / 100 * inst
    discount = 0.0
    if inst < 4 and cpu < 3 and ram < 6000 and hdd < 150:
        discount = 0.20
    elif inst < 4 and cpu < 7 and ram < 29000 and hdd < 370:
        discount = 0.10
    usd = max(rates["minimumPerApp"], round(per * (1 - discount), 2))
    return {"usd_per_month": usd, "discount": discount, "instances": inst,
            "source": "estimativa local pela fórmula pública do Flux; cotação oficial exige Flux ID"}
