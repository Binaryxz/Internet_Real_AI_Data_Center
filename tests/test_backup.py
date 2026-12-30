"""Cópia de segurança: copia, perde o disco, restaura. O GitHub é simulado; o resto é o código de verdade."""
import base64
import importlib.util
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "deploy" / "orbit"))
import backup as bk  # noqa: E402


@pytest.fixture
def chave():
    segredo, cfg = bk.nova_chave()
    return segredo, cfg, {"x-backup-token": bk.do_segredo(segredo)[1]}


def dados(d: Path, conta="ana"):
    (d / "api").mkdir(parents=True)
    (d / "os/envs/x").mkdir(parents=True)
    c = sqlite3.connect(d / "api/ablit.db")
    c.executescript("CREATE TABLE contas(n TEXT); CREATE TABLE tarefas(t TEXT); INSERT INTO tarefas VALUES('texto secreto da tarefa');")
    c.execute("INSERT INTO contas VALUES(?)", (conta,))
    c.commit()
    c.close()
    (d / "api/account_pepper").write_text("pimenta")
    (d / "api/account_pepper").chmod(0o600)
    (d / "os/console_keys.json").write_text("{}")
    (d / "os/envs/x/lixo").write_text("x")
    (d / "os/grande.bin").write_bytes(b"0" * (bk.MAX_ARQUIVO + 1))


def contas(d):
    c = sqlite3.connect(d / "api/ablit.db")
    try:
        return [r[0] for r in c.execute("SELECT n FROM contas")]
    finally:
        c.close()


def cliente(d, cfg, reinicios=None):
    r = reinicios if reinicios is not None else []
    return TestClient(bk.criar(d, cfg, lambda: r.append(1)))


def test_so_entra_com_token_e_sai_lacrado(tmp_path, chave):
    segredo, cfg, h = chave
    dados(tmp_path)
    bk.preparar(tmp_path)
    c = cliente(tmp_path, cfg)
    assert c.get("/backup/dados").status_code == 401
    assert c.get("/backup/status", headers={"x-backup-token": cfg["token_sha256"]}).status_code == 401
    r = c.get("/backup/dados", headers=h)
    assert r.status_code == 200 and b"pimenta" not in r.content
    tar = bk.abrir(bk.do_segredo(segredo)[0], r.content)
    with pytest.raises(Exception):
        bk.abrir(bk.do_segredo(bk.nova_chave()[0])[0], r.content)
    bk.desempacotar(tar, tmp_path / "x")
    assert contas(tmp_path / "x") == ["ana"]
    assert b"texto secreto" not in (tmp_path / "x/api/ablit.db").read_bytes()
    assert (tmp_path / "x/api/account_pepper").stat().st_mode & 0o777 == 0o600
    assert not (tmp_path / "x/os/envs").exists() and not (tmp_path / "x/os/grande.bin").exists()
    assert "os/grande.bin" in r.headers["x-backup-resumo"]


def test_sem_configuracao_fica_fechado(tmp_path):
    assert TestClient(bk.criar(tmp_path, {})).get("/backup/status", headers={"x-backup-token": ""}).status_code == 401


def test_recusa_copia_ruim_e_nao_sobrescreve_dado_vivo(tmp_path, chave):
    _, cfg, h = chave
    dados(tmp_path)
    bk.preparar(tmp_path)
    r = []
    c = cliente(tmp_path, cfg, r)
    assert c.post("/backup/restaurar", content=b"x", headers=h).status_code == 409
    assert c.post("/backup/restaurar?forcar=1", content=b"x", headers=h).status_code == 422
    assert contas(tmp_path) == ["ana"] and not r


def test_porteiro(tmp_path):
    bk.preparar(tmp_path)
    p = bk.Porteiro(tmp_path)
    assert p.fechado({"type": "http", "method": "POST"}) and not p.fechado({"type": "http", "method": "GET"})
    m = bk.ler_marca(tmp_path)
    bk.gravar_marca(tmp_path, {**m, "criado": m["criado"] - bk.ESPERA - 1})
    assert not bk.Porteiro(tmp_path).fechado({"type": "http", "method": "POST"})


def test_ciclo_completo(tmp_path, chave, monkeypatch):
    """O script do repositório privado contra o servidor: copia, o disco some, a execução seguinte devolve tudo."""
    segredo, cfg, _ = chave
    monkeypatch.setenv("BACKUP_SEGREDO", segredo)
    monkeypatch.setenv("BACKUP_PAUSA", "0")
    spec = importlib.util.spec_from_file_location("copia", RAIZ / "deploy/backup/copia.py")
    copia = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copia)
    guardadas: dict[str, bytes] = {}

    def gh(*a):
        if a[:2] == ("release", "view"):
            if not guardadas:
                raise subprocess.CalledProcessError(1, "gh")
            return '{"assets":[' + ",".join(f'{{"name":"{n}"}}' for n in guardadas) + "]}"
        if a[1] == "upload":
            guardadas[Path(a[3]).name] = Path(a[3]).read_bytes()
        if a[1] == "download":
            (Path(a[6]) / a[4]).write_bytes(guardadas[a[4]])
        return ""

    disco = tmp_path / "no1"
    dados(disco)
    bk.preparar(disco)
    estado = {"c": cliente(disco, cfg), "d": disco}

    def reinicia():
        bk.preparar(estado["d"])
        estado["c"] = TestClient(bk.criar(estado["d"], cfg, reinicia))

    def http(metodo, rota, corpo=None, tentativas=8):
        r = estado["c"].request(metodo, rota, content=corpo, headers={"x-backup-token": copia.TOKEN})
        assert r.status_code == 200, r.text
        return r.content, r.headers

    monkeypatch.setattr(copia, "gh", gh)
    monkeypatch.setattr(copia, "http", http)
    monkeypatch.setattr(copia, "PEDACO", 100)  # força vários pedaços
    copia.main()
    assert len(guardadas) == 1

    novo = tmp_path / "no2"
    (novo / "api").mkdir(parents=True)
    estado["d"] = novo
    reinicia()
    sqlite3.connect(novo / "api/ablit.db").close()  # o site abriu um banco vazio
    copia.main()
    assert contas(novo) == ["ana"] and (novo / "api/account_pepper").read_text() == "pimenta"
    assert len(guardadas) == 1  # o disco vazio não virou cópia
    assert not bk.pendente(bk.ler_marca(novo)) and list(novo.glob(".antes-*"))


def test_rotacao(monkeypatch, chave):
    monkeypatch.setenv("BACKUP_SEGREDO", chave[0])
    spec = importlib.util.spec_from_file_location("copia2", RAIZ / "deploy/backup/copia.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    nomes = [f"dados-202701{d:02d}-{h:02d}1700.bin" for d in range(1, 21) for h in range(24)]
    fora = set(m.velhas(nomes))
    ficam = [n for n in nomes if n not in fora]
    assert ficam[-48:] == nomes[-48:] and len(ficam) == 48 + 12


def test_backup_json_publico_so_tem_o_que_pode():
    import json
    c = json.loads(bk.CONFIG.read_text())
    assert set(c) == {"publica", "token_sha256"} and len(base64.b64decode(c["publica"])) == 32
