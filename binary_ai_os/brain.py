"""Modelo-cérebro dos agentes, sempre atrás de um gateway OpenAI-compatível.

Sem configuração, os agentes trabalham só com passos determinísticos
(templates) e dizem isso nos artefatos. Saídas do cérebro levam a flag de
proveniência `brain_output` e não podem entrar em datasets de treino.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

import httpx


class Brain(Protocol):
    name: str

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> tuple[str, int]: ...


@dataclass
class GatewayBrain:
    base_url: str
    model: str
    api_key: str = "baios-gateway"  # o gateway/proxy injeta a credencial real
    timeout: float = 120.0

    @property
    def name(self) -> str:
        return f"gateway:{self.model}"

    def complete(self, system: str, prompt: str, max_tokens: int = 1024) -> tuple[str, int]:
        r = httpx.post(
            f"{self.base_url.rstrip('/')}/v1/chat/completions",
            headers={"authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "max_tokens": max_tokens,
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]},
            timeout=self.timeout,
        )
        r.raise_for_status()
        data = r.json()
        usage = data.get("usage") or {}
        return data["choices"][0]["message"]["content"], int(usage.get("total_tokens", 0))


def brain_from_env() -> Brain | None:
    url, model = os.environ.get("BAIOS_BRAIN_URL"), os.environ.get("BAIOS_BRAIN_MODEL")
    if not url or not model:
        return None
    return GatewayBrain(base_url=url, model=model, api_key=os.environ.get("BAIOS_BRAIN_KEY", "baios-gateway"))
