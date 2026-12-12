"""Comparativo de modelos: dados da Artificial Analysis + o que medimos aqui.

- Mercado: API gratuita da Artificial Analysis (índice de inteligência, índices por área,
  velocidade, preço). Atribuição obrigatória: a página mostra a fonte e o link.
- Nossos modelos: a nota é a do modelo de base na AA (marcada como tal; abliteração e
  quantização mudam o resultado). Velocidade é a medida aqui, nas chamadas reais.
- IAs da Forja: a nota é a da prova delas (ROUGE-L antes → depois), que NÃO é a escala da AA.

A chave da AA fica no banco (painel do operador), nunca no código nem no ambiente.
"""

from __future__ import annotations

import json
import re
import statistics
import threading
import time
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

AA_URL = "https://artificialanalysis.ai/api/v2/language/models/free"
SOURCE = {"name": "Artificial Analysis", "url": "https://artificialanalysis.ai/",
          "note": "Dados de mercado: Artificial Analysis (plano gratuito da API)."}
DOMAINS = [  # (campo da AA, rótulo)
    ("artificial_analysis_finance_and_accounting_index", "Finanças"),
    ("artificial_analysis_strategy_and_ops_index", "Estratégia"),
    ("artificial_analysis_legal_index", "Jurídico"),
    ("artificial_analysis_healthcare_and_medical_index", "Saúde"),
    ("artificial_analysis_engineering_index", "Engenharia"),
    ("artificial_analysis_economics_index", "Economia"),
]
II = "artificial_analysis_intelligence_index"
# provas que o OS também roda na IA do usuário (ou que dão contexto): passam adiante quando a AA publica
EVALS = ("mmlu_pro", "gpqa_diamond", "gpqa", "hle", "scicode", "ifbench", "healthbench", "aa_lcr")


def _pct(v):
    """AA publica provas em fração (0,917) e índices em 0–100: tudo vira 0–100."""
    return round(v * 100, 1) if isinstance(v, (int, float)) and v <= 1 else v
REFRESH_S = 24 * 3600
MARKET_TOP = 12


class BenchConfigIn(BaseModel):
    aa_api_key: str | None = Field(default=None, max_length=200)


def _slim(m: dict) -> dict:
    ev = m.get("evaluations") or {}
    perf = m.get("performance_v3") or {}
    price = m.get("pricing") or {}
    return {"slug": m.get("slug"), "name": m.get("name"), "creator": (m.get("model_creator") or {}).get("name"),
            "release_date": m.get("release_date"), "intelligence": ev.get(II),
            "domains": {label: ev.get(k) for k, label in DOMAINS},
            "evals": {k: _pct(ev[k]) for k in EVALS if isinstance(ev.get(k), (int, float))},
            "tps": perf.get("mean_output_tokens_per_second"),
            "price_in": price.get("price_1m_input_tokens"), "price_out": price.get("price_1m_output_tokens")}


