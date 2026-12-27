"""Liga/desliga de features por conta (carteira, documentos, conectores, navegador)."""
from __future__ import annotations

import pytest

from app import features
from test_accounts import CSRF, signup
from test_api import Upstream, make


@pytest.fixture
def up():
    return Upstream()


@pytest.fixture
def c(tmp_path, up, monkeypatch):
    monkeypatch.setenv("ABLIT_SIGNUP_OPEN", "1")
    monkeypatch.setenv("ABLIT_SIGNUP_CREDIT_USD", "5")
    return make(tmp_path, up)


def test_defaults_all_on(c):
    signup(c)
    d = c.get("/account/features", headers=CSRF).json()
    assert d["features"] == {"carteira": True, "documentos": True, "conectores": True, "navegador": True}
    assert set(d["labels"]) == set(features.FEATURES)


def test_toggle_persists_and_only_known_features(c):
    signup(c)
    r = c.put("/account/features", headers=CSRF, json={"carteira": False, "inexistente": True})
    assert r.status_code == 200, r.text
    assert r.json()["features"]["carteira"] is False
    assert "inexistente" not in r.json()["features"]
    # persiste na releitura; as outras seguem ligadas
    d = c.get("/account/features", headers=CSRF).json()["features"]
    assert d == {"carteira": False, "documentos": True, "conectores": True, "navegador": True}


def test_enabled_helper_and_unknown_owner(c):
    uid = signup(c)
    store = c.app.state.store
    features.set_many(store, uid, {"conectores": False})
    assert features.enabled(store, uid, "conectores") is False
    assert features.enabled(store, uid, "carteira") is True
    assert features.enabled(store, "", "carteira") is True  # sem dono: tudo liberado
