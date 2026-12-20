"""Hospedagem dedicada do modelo do cliente na jurisdição que ele escolher.

O dono pediu: hospedar o modelo do cliente em jurisdição à escolha, recomendar jurisdições com
mais privacidade, subir uma instância paga no Run-on-Flux com **margem de 50%** e white-label.

IMPORTANTE — o que este módulo FAZ e o que NÃO faz:
- FAZ: mostra jurisdições (com nota honesta), estima o custo mensal pela fórmula pública do Flux,
  aplica a margem de 50% e registra um PEDIDO de instância pro operador decidir.
- NÃO faz: não provisiona nada, não gasta nada, não aluga máquina. Subir instância e gastar dinheiro
  é decisão do dono (ver CLAUDE.md). O pedido fica como `pending` até o operador agir manualmente.

Honestidade sobre jurisdição: o Flux é descentralizado; não dá para GARANTIR o país físico do nó.
Dá para PREFERIR/pedir uma região e o operador provisiona mirando nela quando houver provedor. A nota
é orientação geral de privacidade, não aconselhamento jurídico.
"""
from __future__ import annotations

import math
import secrets
import time

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

MARGIN_PCT = 50  # margem do dono sobre o custo do Flux
FLUX_RATES = {"per01Cpu": 0.15, "per100MbRam": 0.05, "perGbSsd": 0.02, "minimumPerApp": 0.99}

# Camadas de privacidade por participação em acordos de inteligência (fato citável, não aconselhamento).
# Quanto menos compartilhamento, "mais privada". O mapa do site colore as jurisdições por estas camadas.
TIERS = [
    {"code": "fora14", "label": "Fora dos 14 Eyes", "rank": 1, "role": "ok",
     "note": "Não participa dos acordos de inteligência 5/9/14 Eyes — a camada mais privada."},
    {"code": "nove14", "label": "9/14 Eyes", "rank": 2, "role": "warn",
     "note": "Participa dos acordos ampliados de compartilhamento (9/14 Eyes)."},
    {"code": "cinco", "label": "5 Eyes", "rank": 3, "role": "bad",
     "note": "Participa do núcleo 5 Eyes — menor garantia de privacidade jurisdicional."},
]

# Nota honesta: fatos citáveis (14 Eyes), sem virar aconselhamento jurídico. `recommended` = mais privado.
# lat/lng = posição aproximada pra plotar no mapa; `tier` = camada de privacidade (acima).
JURISDICTIONS = [
    {"code": "IS", "name": "Islândia", "recommended": True, "tier": "fora14", "lat": 64.9, "lng": -19.0,
     "note": "Fora dos acordos de inteligência 14 Eyes, forte tradição de proteção de dados e energia renovável barata."},
    {"code": "CH", "name": "Suíça", "recommended": True, "tier": "fora14", "lat": 46.8, "lng": 8.2,
     "note": "Fora da UE e dos 14 Eyes, leis de privacidade rígidas e estabilidade jurídica."},
    {"code": "RO", "name": "Romênia", "recommended": True, "tier": "fora14", "lat": 45.9, "lng": 24.9,
     "note": "Dentro da UE (GDPR), fora dos 14 Eyes, historicamente resistente a retenção obrigatória de dados."},
    {"code": "SG", "name": "Singapura", "recommended": False, "tier": "fora14", "lat": 1.35, "lng": 103.8,
     "note": "Fora dos 14 Eyes; baixa latência na Ásia. Regras próprias de acesso a dados."},
    {"code": "DE", "name": "Alemanha", "recommended": False, "tier": "nove14", "lat": 51.1, "lng": 10.4,
     "note": "UE (GDPR), proteção de dados forte; participa de acordos de compartilhamento (14 Eyes)."},
    {"code": "NL", "name": "Países Baixos", "recommended": False, "tier": "nove14", "lat": 52.1, "lng": 5.3,
     "note": "UE (GDPR), boa infraestrutura; participa dos 9/14 Eyes."},
    {"code": "CA", "name": "Canadá", "recommended": False, "tier": "cinco", "lat": 56.1, "lng": -106.3,
     "note": "Participa dos 5 Eyes. Boa infraestrutura; escolha se latência na América do Norte importa mais."},
    {"code": "US", "name": "Estados Unidos", "recommended": False, "tier": "cinco", "lat": 39.8, "lng": -98.6,
     "note": "Participa dos 5 Eyes. Maior oferta de nós; menor garantia de privacidade jurisdicional."},
    {"code": "BR", "name": "Brasil", "recommended": False, "tier": "fora14", "lat": -14.2, "lng": -51.9,
     "note": "Fora dos 14 Eyes (LGPD); menor latência no Brasil. Escolha por proximidade, não por privacidade extra."},
]