def _family(name: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*$", "", name or "").strip().lower()


class Bench:
    def __init__(self, store, data_dir: Path, models, sync_models, http: httpx.Client | None = None):
        self.store, self.models, self.sync_models = store, models, sync_models
        self.cache = data_dir / "aa_models.json"
        self.http = http or httpx.Client(timeout=60)
        self._lock = threading.Lock()
        store.db.executescript("CREATE TABLE IF NOT EXISTS bench_config (k TEXT PRIMARY KEY, v TEXT);")

    # -- configuração
    def key(self) -> str | None:
        r = self.store.q("SELECT v FROM bench_config WHERE k='aa_api_key'")
        return r[0][0] if r and r[0][0] else None

    def set_key(self, key: str | None) -> None:
        self.store.q("INSERT INTO bench_config VALUES ('aa_api_key', ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                     ((key or "").strip(),))

    def cached(self) -> dict | None:
        try:
            return json.loads(self.cache.read_text())
        except (OSError, ValueError):
            return None

    # -- busca na AA
    def refresh(self) -> dict:
        key = self.key()
        if not key:
            raise HTTPException(409, {"code": "aa_key_missing", "message": "cadastre a chave da Artificial Analysis"})
        with self._lock:
            out, page, version = [], 1, None
            while page <= 20:
                r = self.http.get(AA_URL, params={"page": page}, headers={"x-api-key": key})
                if r.status_code in (401, 403):
                    raise HTTPException(502, {"code": "aa_key_rejected"})
                if r.status_code == 429:
                    raise HTTPException(503, {"code": "aa_rate_limited"})
                r.raise_for_status()
                body = r.json()
                version = body.get("intelligence_index_version", version)
                out += [_slim(m) for m in body.get("data", [])]
                if not (body.get("pagination") or {}).get("has_more"):
                    break
                page += 1
            data = {"fetched_at": time.time(), "index_version": version, "models": out}
            tmp = self.cache.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False))
            tmp.replace(self.cache)
            return data

    def start(self) -> None:
        def loop():
            while True:
                try:
                    c = self.cached()
                    if self.key() and (c is None or time.time() - c.get("fetched_at", 0) > REFRESH_S):
                        self.refresh()
                except Exception:  # noqa: BLE001  (AA fora do ar: tenta na próxima volta)
                    pass
                time.sleep(3600)
        threading.Thread(target=loop, daemon=True, name="aa-refresh").start()

    # -- medido aqui
    def measured(self, days: int = 14) -> dict[str, dict]:
        """tokens/s ponta a ponta (inclui ler o pedido) das chamadas reais, por modelo (média)."""
        # sem logs: vem dos totais anônimos do dia (soma de tokens/s e quantas chamadas), não de registro por pedido
        rows = self.store.q("SELECT model, SUM(tps_n), SUM(tps_sum) FROM usage_daily WHERE day>=? GROUP BY model",
                            (int(time.time() // 86400) - days,))
        by: dict[str, list[float]] = {}
        for model, n, total in rows:
            if n:
                b = by.setdefault(self.models.canon(model), [0, 0.0])
                b[0] += n
                b[1] += total
        return {m: {"tps": round(v[1] / v[0], 1), "calls": v[0]} for m, v in by.items()}

    # -- página
    def public(self) -> dict:
        """Mercado completo (para o usuário montar a visualização) + IAs publicadas da comunidade.

        Os modelos do nosso catálogo não entram: a comparação é da IA do usuário com o mercado.
        """
        self.sync_models()
        c = self.cached() or {}
        aa = sorted(c.get("models") or [], key=lambda m: (m["intelligence"] is None, -(m["intelligence"] or 0)))
        seen, default = set(), []
        for m in aa:
            fam = _family(m["name"])
            if m["intelligence"] is None or fam in seen:
                continue
            seen.add(fam)
            default.append(m["slug"])  # sugestão inicial: os melhores, uma variante por modelo
            if len(default) >= 6:
                break
        return {"source": SOURCE, "fetched_at": c.get("fetched_at"), "index_version": c.get("index_version"),
                "domains": [label for _, label in DOMAINS], "market": aa, "default_market": default}

    def ai_card(self, mid: str) -> dict | None:
        """Dados comparáveis de uma IA da Forja: preço, velocidade medida aqui e a nota da prova dela."""
        m = self.models.get(mid)
        if m is None:
            return None
        return {"id": mid, "base": m.get("base"), "eval": m.get("metrics"),
                "price_in": m["price"]["input"], "price_out": m["price"]["output"],
                "measured": self.measured().get(mid)}


def mount(app: FastAPI, *, store, require_admin, data_dir: Path, models, sync_models, env) -> Bench:
    bench = Bench(store, data_dir, models, sync_models)
    app.state.bench = bench
    if env.get("ABLIT_BENCH_REFRESH", "1") != "0":
        bench.start()
    adm = [Depends(require_admin)]

    @app.get("/public/benchmarks")
    def public_benchmarks():
        return bench.public()

    @app.get("/admin/benchmarks", dependencies=adm)
    def admin_benchmarks():
        c = bench.cached() or {}
        return {"aa_api_key": "configurado" if bench.key() else None, "fetched_at": c.get("fetched_at"),
                "models": len(c.get("models") or [])}

    @app.post("/admin/benchmarks", dependencies=adm)
    def admin_set_benchmarks(body: BenchConfigIn):
        if body.aa_api_key is not None:
            bench.set_key(body.aa_api_key)
        return admin_benchmarks()

    @app.post("/admin/benchmarks/refresh", dependencies=adm)
    def admin_refresh():
        d = bench.refresh()
        return {"fetched_at": d["fetched_at"], "models": len(d["models"])}

    return bench
