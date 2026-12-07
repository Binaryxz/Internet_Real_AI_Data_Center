"""Comparativo: dados da Artificial Analysis (mock) + medido aqui + IAs da Forja."""

import json

import httpx

from test_api import A, chat, make, new_key, up  # noqa: F401  (up é fixture)


def aa_page(page):
    m = lambda slug, name, ii, tps, out: {  # noqa: E731
        "slug": slug, "name": name, "model_creator": {"name": "X"}, "release_date": "2026-01-01",
        "evaluations": {"artificial_analysis_intelligence_index": ii, "artificial_analysis_legal_index": ii and ii + 1},
        "performance_v3": {"mean_output_tokens_per_second": tps},
        "pricing": {"price_1m_input_tokens": 1, "price_1m_output_tokens": out}}
    if page == 1:
        return {"intelligence_index_version": 5, "pagination": {"has_more": True}, "data": [
            m("top-max", "Top (Max)", 65, 100, 40), m("top-high", "Top (High)", 60, 90, 40),
            m("qwen3-8-27b-non-reasoning", "Qwen3.8 27B (Non-reasoning)", 10, 53, 3)]}
    return {"pagination": {"has_more": False}, "data": [m("semnota", "Sem Nota", None, 10, 1)]}


def test_benchmarks_compare_market_ours_and_forja(tmp_path, up, monkeypatch):
    reg = tmp_path / "registry.json"
    reg.write_text(json.dumps([{"id": "ia-cafe", "base": "Qwen/Qwen3-0.6B",
                                "metrics": {"metric": "rouge_l", "before": 0.26, "after": 0.33}}]))
    monkeypatch.setenv("ABLIT_FORJA_REGISTRY", str(reg))
    c = make(tmp_path, up)
    seen = []

    def aa(req):
        seen.append(req.headers.get("x-api-key"))
        return httpx.Response(200, json=aa_page(int(req.url.params.get("page", 1))))
    c.app.state.bench.http = httpx.Client(transport=httpx.MockTransport(aa))
    # sem chave: não busca e diz o que falta
    assert c.post("/admin/benchmarks/refresh", headers=A).json()["detail"]["code"] == "aa_key_missing"
    assert c.post("/admin/benchmarks", json={"aa_api_key": "aa_teste"}, headers=A).json()["aa_api_key"] == "configurado"
    assert "aa_teste" not in c.get("/admin/benchmarks", headers=A).text  # a chave nunca volta
    assert c.post("/admin/benchmarks/refresh", headers=A).json()["models"] == 4
    assert seen == ["aa_teste", "aa_teste"]
    _, auth = new_key(c)
    assert chat(c, auth, model="qwen3.8-binary-27b").status_code == 200
    b = c.get("/public/benchmarks").json()
    assert b["source"]["url"] == "https://artificialanalysis.ai/" and b["index_version"] == 5
    assert [m["name"] for m in b["market"]] == ["Top (Max)", "Qwen3.8 27B (Non-reasoning)"]  # uma variante por modelo
    ours = {m["id"]: m for m in b["ours"]}
    assert ours["qwen3.8-binary-27b"]["base"]["intelligence"] == 10
    assert ours["qwen3.8-binary-27b"]["base"]["domains"]["Jurídico"] == 11
    assert ours["qwen3.6-binary-35b-a3b"]["base"] is None  # sem dado na AA: não inventa
    f = b["forja"][0]
    assert f["id"] == "ia-cafe" and f["eval"]["after"] == 0.33
