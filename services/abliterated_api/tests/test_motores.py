"""Endereço das máquinas de modelo (PUT /admin/motores): o token entra, fica só no disco e nunca volta."""
import hashlib
import json

import httpx
from fastapi.testclient import TestClient

from app.main import create_app

ADM = {"x-admin-key": "adm"}


def test_motores(tmp_path):
    visto = []
    c = TestClient(create_app(data_dir=tmp_path, upstream_url="http://motor/v1", admin_key_sha256=hashlib.sha256(b"adm").hexdigest(),
                              transport=httpx.MockTransport(lambda r: (visto.append(r.url.path), httpx.Response(200, json={}))[1])))
    u = {"motores": {"m1": {"url": "https://m1.app.runonflux.io/", "token": "segredo"}}}
    assert c.put("/admin/motores", json=u).status_code == 401
    r = c.put("/admin/motores", json=u, headers=ADM)
    assert r.json() == {"motores": {"m1": {"url": "https://m1.app.runonflux.io"}}} and "/motor/reload" in visto
    f = tmp_path / "motores.json"
    assert json.loads(f.read_text())["m1"]["token"] == "segredo" and f.stat().st_mode & 0o777 == 0o600
    assert "segredo" not in c.get("/admin/motores", headers=ADM).text
    u["motores"]["m1"]["token"] = ""
    assert c.put("/admin/motores", json=u, headers=ADM).status_code == 200 and json.loads(f.read_text())["m1"]["token"] == "segredo"
    u["motores"]["m1"]["url"] = "https://outro.lugar"  # endereço novo não herda o token
    assert c.put("/admin/motores", json=u, headers=ADM).status_code == 422
    for ruim in ("http://site.com", "https://a.b/caminho", "ftp://x"):
        assert c.put("/admin/motores", json={"motores": {"m1": {"url": ruim, "token": "t"}}}, headers=ADM).status_code == 422
