import hashlib
import sqlite3

from app.main import create_app
from fastapi.testclient import TestClient


def test_chave_fixa_renasce_e_nao_e_reposta(tmp_path, monkeypatch):
    monkeypatch.setenv("ABLIT_STATIC_KEYS", "dono:100:sha256:" + hashlib.sha256(b"bx_teste").hexdigest())
    h = {"authorization": "Bearer bx_teste"}
    for pasta in ("a", "b"):  # disco novo: a mesma chave volta
        assert TestClient(create_app(data_dir=tmp_path / pasta)).get("/v1/models", headers=h).status_code == 200
    c = sqlite3.connect(tmp_path / "a/ablit.db")
    c.execute("UPDATE keys SET credits_micro=5")
    c.commit()
    create_app(data_dir=tmp_path / "a")  # reinício comum não recarrega o saldo
    assert c.execute("SELECT credits_micro FROM keys").fetchall() == [(5,)]
    c.execute("UPDATE keys SET active=0")
    c.commit()
    assert TestClient(create_app(data_dir=tmp_path / "a")).get("/v1/models", headers=h).status_code == 401


def test_reativar_chave_antiga(tmp_path):
    adm = {"x-admin-key": "adm"}
    c = TestClient(create_app(data_dir=tmp_path, admin_key_sha256=hashlib.sha256(b"adm").hexdigest()))
    velha = "bx_" + "a" * 43
    h = {"authorization": f"Bearer {velha}"}
    corpo = {"name": "cliente", "credits_usd": 7, "chave_antiga": velha}
    assert c.get("/v1/models", headers=h).status_code == 401
    r = c.post("/admin/keys", json=corpo, headers=adm)
    assert r.status_code == 201 and velha not in r.text
    assert c.get("/v1/models", headers=h).status_code == 200
    assert c.post("/admin/keys", json=corpo, headers=adm).status_code == 409
    assert c.post("/admin/keys", json={**corpo, "chave_antiga": "123"}, headers=adm).status_code == 422
    assert c.post("/admin/keys", json=corpo).status_code == 401


def test_chave_desconhecida_aparece_no_painel_e_volta(tmp_path):
    adm = {"x-admin-key": "adm"}
    c = TestClient(create_app(data_dir=tmp_path, admin_key_sha256=hashlib.sha256(b"adm").hexdigest()))
    velha = "bx_" + "Z" * 43
    h = {"x-api-key": velha}
    for _ in range(3):
        assert c.get("/v1/models", headers=h).status_code == 401
    c.get("/v1/models", headers={"x-api-key": "lixo"})
    assert c.get("/admin/keys/recusadas").status_code == 401
    r = c.get("/admin/keys/recusadas", headers=adm)
    (k,) = r.json()["chaves"]
    assert k["vezes"] == 3 and k["dica"] == "bx_ZZZZ…ZZZZ" and velha not in r.text
    url = f"/admin/keys/recusadas/{k['id']}/reativar"
    assert c.post(url, json={"name": "x", "credits_usd": 3}).status_code == 401
    kid = c.post(url, json={"name": "loja", "credits_usd": 3}, headers=adm).json()["id"]
    assert c.get("/v1/models", headers=h).status_code == 200
    assert c.get("/admin/keys/recusadas", headers=adm).json()["chaves"] == []
    c.post(f"/admin/keys/{kid}/revoke", headers=adm)  # revogada não volta para a lista
    assert c.get("/v1/models", headers=h).status_code == 401
    assert c.get("/admin/keys/recusadas", headers=adm).json()["chaves"] == []


def test_recusadas_tem_teto(tmp_path):
    c = TestClient(create_app(data_dir=tmp_path, admin_key_sha256=hashlib.sha256(b"adm").hexdigest()))
    for i in range(520):
        c.get("/v1/models", headers={"x-api-key": f"bx_{i:043d}"})
    assert len(c.get("/admin/keys/recusadas", headers={"x-admin-key": "adm"}).json()["chaves"]) == 500