# Planos de CPU (a realidade atual: inferência em CPU, estilo colibri). GPU fica "sob consulta".
PLANS = [
    {"id": "cpu-compacto", "name": "CPU compacto", "cpu": 4, "ram_mb": 8192, "hdd_gb": 60, "instances": 1,
     "note": "Um modelo obliterado pequeno/médio (até ~14B) em CPU, instância dedicada."},
    {"id": "cpu-padrao", "name": "CPU padrão", "cpu": 8, "ram_mb": 32768, "hdd_gb": 120, "instances": 1,
     "note": "Um 35B MoE (A3B) em CPU, estilo colibri, instância dedicada."},
]
PLAN_BY_ID = {p["id"]: p for p in PLANS}
JURIS_CODES = {j["code"] for j in JURISDICTIONS}

GEO_NOTE = ("O Flux é descentralizado: dá para pedir/preferir uma região, mas o país físico do nó não é "
            "garantido — depende dos provedores disponíveis. O operador provisiona mirando a jurisdição pedida.")
DISCLAIMER = ("Valores são estimativa pela fórmula pública do Flux, já com a margem da Binary. A cotação final e a "
              "subida da instância são feitas pelo operador. As notas de jurisdição são orientação geral, não "
              "aconselhamento jurídico.")


def flux_month_usd(cpu: float, ram_mb: float, hdd_gb: float, instances: int = 1, rates: dict = FLUX_RATES) -> float:
    """Mesma fórmula pública do Flux usada no OS (binary_ai_os/models.py), replicada aqui pra não acoplar os serviços."""
    raw = cpu * rates["per01Cpu"] * 10 + ram_mb * rates["per100MbRam"] / 100 + hdd_gb * rates["perGbSsd"]
    per = math.ceil(round(raw / 3 * 100, 6)) / 100 * instances
    discount = 0.0
    if instances < 4 and cpu < 3 and ram_mb < 6000 and hdd_gb < 150:
        discount = 0.20
    elif instances < 4 and cpu < 7 and ram_mb < 29000 and hdd_gb < 370:
        discount = 0.10
    return max(rates["minimumPerApp"], round(per * (1 - discount), 2))


MAX_INSTANCES = 10  # multi-instância: o cliente pode pedir várias (descentralização)


def quote_for(plan: dict, instances: int = 1) -> dict:
    n = max(1, min(MAX_INSTANCES, int(instances or 1)))
    base1 = flux_month_usd(plan["cpu"], plan["ram_mb"], plan["hdd_gb"], 1)  # por instância
    total1 = round(base1 * (1 + MARGIN_PCT / 100), 2)
    return {"base_usd_month": base1, "margin_pct": MARGIN_PCT, "margin_usd_month": round(total1 - base1, 2),
            "total_usd_month": total1, "instances": n,
            "base_total_usd_month": round(base1 * n, 2), "total_all_usd_month": round(total1 * n, 2)}


def plans_with_quote() -> list[dict]:
    return [{**p, "quote": quote_for(p)} for p in PLANS]


class HostingRequestIn(BaseModel):
    jurisdiction: str = Field(min_length=2, max_length=2)
    plan_id: str = Field(min_length=1, max_length=40)
    instances: int = Field(default=1, ge=1, le=MAX_INSTANCES)
    model_name: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=2000)


class HostingDecision(BaseModel):
    status: str = Field(pattern="^(pending|provisioning|live|declined)$")


