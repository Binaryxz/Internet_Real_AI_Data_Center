"""Provas de mercado: os mesmos testes públicos usados para medir outras IAs, rodados na IA do usuário.

Como funciona:
- Escolhe as provas pelo foco da tarefa (MMLU-Pro na área da IA; GPQA Diamond em ciência, saúde e
  engenharia; Exame da OAB no jurídico).
- Sorteia as perguntas uma vez por IA e guarda: refazer usa as mesmas perguntas, então a diferença entre
  rodadas é da IA, não do sorteio ("novo sorteio" troca as perguntas).
- Faz as mesmas perguntas, com a mesma correção, à IA (pelo caminho que ela responde de verdade) e aos
  modelos de referência do motor. Assim a comparação é com a mesma régua.
- A nota de mercado da Artificial Analysis entra na tela só quando ela publica aquela prova (ex.: GPQA Diamond).
- Roda sozinha quando uma versão vai ao ar (dá para desligar com BAIOS_BENCH_AUTO=0) e pelo botão "Refazer".
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import secrets
import threading
import time
from pathlib import Path

from .ai_market import HF_ROWS, Market, MarketError

LETTERS = "ABCDEFGHIJ"
DEFAULT_N, MAX_N = 30, 100
MAX_REFS = 3
MAX_TOKENS = 768
PAGE = 100  # linhas por chamada ao leitor do Hugging Face
MAX_TABLE = 30000  # MMLU-Pro tem 12 mil; acima disso não baixamos inteiro
HF_WAIT = 1.0  # testes zeram
HF_TRIES = 4  # o filtro do Hugging Face falha (500/504) até o índice esquentar; depois responde rápido
RUNNING_STATES = ("na fila", "baixando perguntas", "rodando")
KEEP_RUNS = 20

# rótulo do domínio (o mesmo do comparativo da tela) → categorias do MMLU-Pro
DOMAIN_CATS = {
    "Jurídico": ["law"],
    "Finanças": ["business", "economics"],
    "Economia": ["economics"],
    "Saúde": ["health", "biology"],
    "Engenharia": ["engineering", "computer science"],
    "Estratégia": ["business", "psychology"],
}
DOMAINS = [  # mesma ordem e mesmas regras do comparativo (ui/ia.js)
    ("Finanças", r"finan|banc|cont[aá]bil|fiscal|imposto|investim|cr[eé]dito|pagament|cobran|fatur|or[çc]ament"),
    ("Jurídico", r"jur[ií]dic|\blegal\b|contrat|\blei\b|processo|advog|complianc|regulat|tribut"),
    ("Saúde", r"sa[uú]de|m[eé]dic|cl[ií]nic|paciente|hospital|diagn[oó]st|farmac|enfermag"),
    ("Engenharia", r"engenh|c[oó]digo|software|program|devops|sensor|\biot\b|hardware|arduino|raspberry|rob[oó]|\bapi\b|servidor"),
    ("Economia", r"economi|macro|\bpib\b|infla[çc]|commodit"),
    ("Estratégia", r"estrat[eé]g|opera[çc]|gest[aã]o|neg[oó]ci|planejament|produtiv|marketing|vendas|atend"),
]

SUITES = {
    "mmlu_pro": {
        "name": "MMLU-Pro", "ref": "TIGER-Lab/MMLU-Pro", "config": "default", "split": "test", "license": "MIT",
        "lang": "inglês", "aa_key": "mmlu_pro",
        "about": "conhecimento e raciocínio de nível universitário; múltipla escolha com até 10 alternativas",
    },
    "gpqa_diamond": {
        "name": "GPQA Diamond", "ref": "Idavidrein/gpqa", "config": "gpqa_diamond", "split": "train",
        "license": "CC-BY-4.0", "lang": "inglês", "aa_key": "gpqa_diamond", "gated": True,
        "about": "perguntas de doutorado em biologia, física e química, feitas para não se achar no Google",
    },
    "oab": {
        "name": "Exame da OAB", "ref": "eduagarcia/oab_exams", "config": "default", "split": "train",
        "license": "veja o cartão do conjunto", "lang": "português", "aa_key": None,
        "about": "questões reais da 1ª fase do Exame de Ordem (2010 em diante), sem as anuladas",
    },
}


def domain_of(text: str) -> str | None:
    t = (text or "").lower()
    for label, rx in DOMAINS:
        if re.search(rx, t):
            return label
    return None


def suites_for(domain: str | None) -> list[str]:
    out = ["mmlu_pro"]
    if domain in (None, "Saúde", "Engenharia"):
        out.append("gpqa_diamond")
    if domain == "Jurídico":
        out.append("oab")
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de 95% da taxa de acerto (Wilson): com poucas perguntas a margem é larga, e mostramos isso."""
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(100 * max(0.0, c - m), 1), round(100 * min(1.0, c + m), 1)


