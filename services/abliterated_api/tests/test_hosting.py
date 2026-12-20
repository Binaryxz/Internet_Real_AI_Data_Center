"""Hospedagem: cotação com margem, multi-instância, camadas de privacidade e coordenadas do mapa."""
from __future__ import annotations

import pytest

from app.hosting import MARGIN_PCT, PLAN_BY_ID, TIERS, quote_for
from test_accounts import CSRF, signup
from test_api import Upstream, make


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "1")
    return make(tmp_path, up)


def test_margin_is_transparent_and_matches_owner_numbers():
    q = quote_for(PLAN_BY_ID["cpu-compacto"], 1)
    assert q["base_usd_month"] == 3.39 and q["margin_pct"] == MARGIN_PCT
    assert q["margin_usd_month"] == 1.69 and q["total_usd_month"] == 5.08


def test_quote_scales_by_instances():
    q = quote_for(PLAN_BY_ID["cpu-compacto"], 3)
    assert q["instances"] == 3
    assert q["base_total_usd_month"] == 10.17 and q["total_all_usd_month"] == 15.24
    # teto de instâncias
    assert quote_for(PLAN_BY_ID["cpu-compacto"], 99)["instances"] == 10


def test_public_hosting_has_tiers_and_coords(c):
    d = c.get("/public/hosting").json()
    assert len(d["tiers"]) == len(TIERS) and d["max_instances"] == 10
    for j in d["jurisdictions"]:
        assert j["tier"] in {t["code"] for t in TIERS}
        assert isinstance(j["lat"], (int, float)) and isinstance(j["lng"], (int, float))


def test_request_stores_instances_and_total(c):
    signup(c)
    r = c.post("/account/hosting/requests",
               json={"jurisdiction": "IS", "plan_id": "cpu-compacto", "instances": 3}, headers=CSRF)
    assert r.status_code == 201, r.text
    assert r.json()["instances"] == 3 and r.json()["quote_usd"] == 15.24
    mine = c.get("/account/hosting/requests").json()
    assert mine[0]["instances"] == 3 and mine[0]["quote_usd"] == 15.24
    assert mine[0]["tier"] == "fora14" and mine[0]["jurisdiction_name"] == "Islândia"
