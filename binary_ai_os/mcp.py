"""Ecossistema MCP por agente: registro de servidores, política por papel, portão e config.

Regras (checadas no carregamento e de novo a cada chamada pelo portão):
1. Papel só usa servidor/ferramenta declarados no próprio role.yaml (`mcp:`).
2. Ferramenta `untrusted_input` (web, páginas) exige `reads_untrusted_web: true` e é
   incompatível com `write` e `deploy` no mesmo papel: texto de fora não pode virar ação.
3. `deploy` só para papel com `can_deploy`, e cada chamada exige aprovação humana registrada.
4. `spend` só para papel com orçamento em USD > 0.
5. `admin` nunca vai para agente.
6. Servidor de modelo obliterado nunca vai para o papel de segurança (`qa_safety`).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from .models import NO_ABLITERATED_ROLES, expand
from .registry import Role

ACCESS = {"read", "write", "untrusted_input", "spend", "deploy", "admin"}


class McpServer(BaseModel):
    id: str = ""
    label: str
    source: str  # first_party | npm | pypi | hosted
    transport: str  # stdio | http
    command: list[str] = Field(default_factory=list)
    url: str | None = None
    url_env: str | None = None
    auth_env: str | None = None
    env: list[str] = Field(default_factory=list)
    package: str | None = None
    license: str | None = None
    verification: str = "unverified"
    abliterated: bool = False
    tools: dict[str, str]


def load_servers(path: Path) -> dict[str, McpServer]:
    raw = yaml.safe_load(path.read_text()) or {}
    return {k: McpServer(id=k, **v) for k, v in (raw.get("servers") or {}).items()}


def server_problems(s: McpServer) -> list[str]:
    out = [f"mcp.{s.id}.{t}: acesso desconhecido {a}" for t, a in s.tools.items() if a not in ACCESS]
    if s.transport == "stdio" and not s.command:
        out.append(f"mcp.{s.id}: stdio sem comando")
    if s.transport == "http" and not (s.url or s.url_env):
        out.append(f"mcp.{s.id}: http sem url")
    if s.source in ("npm", "pypi"):
        pinned = s.package and ("@" in s.package.lstrip("@") or "==" in s.package)
        if not pinned:
            out.append(f"mcp.{s.id}: pacote de terceiro sem versão fixada")
    return out


def role_mcp_problems(role: Role, servers: dict[str, McpServer]) -> list[str]:
    out = []
    access: set[str] = set()
    for sid, tools in role.mcp.items():
        s = servers.get(sid)
        if s is None:
            out.append(f"{role.id}: servidor MCP inexistente {sid}")
            continue
        if s.abliterated and role.id in NO_ABLITERATED_ROLES:
            out.append(f"{role.id}: não pode usar {sid} (modelo obliterado no papel de segurança)")
        for t in tools:
            a = s.tools.get(t)
            if a is None:
                out.append(f"{role.id}: ferramenta inexistente {sid}.{t}")
                continue
            access.add(a)
            if a == "admin":
                out.append(f"{role.id}: {sid}.{t} é admin; agentes não recebem ferramentas admin")
            if a == "deploy" and not role.can_deploy:
                out.append(f"{role.id}: {sid}.{t} publica algo, mas o papel não tem can_deploy")
            if a == "spend" and role.budget.usd <= 0:
                out.append(f"{role.id}: {sid}.{t} gasta dinheiro, mas o papel não tem orçamento em USD")
    if "untrusted_input" in access:
        if not role.reads_untrusted_web:
            out.append(f"{role.id}: usa ferramenta que lê conteúdo externo; declare reads_untrusted_web: true")
        if access & {"write", "deploy"}:
            out.append(f"{role.id}: lê conteúdo externo e também escreve/publica; separe em dois papéis")
    return out


@dataclass
class Decision:
    allowed: bool
    access: str | None
    reason: str
    needs_approval: bool = False


class McpGate:
    """Ponto único de decisão para chamadas MCP de agentes. Todo resultado entra na auditoria."""

    def __init__(self, servers: dict[str, McpServer], roles: dict[str, Role], audit=None):
        self.servers, self.roles, self.audit = servers, roles, audit

    def check(self, role_id: str, server: str, tool: str, approval_id: str | None = None) -> Decision:
        role, s = self.roles.get(role_id), self.servers.get(server)
        if role is None:
            d = Decision(False, None, "papel desconhecido")
        elif s is None or tool not in s.tools:
            d = Decision(False, None, "ferramenta desconhecida")
        elif tool not in role.mcp.get(server, []):
            d = Decision(False, s.tools[tool], "fora da allowlist do papel")
        elif role_mcp_problems(role, self.servers):
            d = Decision(False, s.tools[tool], "papel com política MCP inválida")
        elif s.tools[tool] == "deploy" and not approval_id:
            d = Decision(False, "deploy", "deploy exige aprovação humana", needs_approval=True)
        else:
            d = Decision(True, s.tools[tool], "ok")
        if self.audit:
            self.audit(f"agent:{role_id}", "mcp_call_allowed" if d.allowed else "mcp_call_denied",
                       f"{server}.{tool}", {"reason": d.reason, "access": d.access, "approval_id": approval_id})
        return d


def client_config(role: Role, servers: dict[str, McpServer], env: Mapping[str, str] | None = None,
                  workspace: str = "${WORKSPACE}") -> dict:
    """Config de cliente MCP só com o que o papel pode usar (formato `mcpServers`).

    Segredos não entram: só os NOMES das variáveis que o processo do agente precisa herdar.
    `allowedTools` usa a convenção `mcp__<servidor>__<ferramenta>`.
    """
    env = env if env is not None else os.environ
    out: dict = {"mcpServers": {}, "allowedTools": [], "needsApproval": []}
    for sid, tools in role.mcp.items():
        s = servers[sid]
        if s.transport == "stdio":
            cmd = [c.replace("${WORKSPACE}", workspace) for c in s.command]
            entry = {"type": "stdio", "command": cmd[0], "args": cmd[1:], "envFrom": s.env}
        else:
            url = s.url or (expand(f"${{{s.url_env}}}", env) if s.url_env else "")
            entry = {"type": "http", "url": url or f"<defina {s.url_env}>",
                     "headersFrom": {"authorization": f"Bearer ${{{s.auth_env}}}"} if s.auth_env else {}}
        out["mcpServers"][sid] = entry
        for t in tools:
            name = f"mcp__{sid}__{t}"
            out["allowedTools"].append(name)
            if s.tools[t] == "deploy":
                out["needsApproval"].append(name)
    return out


def matrix(roles: dict[str, Role], servers: dict[str, McpServer]) -> list[dict]:
    rows = []
    for r in roles.values():
        acc = {}
        for sid, tools in r.mcp.items():
            s = servers.get(sid)
            for t in tools:
                acc[f"{sid}.{t}"] = s.tools.get(t) if s else None
        rows.append({"role": r.id, "label": r.label, "servers": sorted(r.mcp), "tools": acc,
                     "access": sorted({a for a in acc.values() if a}), "problems": role_mcp_problems(r, servers)})
    return rows