_ANS = [  # a letra é maiúscula de propósito: "a resposta é a letra C" não pode virar "A"
    re.compile(r"(?i:resposta)(?:\s+(?i:correta|final))?\s*(?:(?i:é|e)\s+)?:?\s*(?:(?i:a\s+)?(?i:letra|alternativa)\s*)?\(?\**([A-J])\b"),
    re.compile(r"(?i:answer)(?:\s+(?i:is))?\s*:?\s*\(?\**([A-J])\b"),
    re.compile(r"(?i:alternativa|letra|op[çc][aã]o)\s*\(?([A-J])\b"),
    re.compile(r"^\s*\(?\**([A-J])\**[\).:]?\s*$", re.M),
    re.compile(r"^\s*\(?([A-J])[\).:]\s", re.M),
]


def parse_letter(text: str, k: int) -> str | None:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    valid = LETTERS[:k]
    for rx in _ANS:
        found = [m for m in rx.findall(text) if m in valid]
        if found:
            return found[-1]  # a última conclusão vale (o modelo pode pensar em voz alta antes)
    return None


def prompt_of(q: dict) -> str:
    opts = "\n".join(f"{LETTERS[i]}) {o}" for i, o in enumerate(q["options"]))
    return ("Questão de múltipla escolha. Escolha a alternativa correta e termine com a linha "
            f"'Resposta: X', onde X é a letra.\n\n{q['question']}\n\n{opts}")


# ------------------------------------------------------------- perguntas
def _mmlu(row: dict) -> dict | None:
    opts = [o for o in row.get("options") or [] if str(o).strip()]
    if not opts or row.get("answer") not in LETTERS[:len(opts)]:
        return None
    return {"id": f"mmlu-{row.get('question_id')}", "question": row["question"], "options": opts[:10],
            "answer": row["answer"], "category": row.get("category")}


def _oab(row: dict) -> dict | None:
    if row.get("nullified"):
        return None
    ch = row.get("choices") or {}
    texts, labels = ch.get("text") or [], ch.get("label") or []
    key = row.get("answerKey")
    if not texts or key not in labels:
        return None
    return {"id": f"oab-{row.get('id')}", "question": row["question"], "options": texts,
            "answer": LETTERS[labels.index(key)], "category": row.get("question_type")}


def _gpqa(row: dict, rng: random.Random) -> dict | None:
    right = (row.get("Correct Answer") or "").strip()
    wrong = [(row.get(f"Incorrect Answer {i}") or "").strip() for i in (1, 2, 3)]
    if not right or not all(wrong):
        return None
    opts = [right, *wrong]
    rng.shuffle(opts)  # posição da certa sorteada (fixa por IA, porque o sorteio é guardado)
    return {"id": f"gpqa-{row.get('Record ID') or hashlib.sha1(row['Question'].encode()).hexdigest()[:10]}",
            "question": row["Question"].strip(), "options": opts, "answer": LETTERS[opts.index(right)],
            "category": row.get("High-level domain")}


