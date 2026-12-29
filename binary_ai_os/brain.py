"""Modelo-cérebro dos agentes.

Todo provedor (Bedrock, Hugging Face, Ollama, gateway próprio) é chamado no
formato Chat Completions da OpenAI. Cada papel tem uma cadeia de modelos no
catálogo (`models/catalog.yaml`); o primeiro configurado e no ar responde.

Sem nada configurado, os agentes trabalham só com passos determinísticos
(templates) e dizem isso nos artefatos. Saídas do cérebro levam a flag de
proveniência `brain_output` e o modelo que respondeu; não entram em treino.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import httpx

from .models import ModelCatalog, ModelSpec


class BrainUnavailable(RuntimeError):
    pass


class Brain(Protocol):
    name: str

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> tuple[str, int]: ...


Post = Callable[..., httpx.Response]


def chat(base_url: str, model: str, system: str, prompt: str, max_tokens: int, api_key: str | None,
         timeout: float, post: Post | None = None, no_think: bool = False) -> tuple[str, int]:
    headers = {"authorization": f"Bearer {api_key}"} if api_key else {}
    body = {"model": model, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if no_think:  # modelos próprios em CPU: sem raciocínio, a resposta vem direto (colibri e Ollama/vLLM)
        body.update(enable_thinking=False, chat_template_kwargs={"enable_thinking": False})
    r = (post or httpx.post)(f"{base_url.rstrip('/')}/chat/completions", headers=headers, json=body, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    usage = data.get("usage") or {}
    return data["choices"][0]["message"]["content"], int(usage.get("total_tokens", 0))


def stream_chat(base_url: str, model: str, system: str, prompt: str, max_tokens: int, api_key: str | None,
                timeout: float, no_think: bool = False) -> Iterator[str]:
    """Igual a chat(), mas com stream=true: gera os deltas de texto conforme chegam do provedor."""
    headers = {"authorization": f"Bearer {api_key}"} if api_key else {}
    body = {"model": model, "max_tokens": max_tokens, "stream": True,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    if no_think:
        body.update(enable_thinking=False, chat_template_kwargs={"enable_thinking": False})
    with httpx.stream("POST", f"{base_url.rstrip('/')}/chat/completions", headers=headers, json=body,
                      timeout=timeout) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                data = json.loads(payload)
            except ValueError:
                continue
            delta = ((data.get("choices") or [{}])[0].get("delta") or {}).get("content")
            if delta:
                yield delta


@dataclass
class GatewayBrain:
    """Um gateway OpenAI-compatível fixo (BAIOS_BRAIN_URL). `base_url` sem o /v1."""

    base_url: str
    model: str
    api_key: str = "baios-gateway"  # o gateway/proxy injeta a credencial real
    timeout: float = 120.0
    last_model: str | None = None

    @property
    def name(self) -> str:
        return f"gateway:{self.model}"

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> tuple[str, int]:
        out = chat(f"{self.base_url.rstrip('/')}/v1", self.model, system, prompt, max_tokens, self.api_key,
                   self.timeout, post=httpx.post)
        self.last_model = self.model
        return out

    def stream(self, system: str, prompt: str, max_tokens: int = 1024) -> Iterator[str]:
        self.last_model = self.model
        yield from stream_chat(f"{self.base_url.rstrip('/')}/v1", self.model, system, prompt, max_tokens,
                               self.api_key, self.timeout)


def k3c_complete(env: Mapping[str, str], system: str, prompt: str, max_tokens: int,
                 run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> tuple[str, int]:
    """Chama o binário do kimi-k3-in-c (sem servidor). Lento: segundos por token.

    O motor não tem modo servidor nem formato de saída documentado para máquinas;
    devolvemos o stdout inteiro. Não testado com os pesos reais (1,7 TB) aqui.
    """
    model_dir, trunk = env.get("BAIOS_K3C_MODEL"), env.get("BAIOS_K3C_TRUNK")
    if not model_dir or not trunk:
        raise ValueError("defina BAIOS_K3C_MODEL e BAIOS_K3C_TRUNK")
    gen = min(max_tokens, int(env.get("BAIOS_K3C_MAX_GEN", "512")))
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write(f"{system}\n\n{prompt}")
        prompt_file = f.name
    try:
        cmd = [env["BAIOS_K3C_BIN"], model_dir, "--trunk", trunk, "--tok", model_dir,
               "--preset", env.get("BAIOS_K3C_PRESET", "laptop"), "--prompt-file", prompt_file,
               "--gen", str(gen), "--incremental"]
        res = run(cmd, capture_output=True, text=True, timeout=float(env.get("BAIOS_K3C_TIMEOUT", "14400")))
    finally:
        os.unlink(prompt_file)
    if res.returncode != 0:
        raise ValueError(f"k3 saiu com código {res.returncode}")
    return res.stdout, gen


@dataclass
class RouterBrain:
    """Tenta a cadeia do papel em ordem; pula o que não tem credencial; cai para o próximo em erro."""

    catalog: ModelCatalog
    role: str
    timeout: float = 180.0
    post: Post | None = None
    last_model: str | None = None
    attempts: list[dict] = field(default_factory=list)

    @property
    def env(self) -> Mapping[str, str]:
        return self.catalog.env

    @property
    def chain(self) -> list[ModelSpec]:
        return [m for m in self.catalog.chain(self.role) if self.catalog.configured(m)]

    @property
    def name(self) -> str:
        return f"{self.role}: " + " → ".join(m.id for m in self.chain)

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> tuple[str, int]:
        self.attempts = []
        for m in self.chain:
            ep = self.catalog.endpoints[m.endpoint]
            try:
                if ep.kind == "k3c":
                    out = k3c_complete(self.env, system, prompt, max_tokens)
                else:
                    local = m.endpoint == "ollama"
                    out = chat(ep.url(self.env), m.model, system, prompt, max_tokens, ep.key(self.env),
                               float(self.env.get("BAIOS_LOCAL_TIMEOUT", "3600")) if local else self.timeout,
                               post=self.post, no_think=local)
            except (httpx.HTTPError, KeyError, IndexError, ValueError, subprocess.SubprocessError, OSError) as e:
                self.attempts.append({"model": m.id, "ok": False, "error": type(e).__name__})
                continue
            self.attempts.append({"model": m.id, "ok": True})
            self.last_model = m.id
            return out
        raise BrainUnavailable(f"nenhum modelo respondeu para {self.role}: {self.attempts or 'nada configurado'}")

    def stream(self, system: str, prompt: str, max_tokens: int = 1024) -> Iterator[str]:
        """Transmite o primeiro modelo da cadeia que conectar. k3c não transmite: entrega o texto inteiro.

        Só cai para o próximo modelo enquanto nada foi emitido; uma queda no meio do fluxo encerra.
        """
        self.attempts = []
        for m in self.chain:
            ep = self.catalog.endpoints[m.endpoint]
            if ep.kind == "k3c":
                try:
                    text, _ = k3c_complete(self.env, system, prompt, max_tokens)
                except (ValueError, OSError, subprocess.SubprocessError) as e:
                    self.attempts.append({"model": m.id, "ok": False, "error": type(e).__name__})
                    continue
                self.attempts.append({"model": m.id, "ok": True})
                self.last_model = m.id
                if text:
                    yield text
                return
            local = m.endpoint == "ollama"
            timeout = float(self.env.get("BAIOS_LOCAL_TIMEOUT", "3600")) if local else self.timeout
            gen = stream_chat(ep.url(self.env), m.model, system, prompt, max_tokens, ep.key(self.env),
                              timeout, no_think=local)
            try:
                first = next(gen)
            except StopIteration:
                self.attempts.append({"model": m.id, "ok": True})
                self.last_model = m.id
                return
            except (httpx.HTTPError, KeyError, IndexError, ValueError, OSError) as e:
                self.attempts.append({"model": m.id, "ok": False, "error": type(e).__name__})
                continue
            self.attempts.append({"model": m.id, "ok": True})
            self.last_model = m.id
            yield first
            yield from gen
            return
        raise BrainUnavailable(f"nenhum modelo respondeu para {self.role}: {self.attempts or 'nada configurado'}")


def catalog_path() -> Path:
    return Path(os.environ.get("BAIOS_MODELS", Path(__file__).resolve().parent.parent / "models" / "catalog.yaml"))


def brain_from_env(role: str = "llm_engineer", env: Mapping[str, str] | None = None) -> Brain | None:
    env = env if env is not None else os.environ
    url, model = env.get("BAIOS_BRAIN_URL"), env.get("BAIOS_BRAIN_MODEL")
    if url and model:
        return GatewayBrain(base_url=url, model=model, api_key=env.get("BAIOS_BRAIN_KEY", "baios-gateway"))
    path = Path(env.get("BAIOS_MODELS") or catalog_path())
    if not path.exists():
        return None
    router = RouterBrain(ModelCatalog(path, env), role)
    return router if router.chain else None
