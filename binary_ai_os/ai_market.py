"""Catálogo de dados: buscar e importar conjuntos do Hugging Face, do Kaggle e do Google Cloud Storage.

- Hugging Face: busca e leitura pela API pública (dataset viewer). Conjunto fechado pede o token do dono.
- Kaggle: a API exige a conta do dono (usuário e chave do kaggle.json), cadastrada pelo admin no console.
- Google Cloud Storage: bucket público sem credencial, ou privado com uma conta de serviço (só leitura).

Importar = baixar, sortear até `max_rows` linhas espalhadas pelo conjunto e entregar um arquivo que os
dados da IA (ai_data) já sabem ler: pares viram exemplos; tabela vira trecho de conhecimento.
Cada conjunto guarda origem e licença. Licença não comercial impede publicar a IA na comunidade do
Abliterated (que tem receita); licença desconhecida fica marcada "a confirmar".

As credenciais ficam em market_secrets.json (0600) no volume do servidor e a API nunca as devolve.
Os endereços são fixos (nada vem do usuário além do identificador do conjunto): sem SSRF.
"""

from __future__ import annotations

import base64
import csv
import json
import math
import os
import random
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

import httpx

HF_API = "https://huggingface.co/api"
HF_ROWS = "https://datasets-server.huggingface.co"
KAGGLE = "https://www.kaggle.com/api/v1"
GCS = "https://storage.googleapis.com/storage/v1"
GCS_SCOPE = "https://www.googleapis.com/auth/devstorage.read_only"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
SOURCES = {"huggingface": "Hugging Face", "kaggle": "Kaggle", "gcs": "Google Cloud Storage"}
SUPPORTED = (".jsonl", ".json", ".csv", ".tsv", ".txt", ".md")
DEFAULT_ROWS, MAX_ROWS = 2000, 20000
MAX_DOWNLOAD = 500 * 1024 * 1024
MAX_TEXT = 20 * 1024 * 1024  # .txt/.md: os primeiros 20 MB bastam (a Forja usa até 80 trechos por rodada)
PAGE = 100  # linhas por chamada no dataset viewer do Hugging Face
RUNNING_STATES = ("na fila", "baixando", "convertendo")
RETRIES, BACKOFF = 3, 1.0  # 429 (limite de chamadas): até 3 novas tentativas; BACKOFF=0 nos testes

HF_REF = re.compile(r"[\w.-]{1,96}(?:/[\w.-]{1,96})?")
KAGGLE_REF = re.compile(r"[\w.-]{1,64}/[\w.-]{1,96}")
GCS_REF = re.compile(r"(?:gs://)?([a-z0-9][a-z0-9._-]{1,220})(?:/(.*))?")