class Bench:
    def __init__(self, hub, market: Market, live=None, audit=None, env=None):
        self.hub, self.market, self.live, self.audit = hub, market, live, audit
        self.env = env if env is not None else hub.env
        self._lock = threading.RLock()
        self._gate = threading.Semaphore(1)  # uma rodada por vez no servidor: o motor é compartilhado
        self._running: set[str] = set()
        self._tables_lock = threading.Lock()
        self.cache_dir = hub.root_dir.parent / "bench_cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ arquivos
    def _runs_file(self, root: str) -> Path:
        return self.hub.dir(root) / "bench_runs.json"

    def _qfile(self, root: str, suite: str) -> Path:
        return self.hub.dir(root) / f"bench_q_{suite}.json"

    def runs(self, root: str) -> list[dict]:
        try:
            runs = json.loads(self._runs_file(root).read_text())
        except (OSError, ValueError):
            return []
        for r in runs:  # rodada interrompida por reinício do servidor
            if r["state"] in RUNNING_STATES and r["id"] not in self._running:
                r.update(state="erro", message="interrompida (o servidor reiniciou); refaça")
        return runs

    def _put(self, root: str, run: dict) -> None:
        with self._lock:
            runs = [r for r in self.runs(root) if r["id"] != run["id"]]
            runs.insert(0, run)
            f = self._runs_file(root)
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(runs[:KEEP_RUNS], ensure_ascii=False))
            tmp.replace(f)

    # ------------------------------------------------------------ catálogo
    def motor_models(self) -> list[str]:
        url = (self.env.get("BAIOS_OLLAMA_URL") or "").rstrip("/")
        if not url:
            return []
        try:
            r = self.hub.http.get(f"{url}/v1/models", timeout=10)
            return sorted(m["id"] for m in r.json().get("data", []) if m.get("id"))
        except Exception:  # noqa: BLE001 — motor fora: sem referências
            return []

    def default_refs(self, models: list[str]) -> list[str]:
        want = [m.strip() for m in (self.env.get("BAIOS_BENCH_REFS") or self.env.get("BAIOS_CHAT_MODEL", "binary-qa-9b")).split(",")]
        return [m for m in want if m in models][:MAX_REFS]

    def info(self, root: str) -> dict:
        chain = self.hub.chain(root)
        dom = domain_of(" ".join(filter(None, [chain[-1].idea.text, chain[0].title])))
        models = self.motor_models()
        return {"domain": dom, "default_suites": suites_for(dom), "categories": DOMAIN_CATS.get(dom),
                "suites": [{"id": k, **{x: s[x] for x in ("name", "ref", "license", "lang", "about", "aa_key")},
                            "url": f"https://huggingface.co/datasets/{s['ref']}", "gated": bool(s.get("gated"))}
                           for k, s in SUITES.items()],
                "models": models, "default_refs": self.default_refs(models), "runs": self.runs(root),
                "auto": self.env.get("BAIOS_BENCH_AUTO", "1") != "0"}

    # ------------------------------------------------------------ perguntas
    def _rows(self, s: dict, offset: int, length: int) -> dict:
        params = {"dataset": s["ref"], "config": s["config"], "split": s["split"], "offset": offset, "length": length}
        for attempt in range(HF_TRIES):
            try:
                return self.market._json(f"{HF_ROWS}/rows", "o Hugging Face", timeout=60, params=params,
                                         headers=self.market._hf_headers())
            except MarketError as e:
                if e.code != "upstream" or attempt == HF_TRIES - 1:
                    raise
                time.sleep(3 * (attempt + 1) * HF_WAIT)
        raise AssertionError("inalcançável")

    def table(self, suite: str, progress=None) -> list[dict]:
        """O conjunto inteiro, baixado uma vez e guardado no servidor (vale para todas as IAs).

        O leitor de linhas do Hugging Face é rápido e estável; o filtro dele não (monta índice, dá 500/504).
        Com a tabela local, sortear e recortar por área não dependem mais do Hugging Face.
        """
        s = SUITES[suite]
        f = self.cache_dir / f"{suite}.json"
        with self._tables_lock:
            try:
                return json.loads(f.read_text())["rows"]
            except (OSError, ValueError, KeyError):
                pass
            first = self._rows(s, 0, PAGE)
            total = int(first.get("num_rows_total") or 0)
            if total == 0:
                raise MarketError(f"{s['name']}: nenhuma pergunta encontrada", "not_found", 404)
            if total > MAX_TABLE:
                raise MarketError(f"{s['name']}: conjunto grande demais ({total} linhas)", "too_big", 422)
            rows = [r["row"] for r in first.get("rows", [])]
            for off in range(PAGE, total, PAGE):
                if progress:
                    progress(f"baixando {s['name']} uma vez só ({off} de {total} questões)")
                rows += [r["row"] for r in self._rows(s, off, PAGE).get("rows", [])]
                time.sleep(0.15 * HF_WAIT)  # educado com o Hugging Face
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps({"suite": suite, "ref": s["ref"], "total": total, "fetched_at": time.time(),
                                       "rows": rows}, ensure_ascii=False))
            tmp.replace(f)
            return rows

    def questions(self, root: str, suite: str, n: int, domain: str | None, resample: bool = False,
                  progress=None) -> list[dict]:
        """Perguntas sorteadas para esta IA (guardadas: refazer usa as mesmas)."""
        f = self._qfile(root, suite)
        cats = DOMAIN_CATS.get(domain) if suite == "mmlu_pro" else None
        if not resample:
            try:
                saved = json.loads(f.read_text())
                if len(saved["items"]) >= n and saved.get("subset") == cats:
                    return saved["items"][:n]
            except (OSError, ValueError, KeyError):
                pass
        seed = int(hashlib.sha256(f"{root}:{suite}:{time.time() if resample else 0}".encode()).hexdigest()[:12], 16)
        rng = random.Random(seed)
        rows = self.table(suite, progress)
        if cats:
            rows = [r for r in rows if r.get("category") in cats]
        conv = {"mmlu_pro": _mmlu, "oab": _oab, "gpqa_diamond": lambda r: _gpqa(r, rng)}[suite]
        items, seen = [], set()
        for row in rng.sample(rows, len(rows)):
            q = conv(row)
            if q and q["id"] not in seen:
                seen.add(q["id"])
                items.append(q)
                if len(items) >= n:
                    break
        if not items:
            raise MarketError(f"{SUITES[suite]['name']}: nenhuma pergunta aproveitável", "not_found", 404)
        f.write_text(json.dumps({"suite": suite, "subset": cats, "total": len(rows), "seed": seed, "items": items},
                                ensure_ascii=False))
        return items

    # ------------------------------------------------------------ respostas
    def _ask_ia(self, root: str, prompt: str) -> tuple[str, str]:
        out = self.hub.reply(root, [{"role": "user", "content": prompt}], max_tokens=MAX_TOKENS,
                             use_tools=False, use_app=False)
        return out["content"], out.get("via") or "?"

    def _ask_ref(self, model: str, prompt: str) -> str:
        return self.hub._motor_chat(model, [{"role": "user", "content": prompt}], MAX_TOKENS)

    # ------------------------------------------------------------ rodada
    def start(self, root: str, *, suites: list[str] | None = None, n: int = DEFAULT_N, refs: list[str] | None = None,
              resample: bool = False, actor: str = "?", trigger: str = "manual", pipeline: str | None = None,
              wait: bool = False) -> dict:
        if any(r["state"] in RUNNING_STATES for r in self.runs(root)):
            raise MarketError("já há uma rodada de provas desta IA em andamento", "busy", 409)
        info = self.info(root)
        suites = [s for s in (suites or info["default_suites"]) if s in SUITES]
        if not suites:
            raise MarketError("escolha ao menos uma prova", "bad_request", 422)
        models = info["models"]
        refs = info["default_refs"] if refs is None else [m for m in refs if m in models]
        refs = list(dict.fromkeys(refs))[:MAX_REFS]
        n = max(5, min(int(n), MAX_N))
        chain = self.hub.chain(root)
        live = self.hub.live_pipeline(root)
        pid = pipeline or (live.id if live else chain[-1].id)
        version = next((i + 1 for i, p in enumerate(chain) if p.id == pid), len(chain))
        run = {"id": "bn_" + secrets.token_hex(5), "state": "na fila", "message": "", "trigger": trigger, "by": actor,
               "pipeline": pid, "version": version, "domain": info["domain"], "n": n, "refs": refs,
               "resample": resample, "progress": {"done": 0, "total": 0}, "suites": [],
               "started_at": time.time(), "finished_at": None}
        self._running.add(run["id"])
        self._put(root, run)
        snapshot = dict(run)  # a linha de execução muda a rodada; quem pediu recebe o estado inicial
        if wait:
            self._run(root, run, suites, resample)
        else:
            threading.Thread(target=self._run, args=(root, run, suites, resample), daemon=True,
                             name=f"bench-{run['id']}").start()
        return snapshot

    def _say(self, pid: str, text: str) -> None:
        if self.live:
            try:
                self.live(pid, text)
            except Exception:  # noqa: BLE001 — aviso no chat é opcional
                pass

    def _run(self, root: str, run: dict, suites: list[str], resample: bool) -> None:
        def step(**kw):
            run.update(kw)
            self._put(root, run)

        try:
            with self._gate:
                step(state="baixando perguntas", message="sorteando as perguntas no Hugging Face")
                plan, skipped = [], []
                for sid in suites:
                    try:
                        plan.append((sid, self.questions(root, sid, run["n"], run["domain"], resample,
                                                         progress=lambda m: step(message=m))))
                    except MarketError as e:
                        why = str(e)
                        if SUITES[sid].get("gated") and e.code in ("forbidden", "not_found"):
                            why = ("conjunto fechado: conecte um token do Hugging Face (Conexões, admin) de uma conta "
                                   "que aceitou os termos do GPQA")
                        skipped.append({"id": sid, "name": SUITES[sid]["name"], "reason": why})
                if not plan:
                    step(state="erro", message="; ".join(f"{s['name']}: {s['reason']}" for s in skipped))
                    return
                who = [("ia", None), *[("ref", m) for m in run["refs"]]]
                total = sum(len(q) for _, q in plan) * len(who)
                step(state="rodando", message="perguntando à IA e aos modelos de referência",
                     progress={"done": 0, "total": total}, skipped=skipped)
                self._say(run["pipeline"], f"Provas de mercado: rodando {', '.join(SUITES[s]['name'] for s, _ in plan)} "
                                           f"({run['n']} perguntas cada) na IA e em {len(run['refs'])} modelo(s) de referência.")
                done = 0
                out = []
                for sid, qs in plan:
                    s = SUITES[sid]
                    res = []
                    for kind, model in who:
                        ok = errors = 0
                        via, ms, wrong = None, [], []
                        for q in qs:
                            p = prompt_of(q)
                            t0 = time.monotonic()
                            try:
                                if kind == "ia":
                                    text, via = self._ask_ia(root, p)
                                else:
                                    text = self._ask_ref(model, p)
                            except Exception:  # noqa: BLE001 — conta como erro, segue
                                text = ""
                                errors += 1
                            ms.append((time.monotonic() - t0) * 1000)
                            got = parse_letter(text, len(q["options"]))
                            if got == q["answer"]:
                                ok += 1
                            elif kind == "ia" and len(wrong) < 30:
                                wrong.append({"id": q["id"], "expected": q["answer"], "got": got})
                            done += 1
                            if done % 3 == 0 or done == total:
                                step(progress={"done": done, "total": total})
                        lo, hi = wilson(ok, len(qs))
                        res.append({"who": kind, "model": via if kind == "ia" else model, "correct": ok, "n": len(qs),
                                    "score": round(100 * ok / len(qs), 1) if qs else 0.0, "ci": [lo, hi],
                                    "errors": errors, "ms_avg": round(sum(ms) / len(ms)) if ms else None,
                                    **({"wrong": wrong} if kind == "ia" else {})})
                    chance = round(100 * sum(1 / len(q["options"]) for q in qs) / len(qs), 1) if qs else None
                    cats = DOMAIN_CATS.get(run["domain"]) if sid == "mmlu_pro" else None
                    out.append({"id": sid, "name": s["name"], "aa_key": s["aa_key"], "lang": s["lang"],
                                "source": {"ref": s["ref"], "url": f"https://huggingface.co/datasets/{s['ref']}",
                                           "license": s["license"]},
                                "subset": cats, "chance": chance, "results": res})
                    step(suites=out)
                ia = [(x["name"], next(r for r in x["results"] if r["who"] == "ia")) for x in out]
                summary = "; ".join(f"{name}: {r['score']:g}% ({r['correct']}/{r['n']})" for name, r in ia)
                prev = next((r for r in self.runs(root) if r["id"] != run["id"] and r["state"] == "pronto"), None)
                delta = ""
                if prev:
                    pm = {x["id"]: next(r for r in x["results"] if r["who"] == "ia")["score"] for x in prev["suites"]}
                    ds = [f"{x['name']} {r['score'] - pm[x['id']]:+.1f}" for x, (_, r) in zip(out, ia) if x["id"] in pm]
                    delta = f" Contra a rodada anterior: {', '.join(ds)} pontos." if ds else ""
                step(state="pronto", message=summary)
                self._say(run["pipeline"], f"Provas de mercado prontas. {summary}.{delta} Veja a tabela na página da IA.")
                if self.audit:
                    self.audit(run["by"], "ai_bench_done", root, {"id": run["id"], "pipeline": run["pipeline"],
                                                                 "scores": {x["id"]: r["score"] for x, (_, r) in zip(out, ia)}})
        except Exception as e:  # noqa: BLE001 — a rodada para, o servidor segue
            step(state="erro", message=f"{type(e).__name__}: {str(e)[:200]}")
        finally:
            self._running.discard(run["id"])
            step(finished_at=time.time())

    def maybe_auto(self, root: str, pid: str) -> dict | None:
        """Versão nova no ar: roda as provas uma vez para ela (entra no pipeline sem ninguém pedir)."""
        if self.env.get("BAIOS_BENCH_AUTO", "1") == "0":
            return None
        if any(r.get("pipeline") == pid for r in self.runs(root)):
            return None
        try:
            return self.start(root, trigger="versão no ar", actor="polimata", pipeline=pid)
        except MarketError:
            return None
