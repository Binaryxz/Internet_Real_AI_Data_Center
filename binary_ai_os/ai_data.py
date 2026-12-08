"""Dados de treino de uma IA: arquivos em massa, cada um com um peso.

Formatos aceitos (até 500 MB por arquivo):
- .jsonl / .json: {"prompt","response"} (ou question/answer, input/output, pergunta/resposta),
  {"messages":[…]} no formato de chat, ou {"text"} solto;
- .csv / .tsv: colunas de pergunta e resposta (mesmos nomes) ou uma coluna de texto;
- .txt / .md: texto corrido, dividido em trechos.

Pares viram exemplos de treino direto. Texto vira trecho de conhecimento: na Forja, o professor
escreve perguntas que o trecho responde e responde com base nele. O peso multiplica a presença
do arquivo no conjunto (2 = conta em dobro, 0,5 = metade).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import re
import secrets
import time
from pathlib import Path

MAX_FILE = 500 * 1024 * 1024
CHUNK = 1200
Q_KEYS = ("prompt", "question", "input", "pergunta", "instruction", "query", "user")
A_KEYS = ("response", "answer", "output", "resposta", "completion", "assistant")
T_KEYS = ("text", "texto", "content", "conteudo", "conteúdo", "body")
FORMATS = {".jsonl": "jsonl", ".json": "json", ".csv": "csv", ".tsv": "tsv", ".txt": "text", ".md": "text"}
ORIGIN_KEYS = ("source", "ref", "url", "license", "commercial", "part", "rows_total", "rows_imported")
UPLOAD_ORIGIN = {"source": "upload", "ref": None, "url": None, "license": "dados do dono", "commercial": True}


def _pick(row: dict, keys) -> str:
    low = {str(k).lower(): v for k, v in row.items()}
    for k in keys:
        v = low.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _chunks(text: str) -> list[str]:
    text = re.sub(r"\r\n?", "\n", text)
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    out, cur = [], ""
    for p in paras:
        while len(p) > CHUNK * 2:  # parágrafo enorme: corta em frases
            cut = p.rfind(". ", 0, CHUNK) + 1 or CHUNK
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        if len(cur) + len(p) > CHUNK and cur:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return [c for c in out if len(c) >= 40]


USER_ROLES = ("user", "human", "usuario", "usuário", "prompter")
BOT_ROLES = ("assistant", "gpt", "bot", "model", "assistente")


def _conversation(msgs: list) -> dict | None:
    """Chat no formato OpenAI ({"role","content"}) ou ShareGPT ({"from","value"})."""
    msgs = [m for m in msgs if isinstance(m, dict)]

    def role(m):
        return str(m.get("role") or m.get("from") or "").lower()

    def text(m):
        v = m.get("content", m.get("value"))
        return v.strip() if isinstance(v, str) else ""

    u = next((text(m) for m in msgs if role(m) in USER_ROLES and text(m)), "")
    a = next((text(m) for m in reversed(msgs) if role(m) in BOT_ROLES and text(m)), "")
    return {"prompt": u, "response": a} if u else None


def _record(row) -> dict | None:
    if isinstance(row, str):
        return {"text": row} if row.strip() else None
    if not isinstance(row, dict):
        return None
    for key in ("messages", "conversations", "conversation", "dialog"):
        if isinstance(row.get(key), list) and (r := _conversation(row[key])):
            return r
    low = {str(k).lower(): v for k, v in row.items()}
    ins, inp = low.get("instruction"), low.get("input")
    if isinstance(ins, str) and ins.strip():  # Alpaca: a instrução e a entrada formam o pedido
        q = ins.strip() + (f"\n\n{inp.strip()}" if isinstance(inp, str) and inp.strip() else "")
        return {"prompt": q, "response": _pick(row, A_KEYS)}
    q, a = _pick(row, Q_KEYS), _pick(row, A_KEYS)
    if q:
        return {"prompt": q, "response": a}
    t = _pick(row, T_KEYS)
    if t:
        return {"text": t}
    # tabela sem colunas conhecidas (ex.: CSV do Kaggle): a linha vira registro "coluna: valor"
    cells = [f"{k}: {str(v).strip()}" for k, v in row.items()
             if k is not None and isinstance(v, (str, int, float, bool)) and str(v).strip()]
    return {"row": "; ".join(cells)[:CHUNK]} if cells else None


def _table_chunks(lines: list[str]) -> list[str]:
    """Linhas de tabela agrupadas em trechos de conhecimento: o professor da Forja pergunta e responde sobre eles."""
    head = "Registros de uma tabela de dados (uma linha por registro, no formato coluna: valor)."
    out, cur = [], []
    for ln in lines:
        if cur and sum(len(x) + 1 for x in cur) + len(ln) > CHUNK:
            out.append(head + "\n" + "\n".join(cur))
            cur = []
        cur.append(ln)
    if cur:
        out.append(head + "\n" + "\n".join(cur))
    return out


def parse(path: Path, fmt: str) -> list[dict]:
    """Registros normalizados: {"prompt","response"} ou {"text"} (trechos de até ~1200 caracteres)."""
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig", errors="replace")
    rows: list = []
    if fmt == "jsonl":
        for line in text.splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    elif fmt == "json":
        data = json.loads(text)
        rows = data if isinstance(data, list) else data.get("data") or data.get("examples") or [data]
    elif fmt in ("csv", "tsv"):
        rows = list(csv.DictReader(io.StringIO(text), delimiter="\t" if fmt == "tsv" else ","))
    else:
        return [{"text": c} for c in _chunks(text)]
    out, table = [], []
    for r in rows:
        rec = _record(r)
        if rec is None:
            continue
        if "row" in rec:
            table.append(rec["row"])
        elif "text" in rec and len(rec["text"]) > CHUNK * 1.5:
            out.extend({"text": c} for c in _chunks(rec["text"]))
        else:
            out.append(rec)
    out.extend({"text": c} for c in _table_chunks(table))
    return out


class Datasets:
    def __init__(self, hub):
        self.hub = hub

    def dir(self, root: str) -> Path:
        d = self.hub.dir(root) / "datasets"
        d.mkdir(exist_ok=True)
        return d

    def add(self, root: str, tmp: Path, filename: str, weight: float, origin: dict | None = None) -> dict:
        """origin: de onde veio (catálogo): source, ref, url, license, commercial. Sem origin = enviado pelo dono."""
        ext = Path(filename).suffix.lower()
        fmt = FORMATS.get(ext)
        if fmt is None:
            raise ValueError(f"formato não suportado ({ext or 'sem extensão'}): use {', '.join(sorted(FORMATS))}")
        try:
            recs = parse(tmp, fmt)
        except (ValueError, csv.Error) as e:
            raise ValueError(f"não consegui ler o arquivo: {str(e)[:200]}") from None
        if not recs:
            raise ValueError("nenhum registro aproveitável no arquivo")
        did = "ds_" + secrets.token_hex(5)
        sha = hashlib.sha256(tmp.read_bytes()).hexdigest()
        (self.dir(root) / f"{did}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n")
        meta = {"id": did, "name": filename[:120], "format": fmt, "bytes": tmp.stat().st_size, "sha256": sha,
                "pairs": sum(1 for r in recs if "prompt" in r), "chunks": sum(1 for r in recs if "text" in r),
                "answered": sum(1 for r in recs if r.get("response")), "weight": weight, "enabled": True,
                "created_at": time.time(), **UPLOAD_ORIGIN}
        if origin:
            meta.update({k: origin.get(k) for k in ORIGIN_KEYS})
        c = self.hub.cfg(root)
        c["datasets"].append(meta)
        self.hub.save_cfg(root, c)
        return meta

    def update(self, root: str, did: str, weight: float | None, enabled: bool | None) -> dict:
        c = self.hub.cfg(root)
        for d in c["datasets"]:
            if d["id"] == did:
                if weight is not None:
                    d["weight"] = weight
                if enabled is not None:
                    d["enabled"] = enabled
                self.hub.save_cfg(root, c)
                return d
        raise KeyError(did)

    def remove(self, root: str, did: str) -> None:
        c = self.hub.cfg(root)
        if not any(d["id"] == did for d in c["datasets"]):
            raise KeyError(did)
        c["datasets"] = [d for d in c["datasets"] if d["id"] != did]
        self.hub.save_cfg(root, c)
        (self.dir(root) / f"{did}.jsonl").unlink(missing_ok=True)

    def sample(self, root: str, max_pairs: int = 1500, max_chunks: int = 80, seed: int = 7) -> dict:
        """Conjunto ponderado para a Forja: o peso multiplica a fatia de cada arquivo (com repetição se > 1)."""
        rnd = random.Random(seed)
        pairs, chunks = [], []
        for d in self.hub.cfg(root)["datasets"]:
            if not d.get("enabled", True) or d.get("weight", 1) <= 0:
                continue
            f = self.dir(root) / f"{d['id']}.jsonl"
            if not f.exists():
                continue
            recs = [json.loads(x) for x in f.read_text().splitlines() if x]
            for kind, bucket in (("prompt", pairs), ("text", chunks)):
                items = [r for r in recs if kind in r]
                if not items:
                    continue
                want = len(items) * float(d["weight"])
                take = int(want) + (1 if rnd.random() < want - int(want) else 0)
                picked = rnd.sample(items, min(take, len(items)))
                while len(picked) < take:  # peso > 1: repete (o exemplo conta mais no treino)
                    picked.append(rnd.choice(items))
                bucket.extend({**r, "source": d["id"]} for r in picked)

        def cap(xs, n):
            return rnd.sample(xs, n) if len(xs) > n else xs

        return {"examples": cap(pairs, max_pairs), "documents": cap(chunks, max_chunks)}

    def manifest(self, root: str) -> list[dict]:
        """De onde vêm os dados em uso (vai com o modelo para o Abliterated: origem, licença, peso)."""
        return [{"name": d["name"], "weight": d["weight"], "sha256": d.get("sha256"),
                 **{k: d.get(k, UPLOAD_ORIGIN.get(k)) for k in ("source", "ref", "url", "license", "commercial")}}
                for d in self.hub.cfg(root)["datasets"] if d.get("enabled", True) and d.get("weight", 1) > 0]

    def summary(self, root: str) -> dict:
        ds = [d for d in self.hub.cfg(root)["datasets"] if d.get("enabled", True)]
        return {"files": len(ds), "pairs": sum(d["pairs"] for d in ds), "chunks": sum(d["chunks"] for d in ds),
                "weighted_pairs": round(sum(d["pairs"] * d["weight"] for d in ds)),
                "weighted_chunks": round(sum(d["chunks"] * d["weight"] for d in ds))}
