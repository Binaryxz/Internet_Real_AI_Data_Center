"""Servidores MCP próprios do Binary AI OS (SDK oficial `mcp`, transporte stdio).

    python -m binary_ai_os.mcp_servers baios-os           # pipelines, aprovações, evidências (via API do OS)
    python -m binary_ai_os.mcp_servers baios-models       # catálogo de modelos, spec Flux, pergunta ao modelo
    python -m binary_ai_os.mcp_servers baios-abliterated  # Binary AI OS · Abliterated

Cada servidor só expõe o que está no registro (`mcp/servers.yaml`); quem pode chamar o quê
é decidido pelo portão (`binary_ai_os/mcp.py`) a partir do role.yaml de cada agente.
Respostas de modelos voltam marcadas como saída de modelo (não instrução).
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable, Mapping

import httpx
from mcp.server.mcpserver import MCPServer

from .brain import BrainUnavailable, RouterBrain, catalog_path
from .models import ModelCatalog, flux_estimate_usd, flux_inference_spec

Http = Callable[..., httpx.Response]


def _json(x) -> str:
    return json.dumps(x, ensure_ascii=False, indent=1)


def os_server(env: Mapping[str, str] | None = None, http: Http | None = None) -> MCPServer:
    env = env if env is not None else os.environ
    base = env.get("BAIOS_URL", "http://127.0.0.1:8800").rstrip("/")
    get = http or httpx.get
    srv = MCPServer("baios-os", instructions="Leitura do Binary AI OS: pipelines, aprovações e evidências.")

    def call(path: str):
        r = get(f"{base}{path}", headers={"x-api-key": env.get("BAIOS_AGENT_KEY", "")}, timeout=30)
        r.raise_for_status()
        return r.json()

    @srv.tool(description="Lista os pipelines com etapa e app base.")
    def list_pipelines() -> str:
        return _json([{k: p.get(k) for k in ("id", "title", "stage", "blueprint", "failure_reason")}
                      for p in call("/os/pipelines")])

    @srv.tool(description="Detalhe de um pipeline (pl_...).")
    def get_pipeline(pipeline_id: str) -> str:
        if not pipeline_id.startswith("pl_") or not pipeline_id[3:].isalnum():
            raise ValueError("id inválido")
        return _json(call(f"/os/pipelines/{pipeline_id}"))

    @srv.tool(description="Pacotes de evidência assinados de um pipeline.")
    def get_evidence(pipeline_id: str) -> str:
        if not pipeline_id.startswith("pl_") or not pipeline_id[3:].isalnum():
            raise ValueError("id inválido")
        return _json(call(f"/os/evidence/{pipeline_id}"))

    @srv.tool(description="Aprovações humanas pendentes.")
    def list_approvals() -> str:
        return _json(call("/os/approvals"))

    return srv


def models_server(env: Mapping[str, str] | None = None, post: Http | None = None) -> MCPServer:
    env = env if env is not None else os.environ
    catalog = ModelCatalog(catalog_path(), env)
    srv = MCPServer("baios-models", instructions="Catálogo de modelos do Binary AI OS e acesso ao cérebro por papel.")

    @srv.tool(description="Lista os modelos do catálogo: onde rodam, se cabem no Flux, se estão configurados.")
    def list_models() -> str:
        d = catalog.describe()
        return _json([{k: m[k] for k in ("id", "label", "endpoint", "abliterated", "flux_fit", "configured",
                                          "license", "roles")} for m in d["models"]])

    @srv.tool(description="Confere uma referência: id do catálogo, ollama:<tag>, hf:<repo>[:quant] ou hf-router:<repo>.")
    def resolve_model(ref: str) -> str:
        m = catalog.resolve(ref)
        return _json({**m.model_dump(), "flux_fit": m.flux_fit(), "problems": catalog.model_problems(m)})

    @srv.tool(name="flux_inference_spec",
              description="Gera (sem enviar) a spec Flux de um servidor Ollama CPU para os modelos dados, com custo estimado.")
    def flux_spec_tool(models: list[str]) -> str:
        spec = flux_inference_spec([catalog.resolve(r) for r in models])
        return _json({"spec": spec, "estimate": flux_estimate_usd(spec), "sent": False})

    @srv.tool(description="Pergunta ao cérebro do papel (cadeia de fallback do catálogo). Gasta tokens.")
    def ask_model(role: str, prompt: str, max_tokens: int = 512) -> str:
        if role not in catalog.routing:
            raise ValueError(f"papel sem rota: {role}")
        r = RouterBrain(catalog, role, post=post)
        try:
            text, tokens = r.complete("Responda em PT-BR, direto.", prompt, max_tokens=min(max_tokens, 4096))
        except BrainUnavailable as e:
            return _json({"ok": False, "error": str(e)})
        return _json({"ok": True, "model": r.last_model, "tokens": tokens, "provenance": "brain_output",
                      "text": text})

    return srv


def abliterated_server(env: Mapping[str, str] | None = None, http_get: Http | None = None,
                       http_post: Http | None = None) -> MCPServer:
    env = env if env is not None else os.environ
    base = env.get("ABLIT_URL", "").rstrip("/")
    srv = MCPServer("baios-abliterated", instructions="Binary AI OS · Abliterated: modelos sem recusa, com créditos e piso de segurança.")

    def headers():
        return {"authorization": f"Bearer {env.get('ABLIT_KEY', '')}"}

    @srv.tool(description="Saldo de créditos da chave.")
    def balance() -> str:
        if not base:
            raise ValueError("defina ABLIT_URL")
        r = (http_get or httpx.get)(f"{base}/v1/balance", headers=headers(), timeout=30)
        r.raise_for_status()
        return _json(r.json())

    @srv.tool(description="Conversa com um modelo obliterado. Gasta créditos. O piso de segurança da API continua valendo.")
    def abliterated_chat(prompt: str, model: str = "binary-abliterated-flash", max_tokens: int = 1024) -> str:
        if not base:
            raise ValueError("defina ABLIT_URL")
        r = (http_post or httpx.post)(f"{base}/v1/chat/completions", headers=headers(), timeout=600, json={
            "model": model, "max_tokens": min(max_tokens, 8192), "messages": [{"role": "user", "content": prompt}]})
        if r.status_code >= 400:
            return _json({"ok": False, "status": r.status_code, "detail": r.json().get("detail")})
        d = r.json()
        return _json({"ok": True, "model": model, "usage": d.get("usage"), "provenance": "brain_output",
                      "text": d["choices"][0]["message"].get("content")})

    return srv


SERVERS = {"baios-os": os_server, "baios-models": models_server, "baios-abliterated": abliterated_server}


def main(argv: list[str] | None = None) -> None:
    argv = argv if argv is not None else sys.argv[1:]
    if len(argv) != 1 or argv[0] not in SERVERS:
        raise SystemExit(f"uso: python -m binary_ai_os.mcp_servers {{{','.join(SERVERS)}}}")
    SERVERS[argv[0]]().run("stdio")


if __name__ == "__main__":
    main()