class MarketError(ValueError):
    def __init__(self, message: str, code: str = "market_error", status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


def need(source: str) -> MarketError:
    return MarketError(f"conecte o {SOURCES[source]} primeiro (admin: Dados de treino → Conexões)", "not_connected", 409)


# ------------------------------------------------------------------ licença
_NC = re.compile(r"(?<![a-z])nc(?![a-z])|non[- ]?commercial|research[- ]only|academic[- ]only|personal[- ]use", re.I)
_OK = re.compile(r"(?<![a-z])(?:mit|apache|bsd|cc0|cc[- ]?by|odc|odbl|pddl|cdla|gpl|lgpl|agpl|mpl|unlicense|"
                 r"openrail|wtfpl|isc)(?![a-z])|public domain|dom[ií]nio p[uú]blico|open database|"
                 r"creative commons|government works|attribution", re.I)


def license_info(name) -> dict:
    """commercial: True (pode vender), False (não comercial), None (desconhecida: a confirmar)."""
    if isinstance(name, list):
        name = name[0] if name else None
    n = str(name or "").strip()[:120]
    if not n or n.lower() in ("unknown", "other", "unspecified", "none", "desconhecida"):
        return {"license": n or "desconhecida", "commercial": None}
    if _NC.search(n):
        return {"license": n, "commercial": False}
    if _OK.search(n):
        return {"license": n, "commercial": True}
    return {"license": n, "commercial": None}


# ------------------------------------------------------------------ amostragem
def _reservoir(items, k: int, seed: int = 7) -> tuple[list, int]:
    """Sorteio uniforme de k itens num fluxo de tamanho desconhecido (não carrega tudo na memória)."""
    rnd, out, n = random.Random(seed), [], 0
    for n, x in enumerate(items, 1):
        if len(out) < k:
            out.append(x)
        else:
            j = rnd.randrange(n)
            if j < k:
                out[j] = x
    return out, n


def _write_jsonl(path: Path, rows) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")


def sample_file(path: Path, name: str, max_rows: int, work: Path) -> tuple[Path, str, int | None, int]:
    """Arquivo baixado → arquivo pronto para ai_data (no máximo max_rows linhas sorteadas). Devolve
    (caminho, extensão de saída, linhas no original, linhas importadas)."""
    ext = Path(name).suffix.lower()
    out = work / f"pronto{ext if ext in ('.txt', '.md') else '.jsonl'}"
    if ext in (".csv", ".tsv"):
        csv.field_size_limit(min(sys.maxsize, 1 << 30))  # células longas (textos) não quebram a leitura
        with path.open(newline="", encoding="utf-8-sig", errors="replace") as fh:
            reader = csv.DictReader(fh, delimiter="\t" if ext == ".tsv" else ",")
            rows, total = _reservoir(({k: v for k, v in r.items() if k is not None} for r in reader), max_rows)
        _write_jsonl(out, rows)
        return out, ".jsonl", total, len(rows)
    if ext == ".jsonl":
        with path.open(encoding="utf-8-sig", errors="replace") as fh:
            lines, total = _reservoir((ln.strip() for ln in fh if ln.strip()), max_rows)
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out, ".jsonl", total, len(lines)
    if ext == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
        except ValueError as e:
            raise MarketError(f"JSON inválido no conjunto: {str(e)[:120]}") from None
        rows = data if isinstance(data, list) else (
            data.get("data") or data.get("examples") or data.get("rows") or [data] if isinstance(data, dict) else [])
        picked = random.Random(7).sample(rows, max_rows) if len(rows) > max_rows else rows
        _write_jsonl(out, picked)
        return out, ".jsonl", len(rows), len(picked)
    if ext in (".txt", ".md"):
        with path.open("rb") as src, out.open("wb") as dst:
            dst.write(src.read(MAX_TEXT))
        return out, ext, None, 0
    raise MarketError(f"formato não aceito ({ext or 'sem extensão'}): use {', '.join(SUPPORTED)}", "bad_format")


def _unzip(path: Path, want: str | None, work: Path) -> tuple[Path, str]:
    with zipfile.ZipFile(path) as z:
        members = [m for m in z.infolist() if not m.is_dir() and Path(m.filename).suffix.lower() in SUPPORTED]
        if not members:
            raise MarketError("o pacote não tem arquivo em formato aceito (.csv, .jsonl, .json, .tsv, .txt, .md)",
                              "bad_format")
        m = next((x for x in members if want and Path(x.filename).name == Path(want).name), None) \
            or max(members, key=lambda x: x.file_size)
        out = work / f"extraido{Path(m.filename).suffix.lower()}"
        n = 0
        with z.open(m) as src, out.open("wb") as dst:
            while chunk := src.read(1 << 20):
                n += len(chunk)
                if n > MAX_DOWNLOAD:  # o tamanho declarado no zip pode mentir
                    raise MarketError("arquivo acima de 500 MB depois de descompactar", "too_large", 413)
                dst.write(chunk)
        return out, Path(m.filename).name


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


# ------------------------------------------------------------------ catálogo
class Market:
    def __init__(self, data_dir: Path, http: httpx.Client | None = None):
        self.file = data_dir / "market_secrets.json"
        self.http = http or httpx.Client(timeout=60, headers={"user-agent": "binary-ai-os/0.1"})
        self._lock = threading.RLock()
        self._gtoken: tuple[str | None, float] = (None, 0.0)
        self._running: set[str] = set()

    # -------------------------------------------------------- credenciais
    def _secrets(self) -> dict:
        try:
            return json.loads(self.file.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, data: dict) -> None:
        tmp = self.file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh)
        tmp.replace(self.file)

    def connections(self) -> dict:
        s = self._secrets()
        return {
            "huggingface": {"name": SOURCES["huggingface"], "connected": bool(s.get("huggingface")), "required": False,
                            "note": "busca e conjuntos abertos funcionam sem token; o token libera conjuntos fechados"},
            "kaggle": {"name": SOURCES["kaggle"], "connected": bool(s.get("kaggle")), "required": True,
                       "username": (s.get("kaggle") or {}).get("username"),
                       "note": "a API do Kaggle exige conta: usuário e chave do kaggle.json"},
            "gcs": {"name": SOURCES["gcs"], "connected": bool(s.get("gcs")), "required": False,
                    "client_email": ((s.get("gcs") or {}).get("service_account") or {}).get("client_email"),
                    "note": "bucket público funciona sem credencial; para bucket privado, uma conta de serviço "
                            "com leitura (Storage Object Viewer)"},
        }

    def connect(self, source: str, cfg: dict) -> dict:
        if source == "kaggle":
            u, k = str(cfg.get("username") or "").strip(), str(cfg.get("key") or "").strip()
            if not re.fullmatch(r"[\w.-]{2,64}", u) or not re.fullmatch(r"[\w-]{16,128}", k):
                raise MarketError("informe o usuário e a chave do Kaggle (os campos username e key do kaggle.json)")
            self._check("o Kaggle", lambda: self.http.get(f"{KAGGLE}/datasets/list", params={"search": "titanic", "page": 1},
                                                           auth=(u, k), timeout=20))
            data: dict = {"username": u, "key": k}
        elif source == "huggingface":
            t = str(cfg.get("token") or "").strip()
            if not re.fullmatch(r"hf_\w{10,120}", t):
                raise MarketError("o token do Hugging Face começa com hf_")
            self._check("o Hugging Face", lambda: self.http.get(f"{HF_API}/whoami-v2",
                                                                 headers={"authorization": f"Bearer {t}"}, timeout=20))
            data = {"token": t}
        elif source == "gcs":
            raw = cfg.get("service_account")
            try:
                sa = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                sa = None
            if not (isinstance(sa, dict) and sa.get("type") == "service_account" and isinstance(sa.get("client_email"), str)
                    and str(sa.get("private_key", "")).startswith("-----BEGIN")):
                raise MarketError("cole o JSON da conta de serviço do Google (type: service_account, com private_key)")
            data = {"service_account": {k: sa[k] for k in ("type", "client_email", "private_key", "project_id") if k in sa}}
            try:
                self._sign(data["service_account"], "teste")
            except Exception:  # noqa: BLE001 — chave privada ilegível
                raise MarketError("a private_key da conta de serviço não é uma chave RSA válida") from None
            self._gtoken = (None, 0.0)
        else:
            raise MarketError("fonte desconhecida", "unknown_source", 404)
        with self._lock:
            s = self._secrets()
            s[source] = data
            self._save(s)
        return self.connections()[source]

    def disconnect(self, source: str) -> dict:
        if source not in SOURCES:
            raise MarketError("fonte desconhecida", "unknown_source", 404)
        with self._lock:
            s = self._secrets()
            s.pop(source, None)
            self._save(s)
        if source == "gcs":
            self._gtoken = (None, 0.0)
        return self.connections()[source]

    def _check(self, what: str, call) -> None:
        """Confere a credencial na hora de cadastrar. Sem rede agora: guarda e o erro aparece na busca."""
        try:
            r = call()
        except httpx.HTTPError:
            return
        if r.status_code in (401, 403):
            raise MarketError(f"{what} recusou a credencial", "bad_credentials")

    def _kaggle_auth(self) -> tuple[str, str]:
        k = self._secrets().get("kaggle")
        if not k:
            raise need("kaggle")
        return k["username"], k["key"]

    def _hf_headers(self) -> dict:
        t = (self._secrets().get("huggingface") or {}).get("token")
        return {"authorization": f"Bearer {t}"} if t else {}

    @staticmethod
    def _sign(sa: dict, payload: str) -> bytes:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding

        key = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
        return key.sign(payload.encode(), padding.PKCS1v15(), hashes.SHA256())

    def _gcs_headers(self) -> dict:
        sa = (self._secrets().get("gcs") or {}).get("service_account")
        if not sa:
            return {}
        tok, exp = self._gtoken
        if not tok or time.time() > exp - 60:
            now = int(time.time())
            seg = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode()) + "." + _b64(json.dumps(
                {"iss": sa["client_email"], "scope": GCS_SCOPE, "aud": GOOGLE_TOKEN, "iat": now, "exp": now + 3600}).encode())
            try:
                r = self.http.post(GOOGLE_TOKEN, data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                                       "assertion": seg + "." + _b64(self._sign(sa, seg))}, timeout=20)
            except httpx.HTTPError as e:
                raise MarketError(f"o Google não respondeu ({type(e).__name__})", "upstream", 502) from None
            if r.status_code != 200:
                raise MarketError("o Google recusou a conta de serviço", "bad_credentials", 502)
            j = r.json()
            tok = j["access_token"]
            self._gtoken = (tok, time.time() + int(j.get("expires_in", 3600)))
        return {"authorization": f"Bearer {tok}"}

    # -------------------------------------------------------------- http
    def _json(self, url: str, what: str, timeout: float = 30, **kw):
        for attempt in range(RETRIES + 1):
            try:
                r = self.http.get(url, timeout=timeout, **kw)
            except httpx.HTTPError as e:
                raise MarketError(f"{what} não respondeu ({type(e).__name__})", "upstream", 502) from None
            if r.status_code != 429 or attempt == RETRIES:
                break
            try:  # limite de chamadas: espera o que a fonte pede (ou 2, 4, 8 s) e tenta de novo
                wait = float(r.headers.get("retry-after") or 2 ** (attempt + 1))
            except ValueError:
                wait = 2 ** (attempt + 1)
            time.sleep(min(wait, 20) * BACKOFF)
        if r.status_code in (401, 403):
            raise MarketError(f"{what} recusou o acesso: credencial inválida, conjunto fechado ou sem permissão",
                              "forbidden", 502)
        if r.status_code == 404:
            raise MarketError(f"não encontrado em {what}", "not_found", 404)
        if r.status_code == 429:
            raise MarketError(f"{what} limitou as chamadas; tente de novo em instantes", "rate_limited", 503)
        if r.status_code >= 400:
            raise MarketError(f"{what} respondeu {r.status_code}: {r.text[:160]}", "upstream", 502)
        try:
            return r.json()
        except ValueError:
            raise MarketError(f"{what} devolveu algo que não é JSON", "upstream", 502) from None

    def _download(self, url: str, dest: Path, what: str, **kw) -> None:
        try:
            with self.http.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(60, read=300), **kw) as r:
                if r.status_code in (401, 403):
                    raise MarketError(f"{what} recusou o download (credencial ou permissão)", "forbidden", 502)
                if r.status_code == 404:
                    raise MarketError(f"arquivo não encontrado em {what}", "not_found", 404)
                if r.status_code >= 400:
                    raise MarketError(f"{what} respondeu {r.status_code} no download", "upstream", 502)
                n = 0
                with dest.open("wb") as fh:
                    for chunk in r.iter_bytes(1 << 20):
                        n += len(chunk)
                        if n > MAX_DOWNLOAD:
                            raise MarketError("arquivo acima de 500 MB: escolha um arquivo menor do conjunto", "too_large", 413)
                        fh.write(chunk)
        except httpx.HTTPError as e:
            raise MarketError(f"o download em {what} falhou ({type(e).__name__})", "upstream", 502) from None

    # ------------------------------------------------------------- busca
    def _hf_search(self, q: str, limit: int, lang: str | None) -> list[dict]:
        params = {"limit": limit, "full": "true", "sort": "downloads", "direction": "-1"}
        if q:
            params["search"] = q
        if lang:
            params["filter"] = f"language:{lang}"
        data = self._json(f"{HF_API}/datasets", "o Hugging Face", params=params, headers=self._hf_headers())
        return [d for d in (data if isinstance(data, list) else []) if isinstance(d, dict) and d.get("id")]

    def search(self, source: str, q: str = "", limit: int = 20, lang: str | None = None) -> list[dict]:
        q, limit = (q or "").strip()[:200], max(1, min(int(limit), 50))
        lang = lang if lang and re.fullmatch(r"[a-z]{2,3}", lang) else None
        if source == "huggingface":
            found = self._hf_search(q, limit, lang)
            words = [w for w in re.split(r"[\s,;]+", q) if len(w) >= 3]
            if len(found) < limit and len(words) > 1:
                # a busca do Hugging Face casa a frase inteira no nome; com várias palavras, busca cada uma
                # (as mais longas primeiro) e ordena por quantas palavras casam e depois por downloads
                hits: dict[str, dict] = {d["id"]: d for d in found}
                for w in sorted(words, key=len, reverse=True)[:3]:
                    for d in self._hf_search(w, limit, lang):
                        hits.setdefault(d["id"], d)
                low = [w.lower() for w in words]

                def score(d):
                    text = (d["id"] + " " + str(d.get("description") or "")).lower()
                    return (-sum(w in text for w in low), -(d.get("downloads") or 0))

                found = sorted(hits.values(), key=score)[:limit]
            return [self._hf_item(d) for d in found]
        if source == "kaggle":
            data = self._json(f"{KAGGLE}/datasets/list", "o Kaggle", params={"search": q, "page": 1, "sortBy": "hottest"},
                              auth=self._kaggle_auth())
            items = data if isinstance(data, list) else (data or {}).get("datasets") or []
            return [self._kaggle_item(d) for d in items[:limit] if isinstance(d, dict) and d.get("ref")]
        if source == "gcs":
            m = GCS_REF.fullmatch(q)
            if not m:
                raise MarketError("no Google Cloud Storage, escreva o caminho do bucket: gs://meu-bucket/pasta")
            bucket, prefix = m.group(1), m.group(2) or ""
            data = self._json(f"{GCS}/b/{bucket}/o", "o Google Cloud Storage",
                              params={"prefix": prefix, "maxResults": 500}, headers=self._gcs_headers())
            lic = self._gcs_license()
            out = []
            for it in (data or {}).get("items") or []:
                name = str(it.get("name") or "")
                if Path(name).suffix.lower() not in SUPPORTED:
                    continue
                out.append({"source": "gcs", "ref": f"gs://{bucket}/{name}", "title": name,
                            "description": it.get("contentType") or "", **lic, "size": None,
                            "size_bytes": int(it.get("size") or 0), "downloads": None, "languages": [], "tasks": [],
                            "gated": False, "url": f"https://console.cloud.google.com/storage/browser/_details/{bucket}/{name}"})
                if len(out) >= limit:
                    break
            return out
        raise MarketError("fonte desconhecida", "unknown_source", 404)

    @staticmethod
    def _hf_item(d: dict) -> dict:
        tags = [t for t in d.get("tags") or [] if isinstance(t, str)]

        def tag(p):
            return [t.split(":", 1)[1] for t in tags if t.startswith(p + ":")]

        card = d.get("cardData") if isinstance(d.get("cardData"), dict) else {}
        lic = (tag("license") or [None])[0] or card.get("license")
        return {"source": "huggingface", "ref": d["id"], "title": d["id"],
                "description": str(d.get("description") or card.get("pretty_name") or "").strip()[:300],
                **license_info(lic), "size": (tag("size_categories") or [None])[0], "size_bytes": None,
                "downloads": d.get("downloads"), "languages": tag("language")[:6], "tasks": tag("task_categories")[:4],
                "gated": bool(d.get("gated")), "url": f"https://huggingface.co/datasets/{d['id']}"}

    @staticmethod
    def _kaggle_item(d: dict) -> dict:
        url = str(d.get("url") or f"/datasets/{d['ref']}")
        return {"source": "kaggle", "ref": d["ref"], "title": d.get("title") or d["ref"],
                "description": str(d.get("subtitle") or "").strip()[:300], **license_info(d.get("licenseName")),
                "size": None, "size_bytes": d.get("totalBytes"), "downloads": d.get("downloadCount"), "languages": [],
                "tasks": [], "gated": False, "url": url if url.startswith("http") else f"https://www.kaggle.com{url}"}

    def _gcs_license(self) -> dict:
        if self._secrets().get("gcs"):
            return {"license": "dados do seu bucket (conta de serviço)", "commercial": True}
        return {"license": "bucket público: confira a licença", "commercial": None}

    # ----------------------------------------------------------- arquivos
    def files(self, source: str, ref: str) -> list[dict]:
        """Partes de um conjunto para escolher antes de importar (Kaggle: arquivos; Hugging Face: configurações)."""
        if source == "kaggle":
            return self._kaggle_files(self._valid(source, ref), self._kaggle_auth())
        if source == "huggingface":
            ref, h = self._valid(source, ref), self._hf_headers()
            seen: list[str] = []
            for s in self._hf_splits(ref, h):
                if s["config"] not in seen:
                    seen.append(s["config"])
            if seen:
                return [{"name": c, "size_bytes": None} for c in seen]
            return self._hf_repo_files(ref, h)  # sem visualizador: os arquivos do repositório
        if source == "gcs":
            self._valid(source, ref)
            return []
        raise MarketError("fonte desconhecida", "unknown_source", 404)

    def _kaggle_files(self, ref: str, auth) -> list[dict]:
        data = self._json(f"{KAGGLE}/datasets/list/{ref}", "o Kaggle", auth=auth)
        items = data.get("datasetFiles") if isinstance(data, dict) else data
        out = []
        for f in items or []:
            if not isinstance(f, dict) or not f.get("name"):
                continue
            try:
                size = int(f.get("totalBytes") or 0)
            except (TypeError, ValueError):
                size = 0
            out.append({"name": f["name"], "size_bytes": size, "supported": Path(f["name"]).suffix.lower() in SUPPORTED})
        return out

    @staticmethod
    def _valid(source: str, ref: str) -> str:
        ref = (ref or "").strip()
        ok = {"huggingface": HF_REF, "kaggle": KAGGLE_REF, "gcs": GCS_REF}.get(source)
        if ok is None:
            raise MarketError("fonte desconhecida", "unknown_source", 404)
        if not ok.fullmatch(ref) or ".." in ref:
            raise MarketError({"huggingface": "identificador inválido (ex.: dono/conjunto)",
                               "kaggle": "identificador inválido (ex.: dono/conjunto)",
                               "gcs": "caminho inválido (ex.: gs://meu-bucket/pasta/dados.csv)"}[source])
        return ref

    # ---------------------------------------------------------- importar
    def fetch(self, source: str, ref: str, work: Path, max_rows: int = DEFAULT_ROWS,
              file: str | None = None) -> tuple[Path, str, dict]:
        """Baixa e amostra. Devolve (arquivo pronto, nome com a extensão certa para ai_data, origem)."""
        ref = self._valid(source, ref)
        max_rows = max(10, min(int(max_rows), MAX_ROWS))
        if source == "huggingface":
            return self._hf_fetch(ref, work, max_rows, file)
        if source == "kaggle":
            return self._kaggle_fetch(ref, work, max_rows, file)
        return self._gcs_fetch(ref, work, max_rows)

    def _hf_splits(self, ref: str, h: dict) -> list[dict]:
        """Partes legíveis pelo visualizador do Hugging Face; [] quando ele não lê o conjunto (script antigo etc.)."""
        try:
            sp = self._json(f"{HF_ROWS}/splits", "o Hugging Face", params={"dataset": ref}, headers=h, timeout=60)
        except MarketError as e:
            if e.code in ("forbidden", "rate_limited"):
                raise
            return []
        return [s for s in sp.get("splits") or [] if isinstance(s, dict) and s.get("config") and s.get("split")]

    def _hf_repo_files(self, ref: str, h: dict) -> list[dict]:
        tree = self._json(f"{HF_API}/datasets/{ref}/tree/main", "o Hugging Face", params={"recursive": "true"},
                          headers=h, timeout=60)
        skip = {"readme.md", "dataset_infos.json", "dataset_info.json", "dataset_dict.json", "state.json"}
        return [{"name": f["path"], "size_bytes": int(f.get("size") or 0), "supported": True}
                for f in (tree if isinstance(tree, list) else []) if isinstance(f, dict) and f.get("type") == "file"
                and Path(f["path"]).suffix.lower() in SUPPORTED and Path(f["path"]).name.lower() not in skip]

    def _hf_file_fetch(self, ref: str, work: Path, max_rows: int, path: str | None, info: dict, h: dict):
        """Plano B sem visualizador: baixa um arquivo .csv/.jsonl/.json/.tsv/.txt do próprio repositório."""
        files = self._hf_repo_files(ref, h)
        if path:
            f = next((x for x in files if x["name"] == path), None)
            if f is None:
                raise MarketError(f"arquivo {path} não existe (ou não tem formato aceito) neste conjunto", "not_found", 404)
        else:
            fits = [x for x in files if x["size_bytes"] <= MAX_DOWNLOAD]
            if not fits:
                raise MarketError("o Hugging Face não tem visualizador para este conjunto e o repositório não tem arquivo "
                                  ".csv, .jsonl, .json, .tsv ou .txt de até 500 MB (ex.: conjunto com script antigo ou "
                                  "só Parquet). Escolha outro conjunto.", "unreadable")
            f = max(fits, key=lambda x: x["size_bytes"])
        if f["size_bytes"] > MAX_DOWNLOAD:
            raise MarketError(f"{f['name']} tem mais de 500 MB", "too_large", 413)
        dl = work / f"baixado{Path(f['name']).suffix.lower()}"
        self._download(f"https://huggingface.co/datasets/{ref}/resolve/main/{quote(f['name'])}", dl, "o Hugging Face",
                       headers=h)
        out, ext, total, n = sample_file(dl, f["name"], max_rows, work)
        origin = {"source": "huggingface", "ref": ref, "url": info["url"], "license": info["license"],
                  "commercial": info["commercial"], "rows_total": total, "rows_imported": n, "part": f["name"]}
        return out, f"{ref}/{Path(f['name']).stem}{ext}", origin

    def _hf_fetch(self, ref: str, work: Path, max_rows: int, config: str | None):
        h = self._hf_headers()
        info = self._hf_item(self._json(f"{HF_API}/datasets/{ref}", "o Hugging Face", headers=h))
        if config and Path(config).suffix.lower() in SUPPORTED:  # escolheu um arquivo do repositório
            return self._hf_file_fetch(ref, work, max_rows, config, info, h)
        splits = self._hf_splits(ref, h)
        if not splits:
            return self._hf_file_fetch(ref, work, max_rows, None, info, h)
        configs = [s["config"] for s in splits]
        cfg = config if config in configs else ("default" if "default" in configs else configs[0])
        names = [s["split"] for s in splits if s["config"] == cfg]
        split = "train" if "train" in names else names[0]

        def rows(offset: int) -> dict:
            return self._json(f"{HF_ROWS}/rows", "o Hugging Face", headers=h, timeout=60,
                              params={"dataset": ref, "config": cfg, "split": split, "offset": offset, "length": PAGE})

        try:
            first = rows(0)
        except MarketError as e:
            if e.code in ("forbidden", "rate_limited"):
                raise
            return self._hf_file_fetch(ref, work, max_rows, None, info, h)  # visualizador falhou: plano B
        total = int(first.get("num_rows_total") or len(first.get("rows") or []))
        want = min(max_rows, total)
        pages = max(1, math.ceil(want / PAGE))
        if total <= want or pages == 1:
            offsets = [i * PAGE for i in range(pages)]
        else:  # páginas espalhadas pelo conjunto inteiro, não só o começo
            offsets = [int(i * (total - PAGE) / (pages - 1)) for i in range(pages)]
        seen, picked = set(), []
        for off in offsets:
            page = first if off == 0 else rows(off)
            for r in page.get("rows") or []:
                idx = r.get("row_idx")
                if idx in seen or not isinstance(r.get("row"), dict):
                    continue
                seen.add(idx)
                picked.append(r["row"])
                if len(picked) >= want:
                    break
            if len(picked) >= want:
                break
        if not picked:
            raise MarketError("o conjunto veio vazio", "empty")
        out = work / "pronto.jsonl"
        _write_jsonl(out, picked)
        origin = {"source": "huggingface", "ref": ref, "url": info["url"], "license": info["license"],
                  "commercial": info["commercial"], "rows_total": total, "rows_imported": len(picked),
                  "part": f"{cfg}/{split}"}
        return out, f"{ref}.jsonl", origin

    def _kaggle_license(self, ref: str, auth) -> dict:
        lic = None
        try:
            d = self._json(f"{KAGGLE}/datasets/view/{ref}", "o Kaggle", auth=auth)
            lic = d.get("licenseName") or ((d.get("licenses") or [{}])[0] or {}).get("name")
        except MarketError:
            pass
        if not lic:  # sem a rota de detalhe: procura o próprio conjunto na busca
            try:
                items = self._json(f"{KAGGLE}/datasets/list", "o Kaggle", auth=auth,
                                   params={"search": ref.split("/", 1)[1], "page": 1})
                items = items if isinstance(items, list) else []
                lic = next((x.get("licenseName") for x in items if str(x.get("ref", "")).lower() == ref.lower()), None)
            except MarketError:
                pass
        return license_info(lic)

    def _kaggle_fetch(self, ref: str, work: Path, max_rows: int, file: str | None):
        auth = self._kaggle_auth()
        files = self._kaggle_files(ref, auth)
        ok = [f for f in files if f["supported"]]
        if file:
            f = next((x for x in files if x["name"] == file), None)
            if f is None:
                raise MarketError(f"arquivo {file} não existe neste conjunto", "not_found", 404)
            if not f["supported"]:
                raise MarketError(f"formato não aceito: {file} (use {', '.join(SUPPORTED)})", "bad_format")
        else:
            fits = [x for x in ok if x["size_bytes"] <= MAX_DOWNLOAD]
            if not ok:
                raise MarketError("o conjunto não tem arquivo em formato aceito (.csv, .jsonl, .json, .tsv, .txt, .md)",
                                  "bad_format")
            if not fits:
                raise MarketError("todos os arquivos passam de 500 MB: este conjunto é grande demais", "too_large", 413)
            f = max(fits, key=lambda x: x["size_bytes"])
        if f["size_bytes"] > MAX_DOWNLOAD:
            raise MarketError(f"{f['name']} tem mais de 500 MB", "too_large", 413)
        lic = self._kaggle_license(ref, auth)
        dl = work / "baixado.bin"
        self._download(f"{KAGGLE}/datasets/download/{ref}/{quote(f['name'])}", dl, "o Kaggle", auth=auth)
        src, name = (_unzip(dl, f["name"], work) if zipfile.is_zipfile(dl) else (dl, f["name"]))
        out, ext, total, n = sample_file(src, name, max_rows, work)
        origin = {"source": "kaggle", "ref": ref, "url": f"https://www.kaggle.com/datasets/{ref}", **lic,
                  "rows_total": total, "rows_imported": n, "part": name}
        return out, f"{ref}/{Path(name).stem}{ext}", origin

    def _gcs_fetch(self, ref: str, work: Path, max_rows: int):
        bucket, name = GCS_REF.fullmatch(ref).groups()
        if not name or Path(name).suffix.lower() not in SUPPORTED:
            raise MarketError(f"escolha um arquivo .csv, .jsonl, .json, .tsv, .txt ou .md (recebi {ref})", "bad_format")
        dl = work / f"baixado{Path(name).suffix.lower()}"
        self._download(f"{GCS}/b/{bucket}/o/{quote(name, safe='')}", dl, "o Google Cloud Storage",
                       params={"alt": "media"}, headers=self._gcs_headers())
        out, ext, total, n = sample_file(dl, name, max_rows, work)
        origin = {"source": "gcs", "ref": f"gs://{bucket}/{name}",
                  "url": f"https://console.cloud.google.com/storage/browser/_details/{bucket}/{name}",
                  **self._gcs_license(), "rows_total": total, "rows_imported": n, "part": name}
        return out, f"{bucket}/{Path(name).stem}{ext}", origin

    # ------------------------------------------------- importações em fundo
    def _imports_file(self, hub, root: str) -> Path:
        return hub.dir(root) / "imports.json"

    def imports(self, hub, root: str) -> list[dict]:
        try:
            jobs = json.loads(self._imports_file(hub, root).read_text())
        except (OSError, ValueError):
            return []
        for j in jobs:  # o servidor reiniciou no meio: a importação não volta sozinha
            if j.get("state") in RUNNING_STATES and j.get("id") not in self._running:
                j.update(state="erro", message="interrompida (o servidor reiniciou); importe de novo")
        return jobs[::-1]

    def _put(self, hub, root: str, job: dict) -> None:
        with self._lock:
            f = self._imports_file(hub, root)
            try:
                jobs = json.loads(f.read_text())
            except (OSError, ValueError):
                jobs = []
            jobs = [j for j in jobs if j.get("id") != job["id"]] + [dict(job)]
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(jobs[-30:], ensure_ascii=False))
            tmp.replace(f)

    def start_import(self, hub, datasets, root: str, *, source: str, ref: str, weight: float = 1.0,
                     max_rows: int = DEFAULT_ROWS, file: str | None = None, actor: str = "?", audit=None,
                     wait: bool = False) -> dict:
        ref = self._valid(source, ref)
        if not 0 < weight <= 10:
            raise MarketError("peso entre 0 e 10")
        if source == "kaggle":
            self._kaggle_auth()  # falha já, não depois de enfileirar
        job = {"id": "im_" + secrets.token_hex(5), "source": source, "ref": ref, "file": file, "weight": weight,
               "max_rows": max(10, min(int(max_rows), MAX_ROWS)), "state": "na fila", "message": "", "dataset_id": None,
               "license": None, "commercial": None, "by": actor, "started_at": time.time(), "finished_at": None}
        self._running.add(job["id"])
        self._put(hub, root, job)

        def step(**kw):
            job.update(kw)
            self._put(hub, root, job)

        def run():
            work = Path(tempfile.mkdtemp(prefix="import-", dir=hub.dir(root)))
            try:
                step(state="baixando", message=f"baixando de {SOURCES[source]}")
                path, fname, origin = self.fetch(source, ref, work, job["max_rows"], file)
                step(state="convertendo", message="lendo e convertendo", license=origin["license"],
                     commercial=origin["commercial"])
                meta = datasets.add(root, path, fname, weight, origin)
                got = f"{meta['pairs']} pares e {meta['chunks']} trechos"
                if origin.get("rows_total"):
                    got += f" de {origin['rows_imported']} linhas sorteadas entre {origin['rows_total']}"
                step(state="pronto", dataset_id=meta["id"], message=got)
                if audit:
                    audit(actor, "ai_dataset_imported", root, {"source": source, "ref": ref, "id": meta["id"],
                                                               "sha256": meta["sha256"], "license": origin["license"]})
            except MarketError as e:
                step(state="erro", message=str(e))
            except ValueError as e:  # ai_data: arquivo sem registro aproveitável
                step(state="erro", message=str(e)[:300])
            except Exception as e:  # noqa: BLE001 — a importação para, o servidor segue
                step(state="erro", message=f"{type(e).__name__}: {str(e)[:200]}")
            finally:
                shutil.rmtree(work, ignore_errors=True)
                self._running.discard(job["id"])
                step(finished_at=time.time())

        if wait:
            run()
        else:
            threading.Thread(target=run, daemon=True, name=f"import-{job['id']}").start()
        return dict(job)