def mount(app: FastAPI, *, store, require_admin, current_user, csrf) -> None:
    store.q("CREATE TABLE IF NOT EXISTS hosting_requests (id TEXT PRIMARY KEY, user_id TEXT, jurisdiction TEXT, "
            "plan_id TEXT, model_name TEXT, notes TEXT, quote_usd REAL, status TEXT DEFAULT 'pending', "
            "created REAL, decided REAL)")
    # multi-instância: coluna adicionada depois (padrão 1), no padrão ALTER-add do resto da API.
    cols = {r[1] for r in store.q("PRAGMA table_info(hosting_requests)")}
    if "instances" not in cols:
        store.q("ALTER TABLE hosting_requests ADD COLUMN instances INTEGER DEFAULT 1")

    def row(r: tuple) -> dict:
        j = next((x for x in JURISDICTIONS if x["code"] == r[2]), None)
        return {"id": r[0], "user_id": r[1], "jurisdiction": r[2],
                "jurisdiction_name": (j or {}).get("name", r[2]),
                "lat": (j or {}).get("lat"), "lng": (j or {}).get("lng"), "tier": (j or {}).get("tier"),
                "plan_id": r[3], "model_name": r[4], "notes": r[5], "quote_usd": r[6], "status": r[7],
                "created": r[8], "decided": r[9], "instances": (r[10] if len(r) > 10 and r[10] else 1)}

    SEL = ("SELECT id, user_id, jurisdiction, plan_id, model_name, notes, quote_usd, status, created, "
           "decided, instances FROM hosting_requests")

    @app.get("/public/hosting")
    def public_hosting():
        return {"margin_pct": MARGIN_PCT, "geo_note": GEO_NOTE, "disclaimer": DISCLAIMER,
                "jurisdictions": JURISDICTIONS, "tiers": TIERS, "plans": plans_with_quote(),
                "max_instances": MAX_INSTANCES, "gpu_note": "GPU: sob consulta.",
                "multi_note": "Você pode subir mais de uma instância, em jurisdições diferentes — "
                              "descentralização de verdade. O preço é por instância."}

    @app.post("/account/hosting/requests", dependencies=[Depends(csrf)], status_code=201)
    def create_request(body: HostingRequestIn, user: dict = Depends(current_user)):
        if body.jurisdiction not in JURIS_CODES:
            raise HTTPException(422, {"code": "unknown_jurisdiction"})
        plan = PLAN_BY_ID.get(body.plan_id)
        if plan is None:
            raise HTTPException(422, {"code": "unknown_plan"})
        rid = "host_" + secrets.token_hex(6)
        total = quote_for(plan, body.instances)["total_all_usd_month"]
        store.q("INSERT INTO hosting_requests (id, user_id, jurisdiction, plan_id, model_name, notes, quote_usd, "
                "status, created, instances) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (rid, user["id"], body.jurisdiction, body.plan_id, body.model_name, body.notes,
                 total, "pending", time.time(), body.instances))
        return {"id": rid, "status": "pending", "instances": body.instances, "quote_usd": total,
                "message": "Pedido registrado. O operador vai cotar e subir a instância; nada é cobrado automaticamente."}

    @app.get("/account/hosting/requests")
    def my_requests(user: dict = Depends(current_user)):
        rows = store.q(SEL + " WHERE user_id=? ORDER BY created DESC", (user["id"],))
        return [row(r) for r in rows]

    @app.get("/admin/hosting/requests", dependencies=[Depends(require_admin)])
    def admin_requests():
        rows = store.q(SEL + " ORDER BY created DESC")
        return [row(r) for r in rows]

    @app.post("/admin/hosting/requests/{rid}/decide", dependencies=[Depends(require_admin)])
    def decide(rid: str, body: HostingDecision):
        if not store.q("SELECT 1 FROM hosting_requests WHERE id=?", (rid,)):
            raise HTTPException(404, {"code": "request_not_found"})
        store.q("UPDATE hosting_requests SET status=?, decided=? WHERE id=?", (body.status, time.time(), rid))
        return {"id": rid, "status": body.status}
