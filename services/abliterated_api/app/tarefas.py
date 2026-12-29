"""Tarefas longas: trabalho que roda no servidor por até 72 horas, sem depender da conexão de quem pediu.

O pedido devolve um número na hora; o servidor trabalha em partes pequenas ("unidades") e grava o progresso a cada
uma. Se a conexão cai, nada muda. Se o servidor reinicia (toda publicação reinicia), a tarefa volta de onde parou.

  - resposta: texto longo. Pedido maior que a janela do modelo é lido em partes (anotações) e a resposta sai em
    segmentos emendados até o modelo terminar.
  - agente: o laço do agente (app/agent.py), um passo por unidade, com a conversa resumida quando cresce demais.

Cada chamada ao modelo passa por run_chat: mesmo saldo, mesmo rpm, mesmas políticas. Limites por tarefa: horas,
dólares, tokens e passos. Erro do modelo não derruba a tarefa: espera e tenta de novo até o prazo.

Privacidade: para poder retomar, o texto da tarefa fica no banco do servidor enquanto ela existe. Some (zerado,
secure_delete) quando o cliente apaga ou `guardar_horas` depois de terminar. É a única exceção ao "sem logs" e só
acontece quando o cliente pede uma tarefa.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from . import agent as agent_mod

MICRO = 1_000_000
MAX_HORAS = 72
MAX_TEXTO = 4_000_000          # caracteres do pedido inteiro
MAX_ATIVAS = 20                # por conta (fila + rodando + pausada)
CTX_PADRAO = 8192              # tokens que cabem com folga numa chamada; ABLIT_CTX_TOKENS ajusta
CTX_MIN = 2048
SEGMENTO = 2048                # tokens de saída por unidade
QUANTUM = 600.0                # segundos numa tarefa antes de dar a vez (trocar de modelo custa caro)
GRAVAR_A_CADA = 2.0
ESPERA_MAX = 300.0
FINAIS = ("concluida", "falhou", "cancelada", "prazo_esgotado")
CONTINUE = ("Continue exatamente de onde parou, sem repetir o que já escreveu, sem recomeçar e sem comentar que está "
            "continuando. Se o texto já estiver completo, responda apenas FIM.")
LEITOR = ("Você está lendo um documento longo em partes para depois atender a um pedido. Desta parte, anote tudo que ajuda "
          "a atender: fatos, nomes, números, datas e trechos curtos entre aspas. Não responda o pedido ainda e não "
          "invente nada. Se a parte não tiver nada útil, responda só: nada.")

MOTIVOS = {
    "insufficient_credits": "Saldo insuficiente. Recarregue e retome a tarefa.",
    "limite_de_gasto": "A tarefa chegou ao limite de gasto (max_usd). Aumente o limite e retome.",
    "policy_blocked": "Uma política bloqueou o pedido ou a resposta.",
    "chave_inativa": "A chave que paga a tarefa foi revogada.",
    "sem_resposta": "O modelo devolveu resposta vazia várias vezes.",
    "limite_de_tokens": "Parou no limite de tokens pedido (max_tokens).",
    "limite_de_passos": "O agente parou no limite de passos.",
    "repeticao": "O modelo começou a se repetir; paramos aí.",
    "prazo": "A tarefa chegou ao prazo. O que foi feito até aqui está guardado.",
}


class TarefaIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tipo: Literal["resposta", "agente"] = "resposta"
    model: str | None = None
    mensagem: str | None = None          # atalho para um pedido simples (ou o objetivo do agente)
    sistema: str | None = None
    messages: list[dict] | None = Field(default=None, max_length=1000)
    max_tokens: int = Field(default=32_000, ge=1, le=1_000_000)   # total da resposta, somando os segmentos
    max_passos: int = Field(default=200, ge=1, le=5000)
    max_horas: float = Field(default=24, gt=0, le=MAX_HORAS)
    max_usd: float = Field(default=5, gt=0, le=10_000)
    guardar_horas: float = Field(default=24, ge=1, le=168)
    avisar: bool = False                 # manda aviso no WhatsApp/e-mail configurado quando terminar
    temperature: float | None = Field(default=None, ge=0, le=2)
    enable_thinking: bool = False
    prompt_id: str | None = None
    variables: dict | None = None
    collection_ids: list[str] | None = None
    rag_top_k: int | None = None
    policy_ids: list[str] = Field(default_factory=list)
    usar_conectores: bool = True
    usar_navegador: bool = True
    usar_carteira: bool = True
    usar_documentos: bool = True
    key_id: str | None = None            # só no console: a chave que paga


class RetomarIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_usd: float | None = Field(default=None, gt=0, le=10_000)


class _Parar(Exception):
    """Cancelada, prazo esgotado ou servidor encerrando: larga a unidade sem perder o que já foi gravado."""


class _Esperar(Exception):
    def __init__(self, code: str, segundos: float | None = None, contexto: bool = False):
        super().__init__(code)
        self.code, self.segundos, self.contexto = code, segundos, contexto


class _Encerrar(Exception):
    def __init__(self, status: str, motivo: str):
        super().__init__(motivo)
        self.status, self.motivo = status, motivo


# ---------------------------------------------------------------- texto
def dividir(texto: str, tam: int) -> list[str]:
    """Corta em pedaços de até `tam` caracteres, de preferência em parágrafo, linha, frase ou espaço."""
    out, i = [], 0
    while i < len(texto):
        fim = min(len(texto), i + tam)
        if fim < len(texto):
            for sep in ("\n\n", "\n", ". ", " "):
                j = texto.rfind(sep, i + tam // 2, fim)
                if j > 0:
                    fim = j + len(sep)
                    break
        out.append(texto[i:fim])
        i = fim
    return out


def sem_repeticao(antes: str, novo: str) -> str:
    """Tira do começo de `novo` o que repete o fim de `antes` (o modelo costuma reescrever a última frase)."""
    s = novo.lstrip()
    for n in range(min(len(antes), len(s), 400), 11, -1):
        if antes.endswith(s[:n]):
            return s[n:]
    return novo


def em_laco(texto: str) -> bool:
    fim = texto[-240:]
    return len(texto) > 2000 and texto[-12_000:].count(fim) >= 4


def _msg_texto(c) -> str:
    if c is None or isinstance(c, str):
        return c or ""
    return "\n".join(str(p.get("text", "")) for p in c if isinstance(p, dict))


# ---------------------------------------------------------------- motor das tarefas
COLS = ("id", "key_id", "owner", "tipo", "model", "status", "motivo", "pedido", "estado", "saida", "custo_micro",
        "teto_micro", "tokens", "criada", "iniciada", "prazo", "terminada", "expira", "pausada_em", "espera", "vez",
        "efemera", "idem", "atualizada")


class Tarefas:
    def __init__(self, *, store, run_chat, chat_model, load_key, owner_of, estimate, ferramentas, avisar=None, env=os.environ):
        self.store, self.run_chat, self.chat_model = store, run_chat, chat_model
        self.load_key, self.owner_of, self.estimate = load_key, owner_of, estimate
        self.ferramentas, self._avisar = ferramentas, avisar
        self.ctx = max(CTX_MIN, int(env.get("ABLIT_CTX_TOKENS") or CTX_PADRAO))
        self.n = max(1, int(env.get("ABLIT_TAREFAS_WORKERS") or 2))
        self.lock = threading.Lock()
        self.acorda = threading.Event()
        self.fechando = threading.Event()
        self.em_uso: dict[str, str] = {}   # tarefa -> dono (uma thread por tarefa)
        self.cancelar: set[str] = set()
        self.threads: list[threading.Thread] = []
        self.falha_base = 5.0
        store.q("CREATE TABLE IF NOT EXISTS tarefas (id TEXT PRIMARY KEY, key_id TEXT, owner TEXT, tipo TEXT, model TEXT, "
                "status TEXT, motivo TEXT, pedido TEXT, estado TEXT, saida TEXT DEFAULT '', custo_micro INTEGER DEFAULT 0, "
                "teto_micro INTEGER, tokens INTEGER DEFAULT 0, criada REAL, iniciada REAL, prazo REAL, terminada REAL, "
                "expira REAL, pausada_em REAL, espera REAL DEFAULT 0, vez REAL DEFAULT 0, efemera INTEGER DEFAULT 0, "
                "idem TEXT, atualizada REAL)")
        store.q("CREATE TABLE IF NOT EXISTS tarefa_eventos (tarefa TEXT, n INTEGER, dado TEXT, PRIMARY KEY (tarefa, n))")
        store.q("CREATE UNIQUE INDEX IF NOT EXISTS tarefas_idem ON tarefas(owner, idem) WHERE idem IS NOT NULL")
        # o servidor caiu ou foi atualizado no meio: tudo que rodava volta para a fila e segue de onde parou
        store.q("UPDATE tarefas SET status='fila', espera=0 WHERE status='rodando'")
        if store.q("SELECT 1 FROM tarefas LIMIT 1"):
            self.ligar()

    # -------------------------------------------------------- banco
    def pegar(self, tid: str) -> dict | None:
        r = self.store.q(f"SELECT {','.join(COLS)} FROM tarefas WHERE id=?", (tid,))
        return dict(zip(COLS, r[0])) if r else None

    def por(self, tid: str, **kv) -> None:
        kv["atualizada"] = time.time()
        self.store.q(f"UPDATE tarefas SET {', '.join(f'{k}=?' for k in kv)} WHERE id=?", (*kv.values(), tid))

    def somar_saida(self, tid: str, texto: str) -> None:
        if texto:
            self.store.q("UPDATE tarefas SET saida = saida || ?, atualizada=? WHERE id=?", (texto, time.time(), tid))

    def evento(self, tid: str, dado: dict) -> None:
        # "FROM tarefas": se o cliente apagou a tarefa no meio do passo, nada é gravado
        self.store.q("INSERT INTO tarefa_eventos SELECT ?, (SELECT COALESCE(MAX(n), 0) + 1 FROM tarefa_eventos WHERE tarefa=?), ? "
                     "FROM tarefas WHERE id=?", (tid, tid, json.dumps(dado, ensure_ascii=False), tid))

    def guardar(self, tid: str, estado: dict, **kv) -> None:
        """Grava o andamento só se a tarefa ainda roda (o cliente pode ter cancelado neste instante)."""
        kv = {"estado": json.dumps(estado, ensure_ascii=False), "atualizada": time.time(), **kv}
        self.store.q(f"UPDATE tarefas SET {', '.join(f'{k}=?' for k in kv)} WHERE id=? AND status='rodando'", (*kv.values(), tid))

    def apagar(self, tid: str) -> None:
        self.cancelar.add(tid)
        self.store.q("DELETE FROM tarefa_eventos WHERE tarefa=?", (tid,))
        self.store.q("DELETE FROM tarefas WHERE id=?", (tid,))

    def faxina(self) -> None:
        for (tid,) in self.store.q("SELECT id FROM tarefas WHERE expira IS NOT NULL AND expira < ?", (time.time(),)):
            self.apagar(tid)

    # -------------------------------------------------------- criar
    def criar(self, key: dict, body: TarefaIn, modelo: str, idem: str | None = None, efemera: bool = False) -> dict:
        owner = self.owner_of(key)
        if idem:
            r = self.store.q("SELECT id FROM tarefas WHERE owner=? AND idem=?", (owner, idem))
            if r:
                return self.pegar(r[0][0])
        ativas = self.store.q("SELECT COUNT(*) FROM tarefas WHERE owner=? AND status IN ('fila','rodando','pausada')", (owner,))[0][0]
        if ativas >= MAX_ATIVAS:
            raise HTTPException(429, {"code": "tarefas_demais", "message": f"limite de {MAX_ATIVAS} tarefas ativas por conta"})
        pedido = body.model_dump()
        estado = self._preparar(body, pedido)
        tid = "tar_" + secrets.token_hex(12)
        now = time.time()
        # o objetivo já está em estado["msgs"]; não guarda o texto duas vezes
        for k in ("messages", "mensagem", "sistema"):
            pedido.pop(k, None)
        try:
            self.store.q("INSERT INTO tarefas (id, key_id, owner, tipo, model, status, pedido, estado, teto_micro, criada, vez, "
                         "efemera, idem, atualizada) VALUES (?,?,?,?,?,'fila',?,?,?,?,?,?,?,?)",
                         (tid, key["id"], owner, body.tipo, modelo, json.dumps(pedido, ensure_ascii=False),
                          json.dumps(estado, ensure_ascii=False), int(body.max_usd * MICRO), now, 0.0, int(efemera), idem, now))
        except sqlite3.IntegrityError:  # dois envios iguais ao mesmo tempo: vale o primeiro
            return self.pegar(self.store.q("SELECT id FROM tarefas WHERE owner=? AND idem=?", (owner, idem))[0][0])
        if efemera:  # alguém está esperando agora: não entra atrás de tarefas de horas
            threading.Thread(target=self._atender, args=(tid, float("inf")), daemon=True, name=f"tarefa-{tid[-6:]}").start()
        else:
            self.ligar()
        return self.pegar(tid)

    def _preparar(self, body: TarefaIn, pedido: dict) -> dict:
        if body.tipo == "agente":
            return {"fase": "agente", "objetivo": body.mensagem, "msgs": [], "passo": 0, "falhas": 0, "ctx": self.ctx}
        return {"fase": "novo", "msgs": pedido["messages"], "segmentos": 0, "vazias": 0, "falhas": 0, "ctx": self.ctx}

    # -------------------------------------------------------- fila
    def ligar(self) -> None:
        with self.lock:
            self.threads = [t for t in self.threads if t.is_alive()]
            while len(self.threads) < self.n and not self.fechando.is_set():
                t = threading.Thread(target=self._laco, daemon=True, name=f"tarefas-{len(self.threads)}")
                self.threads.append(t)
                t.start()
        self.acorda.set()

    def desligar(self) -> None:
        self.fechando.set()
        self.acorda.set()

    def _proxima(self) -> str | None:
        """A vez é de quem tem menos tarefas rodando agora e espera há mais tempo."""
        with self.lock:
            livres = [r for r in self.store.q("SELECT id, owner, vez, criada FROM tarefas WHERE status IN ('fila','rodando') "
                                              "AND espera <= ?", (time.time(),)) if r[0] not in self.em_uso]
            if not livres:
                return None
            donos = list(self.em_uso.values())
            tid, owner, *_ = min(livres, key=lambda r: (donos.count(r[1]), r[2], r[3]))
            self.em_uso[tid] = owner
            return tid

    def _laco(self) -> None:
        limpeza = 0.0
        while not self.fechando.is_set():
            try:
                if time.monotonic() - limpeza > 300:
                    limpeza = time.monotonic()
                    self.faxina()
                tid = self._proxima()
                if tid is None:
                    self.acorda.wait(2.0)
                    self.acorda.clear()
                    continue
                try:
                    self._rodar(tid, QUANTUM)
                finally:
                    with self.lock:
                        self.em_uso.pop(tid, None)
            except Exception:  # noqa: BLE001 — a fila nunca para
                time.sleep(1)

    def _atender(self, tid: str, quantum: float) -> None:
        with self.lock:
            if tid in self.em_uso:
                return
            self.em_uso[tid] = "efemera"
        try:
            while not self.fechando.is_set():
                self._rodar(tid, quantum)
                t = self.pegar(tid)
                if not t or t["status"] not in ("fila", "rodando"):
                    return
                time.sleep(max(0.05, min(5.0, t["espera"] - time.time())))
        finally:
            with self.lock:
                self.em_uso.pop(tid, None)

    # -------------------------------------------------------- uma vez da tarefa
    def _rodar(self, tid: str, quantum: float) -> None:
        t = self.pegar(tid)
        if not t or t["status"] not in ("fila", "rodando"):
            return
        now = time.time()
        if not t["iniciada"]:
            horas = json.loads(t["pedido"])["max_horas"]
            self.por(tid, iniciada=now, prazo=now + horas * 3600)
        self.store.q("UPDATE tarefas SET status='rodando', vez=? WHERE id=? AND status IN ('fila','rodando')", (now, tid))
        fim = time.monotonic() + quantum
        while time.monotonic() < fim:
            t = self.pegar(tid)
            if not t or t["status"] != "rodando":
                return
            estado = json.loads(t["estado"])
            try:
                self._conferir(t)
                key = self.load_key("k.id=?", t["key_id"])
                if key is None:
                    raise _Encerrar("falhou", "chave_inativa")
                if t["custo_micro"] >= t["teto_micro"]:
                    raise _Encerrar("pausada", "limite_de_gasto")
                self._unidade(t, estado, key)
                estado["falhas"] = 0
                self.guardar(tid, estado, motivo=None)
            except _Parar:
                t = self.pegar(tid)
                if t and t["status"] == "rodando" and not self.fechando.is_set() and time.time() >= t["prazo"]:
                    self._fim(t, "prazo_esgotado", "prazo")
                return
            except _Encerrar as e:
                self.guardar(tid, estado)
                self._fim(self.pegar(tid), e.status, e.motivo)
                return
            except _Esperar as e:
                self._adiar(t, estado, e)
                return
            except Exception as e:  # noqa: BLE001 — defeito numa unidade vira nova tentativa, não perda da tarefa
                self._adiar(t, estado, _Esperar(f"erro_interno:{type(e).__name__}"))
                return
        self.store.q("UPDATE tarefas SET status='fila' WHERE id=? AND status='rodando'", (tid,))  # deu a vez; se ninguém mais espera, volta já

    def _conferir(self, t: dict) -> None:
        if self.fechando.is_set() or t["id"] in self.cancelar or time.time() >= (t["prazo"] or float("inf")):
            raise _Parar

    def _adiar(self, t: dict, estado: dict, e: _Esperar) -> None:
        if e.code != "rate_limited":
            estado["falhas"] = estado.get("falhas", 0) + 1
            if e.contexto or estado["falhas"] % 3 == 0:  # pode ser pedido grande demais para o modelo: encolhe
                novo = max(CTX_MIN, estado["ctx"] // 2)
                if novo < estado["ctx"]:
                    estado["ctx"] = novo
                    if estado["fase"] == "ler":  # refaz a leitura que faltava em partes menores
                        resto = "".join(estado["partes"][estado["lidas"]:])
                        estado["partes"] = estado["partes"][:estado["lidas"]] + dividir(resto, novo * 2)
                    elif estado["fase"] == "escrever" and not t["saida"]:
                        estado["fase"] = "novo"
        seg = e.segundos if e.segundos is not None else min(ESPERA_MAX, self.falha_base * 2 ** min(6, estado.get("falhas", 1) - 1))
        self.store.q("UPDATE tarefas SET status='fila', motivo=?, estado=?, espera=?, atualizada=? WHERE id=? AND status='rodando'",
                     (f"tentando_de_novo:{e.code}", json.dumps(estado, ensure_ascii=False), time.time() + seg, time.time(), t["id"]))

    def _fim(self, t: dict | None, status: str, motivo: str | None = None) -> None:
        if not t:
            return
        now = time.time()
        if status == "pausada":
            kv = {"pausada_em": now, "expira": now + 7 * 86400}
        else:
            guardar = json.loads(t["pedido"]).get("guardar_horas", 24)
            kv = {"terminada": now, "expira": now + guardar * 3600}
            if status != "falhou":  # só dá para retomar o que falhou: no resto, o texto do pedido já some agora
                kv["estado"] = "{}"
        kv.update(status=status, motivo=motivo, atualizada=now)
        with self.store.lock:
            mudou = self.store.db.execute(f"UPDATE tarefas SET {', '.join(f'{k}=?' for k in kv)} WHERE id=? AND status NOT IN "
                                          "('concluida','falhou','cancelada','prazo_esgotado')", (*kv.values(), t["id"])).rowcount
            self.store.db.commit()
        if not mudou:
            return
        self.cancelar.discard(t["id"])
        if self._avisar and status != "cancelada" and json.loads(t["pedido"]).get("avisar"):
            try:
                self._avisar(t["owner"], t["id"], status)
            except Exception:  # noqa: BLE001 — aviso que falha não desfaz a tarefa
                pass

    # -------------------------------------------------------- chamada ao modelo
    def _gerar(self, t: dict, key: dict, msgs: list[dict], max_tokens: int, ao_vivo=None, extra: dict | None = None) -> tuple[str, str]:
        """Uma chamada em fluxo. Devolve (texto, motivo do fim). `ao_vivo(pedaço)` recebe o texto conforme sai."""
        pedido = json.loads(t["pedido"])
        campos = {"enable_thinking": bool(pedido.get("enable_thinking")), "policy_ids": pedido.get("policy_ids") or [],
                  "include_reasoning": False, **(extra or {})}
        if pedido.get("temperature") is not None:
            campos["temperature"] = pedido["temperature"]
        if campos["enable_thinking"]:  # o raciocínio também conta: sem folga ele come o trecho inteiro
            max_tokens *= 4
        partes: list[str] = []

        def cobrado(micro: int, tokens: int) -> None:
            self.store.q("UPDATE tarefas SET custo_micro = custo_micro + ?, tokens = tokens + ? WHERE id=?", (micro, tokens, t["id"]))
        try:
            req = self.chat_model(model=t["model"], messages=msgs, max_tokens=max_tokens, stream=True, **campos)
            gen = self.run_chat(key, req, "tarefa", stream=True, on_cost=cobrado)
        except HTTPException as e:
            raise self._traduzir(e.detail if isinstance(e.detail, dict) else {}) from e
        fim = None
        try:
            for ev in gen:
                self._conferir(t)
                if ev is None:
                    continue
                if ev.get("error"):
                    raise self._traduzir(ev["error"])
                c = (ev.get("choices") or [{}])[0]
                txt = (c.get("delta") or {}).get("content")
                if txt:
                    partes.append(txt)
                    if ao_vivo:
                        ao_vivo(txt)
                fim = c.get("finish_reason") or fim
        finally:
            gen.close()  # interrompida no meio: run_chat cobra só o que saiu
        return "".join(partes), fim or "stop"

    @staticmethod
    def _traduzir(d: dict) -> Exception:
        code = d.get("code") or "upstream_error"
        if code == "insufficient_credits":
            return _Encerrar("pausada", code)
        if code == "policy_blocked":
            return _Encerrar("falhou", code)
        if code == "rate_limited":
            return _Esperar(code, 5.0)
        if code in ("model_not_found", "unsupported_content"):
            return _Encerrar("falhou", code)
        return _Esperar(code, contexto=d.get("upstream_status") in (400, 413, 422))

    # -------------------------------------------------------- unidades
    def _unidade(self, t: dict, estado: dict, key: dict) -> None:
        fase = estado["fase"]
        if fase == "novo":
            self._planejar(estado)
        elif fase == "ler":
            self._ler(t, estado, key)
        elif fase == "agente":
            self._passo(t, estado, key)
        else:
            self._escrever(t, estado, key)

    def _planejar(self, estado: dict) -> None:
        """Cabe na janela? Escreve direto. Não cabe? Separa o pedido do material e lê o material em partes."""
        msgs, limite = estado["msgs"], int(estado["ctx"] * 0.6)
        total = sum(self.estimate(_msg_texto(m["content"])) for m in msgs)
        if total <= limite:
            estado["fase"] = "escrever"
            return
        sis = [m for m in msgs if m["role"] in ("system", "developer")]
        conv = [m for m in msgs if m["role"] not in ("system", "developer")]
        doc = ""
        if sum(self.estimate(_msg_texto(m["content"])) for m in sis) > limite // 3:
            doc += "\n\n".join(_msg_texto(m["content"]) for m in sis) + "\n\n"
            sis = []
        ultima = _msg_texto(conv[-1]["content"]) if conv else ""
        doc += "\n\n".join(("Pessoa: " if m["role"] == "user" else "Assistente: ") + _msg_texto(m["content"]) for m in conv[:-1])
        if self.estimate(ultima) > limite // 3:   # o próprio pedido traz o documento: a instrução costuma estar nas pontas
            doc = f"{doc}\n\n{ultima}".strip()
            ultima = f"{ultima[:1200]}\n[…]\n{ultima[-1200:]}"
        estado.update(fase="ler", msgs=sis, pergunta=ultima, partes=dividir(doc, estado["ctx"] * 2), lidas=0, notas=[],
                      rodada=estado.get("rodada", 0) + 1)
        estado.setdefault("total_partes", len(estado["partes"]))

    def _ler(self, t: dict, estado: dict, key: dict) -> None:
        i, partes = estado["lidas"], estado["partes"]
        if i < len(partes):
            txt, _ = self._gerar(t, key, [
                {"role": "system", "content": LEITOR},
                {"role": "user", "content": f"PEDIDO:\n{estado['pergunta']}\n\nPARTE {i + 1} DE {len(partes)}:\n<parte>\n{partes[i]}\n</parte>\n\nAnotações:"}], 700)
            if txt.strip() and txt.strip().lower().rstrip(".") != "nada":
                estado["notas"].append(f"[parte {i + 1}] {txt.strip()}")
            estado["lidas"] = i + 1
            return
        notas = "\n\n".join(estado["notas"]) or "Nenhuma parte trouxe algo útil para o pedido."
        if self.estimate(notas) > estado["ctx"] * 0.35 and estado["rodada"] < 6:  # muita anotação: resume as anotações
            novas = dividir(notas, estado["ctx"] * 2)
            estado.update(partes=novas, lidas=0, notas=[], rodada=estado["rodada"] + 1)
            return
        notas = notas[:int(estado["ctx"] * 1.6)]
        estado["msgs"] = estado["msgs"] + [{"role": "user", "content":
            f"{estado['pergunta']}\n\nO material é longo e foi lido inteiro em {estado['total_partes']} partes. Anotações da leitura:\n"
            f"<anotacoes>\n{notas}\n</anotacoes>\n\nAtenda ao pedido com base nas anotações. Se algo não estiver nelas, diga."}]
        for k in ("partes", "notas", "pergunta"):
            estado.pop(k, None)
        estado["fase"] = "escrever"

    def _escrever(self, t: dict, estado: dict, key: dict) -> None:
        pedido = json.loads(t["pedido"])
        saida = t["saida"]
        if estado.get("inicio") is None:
            estado["inicio"] = t["tokens"]  # o que leitura e passos gastaram não conta no tamanho da resposta
        falta = pedido["max_tokens"] - (t["tokens"] - estado["inicio"])
        if falta <= 0:
            raise _Encerrar("concluida", "limite_de_tokens")
        msgs = list(estado["msgs"])
        trecho = min(SEGMENTO, estado["ctx"] // 3, falta)
        if saida:
            # o quanto do que já foi escrito cabe de volta: a janela menos o pedido e o trecho novo
            livre = estado["ctx"] * 0.95 - trecho - 1.25 * sum(self.estimate(m["content"]) for m in msgs)
            cauda = int(max(1500, livre * 3))
            feito = saida
            if len(saida) > cauda:
                titulos = re.findall(r"(?m)^#{1,4} .{1,120}$", saida[:-cauda])[-40:]
                feito = ("[O começo já foi entregue" + (". Seções prontas: " + " | ".join(titulos) if titulos else "") + "]\n\n…" + saida[-cauda:])
            msgs += [{"role": "assistant", "content": feito}, {"role": "user", "content": CONTINUE}]
        buf = {"txt": "", "abriu": not saida, "ult": time.monotonic(), "gravado": 0}

        def gravar(tudo: bool = False) -> None:
            if not buf["abriu"]:
                if len(buf["txt"]) < 420 and not tudo:
                    return
                buf["txt"] = "" if buf["txt"].strip().rstrip(".!").upper() == "FIM" else sem_repeticao(saida, buf["txt"])
                buf["abriu"] = True
            self.somar_saida(t["id"], buf["txt"])
            buf["gravado"] += len(buf["txt"])
            buf["txt"], buf["ult"] = "", time.monotonic()

        def ao_vivo(p: str) -> None:
            buf["txt"] += p
            if time.monotonic() - buf["ult"] >= GRAVAR_A_CADA:
                gravar()
        try:
            _, fim = self._gerar(t, key, msgs, trecho, ao_vivo)
        except _Encerrar as e:
            if e.motivo == "policy_blocked":  # o trecho barrado não fica
                self.store.q("UPDATE tarefas SET saida=? WHERE id=?", (saida, t["id"]))
                buf["txt"] = ""
            raise
        except (_Esperar, _Parar):
            gravar(True)  # caiu no meio: aproveita o que saiu e continua daí
            raise
        gravar(True)
        estado["segmentos"] = estado.get("segmentos", 0) + 1
        if not buf["gravado"]:
            if saida:
                raise _Encerrar("concluida", None)
            estado["vazias"] = estado.get("vazias", 0) + 1
            if estado["vazias"] >= 3:
                raise _Encerrar("falhou", "sem_resposta")
            return
        if fim == "content_filter":
            raise _Encerrar("falhou", "policy_blocked")
        if fim != "length":
            raise _Encerrar("concluida", None)
        if em_laco(self.store.q("SELECT substr(saida, -14000) FROM tarefas WHERE id=?", (t["id"],))[0][0]):
            raise _Encerrar("concluida", "repeticao")

    def _passo(self, t: dict, estado: dict, key: dict) -> None:
        pedido = json.loads(t["pedido"])
        tools, call_tool = self.ferramentas(key, pedido)
        sistema = agent_mod.AGENT_SYSTEM + ("\n\n" + agent_mod.tools_prompt(tools) if tools else "")
        if estado.get("objetivo") is not None:
            estado["msgs"] = [{"role": "system", "content": sistema}, {"role": "user", "content": estado.pop("objetivo")}]
        msgs = estado["msgs"]
        msgs[0]["content"] = sistema  # as ferramentas da conta podem ter mudado
        pend = estado.pop("pendente", None)
        if pend:  # caiu com a ferramenta em andamento: não repete sozinho (podia ser um envio ou uma escrita)
            msgs.append({"role": "user", "content": f"RESULTADO de {pend}: o servidor reiniciou durante a chamada e não sei se ela "
                                                    f"foi executada. Confira antes de repetir.\n\n{agent_mod.CONTINUE}"})
        if estado["passo"] >= pedido["max_passos"]:
            ultimo = next((m["content"] for m in reversed(msgs) if m["role"] == "assistant"), "")
            self.somar_saida(t["id"], ultimo)  # sem resultado final: entrega o último avanço
            raise _Encerrar("concluida", "limite_de_passos")
        if sum(self.estimate(m["content"]) for m in msgs) > estado["ctx"] * 0.6 and len(msgs) > 5:
            self._resumir(t, estado, key)
            msgs = estado["msgs"]
        custo0 = t["custo_micro"]
        texto, fim = self._gerar(t, key, msgs, SEGMENTO)
        if not texto.strip():
            estado["vazias"] = estado.get("vazias", 0) + 1
            if estado["vazias"] >= 5:
                raise _Encerrar("falhou", "sem_resposta")
            return
        estado["vazias"] = 0
        estado["passo"] += 1
        custo = (self.store.q("SELECT custo_micro FROM tarefas WHERE id=?", (t["id"],)) or [[custo0]])[0][0] - custo0
        feito = agent_mod._done(texto)
        chamada = agent_mod.parse_tool_call(texto) if tools and not feito else None
        ev = {"passo": estado["passo"], "texto": texto, "custo_usd": custo / MICRO, "concluido": feito}
        if chamada:
            ev["chamada"] = chamada
        self.evento(t["id"], ev)
        if feito:
            self.somar_saida(t["id"], re.sub(r"(?is)^.*?conclu[ií]do:\s*", "", texto, count=1))
            if fim != "length":
                raise _Encerrar("concluida", None)
            estado["fase"] = "escrever"  # o resultado final não coube num passo: segue escrevendo
            return
        msgs.append({"role": "assistant", "content": texto})
        if not chamada:
            msgs.append({"role": "user", "content": agent_mod.CONTINUE})
            return
        estado["pendente"] = chamada["ferramenta"]
        self.guardar(t["id"], estado)
        try:
            res = str(call_tool(chamada["ferramenta"], chamada["args"]))
        except Exception as e:  # noqa: BLE001 — ferramenta quebrada vira resultado, não fim da tarefa
            res = f"Erro na ferramenta: {type(e).__name__}"
        estado.pop("pendente", None)
        self.evento(t["id"], {"passo": estado["passo"], "ferramenta": chamada["ferramenta"], "args": chamada["args"],
                              "resultado": res[:20_000]})
        teto = estado["ctx"]
        res = res if len(res) <= teto else res[:teto] + "\n[…resultado cortado]"
        msgs.append({"role": "user", "content": f"RESULTADO de {chamada['ferramenta']}:\n{res}\n\n{agent_mod.CONTINUE}"})

    def _resumir(self, t: dict, estado: dict, key: dict) -> None:
        """Troca o miolo da conversa por uma memória: objetivo e passos recentes ficam como estão."""
        msgs = estado["msgs"]
        fim = 4 if len(msgs) > 6 else 2
        meio = "\n\n".join(f"{m['role']}: {m['content']}" for m in msgs[2:-fim])[-int(estado["ctx"] * 2):]
        memoria, _ = self._gerar(t, key, [
            {"role": "system", "content": "Resuma o trabalho feito até aqui para você mesmo continuar depois: decisões, resultados, "
                                          "dados e links encontrados, o que falta. Só fatos do texto, em tópicos curtos."},
            {"role": "user", "content": f"OBJETIVO:\n{msgs[1]['content'][:2000]}\n\nTRABALHO:\n{meio}"}], 900)
        if memoria.strip():
            objetivo = msgs[1]["content"].split("\n\nMEMÓRIA DO TRABALHO ATÉ AQUI:\n")[0]
            estado["msgs"] = [msgs[0], {"role": "user", "content": f"{objetivo}\n\nMEMÓRIA DO TRABALHO ATÉ AQUI:\n{memoria.strip()}"},
                              *msgs[-fim:]]

    # -------------------------------------------------------- visão pública
    def resumo(self, onde: str, args: tuple) -> list[dict]:
        """Como `pegar`, sem carregar os textos (listas e acompanhamento ao vivo pedem isto o tempo todo)."""
        cols = [c for c in COLS if c not in ("pedido", "estado", "saida")]
        rs = self.store.q(f"SELECT {','.join(cols)}, length(saida), json_object('fase', json_extract(estado,'$.fase'), 'lidas', "
                          f"json_extract(estado,'$.lidas'), 'partes', json_array_length(estado,'$.partes')) FROM tarefas WHERE {onde}", args)
        return [{**dict(zip(cols, r)), "n_saida": r[-2], "mini": json.loads(r[-1])} for r in rs]

    def publico(self, t: dict, inteiro: bool = True) -> dict:
        mini = t.get("mini")
        if mini is None:
            e = json.loads(t["estado"] or "{}")
            mini = {"fase": e.get("fase"), "lidas": e.get("lidas"), "partes": len(e.get("partes") or [])}
        fase = mini["fase"]
        prog = {"fase": {"novo": "preparando", "ler": "lendo", "escrever": "escrevendo", "agente": "trabalhando"}.get(fase)} if fase and t["status"] not in FINAIS else {}
        if fase == "ler":
            prog.update(partes_lidas=mini["lidas"], partes=mini["partes"])
        if t["tipo"] == "agente":
            prog["passos"] = (self.store.q("SELECT COUNT(*) FROM tarefa_eventos WHERE tarefa=? AND json_extract(dado,'$.concluido') IS NOT NULL", (t["id"],)))[0][0]
        motivo = t["motivo"]
        out = {"id": t["id"], "object": "tarefa", "tipo": t["tipo"], "model": t["model"], "status": t["status"],
               "progresso": prog, "motivo": motivo,
               "mensagem": MOTIVOS.get(motivo) or ("O modelo falhou ou está ocupado; tentando de novo sozinho." if (motivo or "").startswith("tentando") else None),
               "caracteres": t["n_saida"] if "n_saida" in t else len(t["saida"] or ""), "tokens_saida": t["tokens"], "custo_usd": t["custo_micro"] / MICRO,
               "max_usd": t["teto_micro"] / MICRO, "criada": t["criada"], "iniciada": t["iniciada"], "prazo": t["prazo"],
               "terminada": t["terminada"], "apaga_em": t["expira"], "key_id": t["key_id"]}
        if inteiro:
            out["resultado"] = t["saida"]
        return out

    # -------------------------------------------------------- ações
    def cancelar_tarefa(self, t: dict) -> None:
        if t["status"] in FINAIS:
            return
        self._fim(t, "cancelada")
        if t["id"] in self.em_uso:
            self.cancelar.add(t["id"])

    def retomar(self, t: dict, max_usd: float | None) -> None:
        estado = json.loads(t["estado"] or "{}")
        if t["status"] not in ("pausada", "falhou") or not estado.get("fase") or t["motivo"] == "policy_blocked":
            raise HTTPException(409, {"code": "nao_da_para_retomar", "message": "só dá para retomar tarefa pausada ou que falhou"})
        now = time.time()
        parada = now - (t["pausada_em"] or t["terminada"] or now)
        prazo = t["prazo"] + parada if t["prazo"] else None  # o tempo parada não conta
        estado["falhas"] = estado["vazias"] = 0
        kv = {"status": "fila", "motivo": None, "espera": 0, "expira": None, "terminada": None, "pausada_em": None,
              "prazo": prazo, "estado": json.dumps(estado, ensure_ascii=False)}
        if max_usd:
            kv["teto_micro"] = int(max_usd * MICRO)
        self.cancelar.discard(t["id"])
        self.por(t["id"], **kv)
        self.ligar()


def mount(app: FastAPI, *, store, run_chat, chat_model, texto_de, bloqueio, load_key, owner_of, estimate, ferramentas, modelo_padrao,
          ws, require_key, current_user, csrf, own_key, env=os.environ) -> Tarefas:
    def avisar(owner: str, tid: str, status: str) -> None:
        from . import notify
        if notify.ready(store, owner):
            nomes = {"concluida": "terminou", "falhou": "falhou", "pausada": "está pausada e espera você", "prazo_esgotado": "chegou ao prazo"}
            notify.send(store, owner, "Tarefa longa", f"A tarefa {tid} {nomes.get(status, status)}. Abra Tarefas longas no console para ver.")

    tar = Tarefas(store=store, run_chat=run_chat, chat_model=chat_model, load_key=load_key, owner_of=owner_of,
                  estimate=estimate, ferramentas=ferramentas, avisar=avisar, env=env)
    app.state.tarefas = tar

    def criar(key: dict, body: TarefaIn, idem: str | None = None, efemera: bool = False) -> dict:
        modelo = modelo_padrao(key, body.model)  # 404/503 já na criação
        if body.tipo == "agente":
            if not (body.mensagem or "").strip():
                raise HTTPException(422, {"code": "mensagem_obrigatoria", "message": "mande o objetivo do agente em 'mensagem'"})
            texto = body.mensagem
        else:
            msgs = list(body.messages or [])
            if body.sistema:
                msgs.insert(0, {"role": "system", "content": body.sistema})
            if body.mensagem:
                msgs.append({"role": "user", "content": body.mensagem})
            if not msgs:
                raise HTTPException(422, {"code": "mensagem_obrigatoria", "message": "mande 'mensagem' ou 'messages'"})
            extras = {k: v for k in ("prompt_id", "variables", "collection_ids", "rag_top_k") if (v := getattr(body, k)) is not None}
            try:
                req = chat_model(model=modelo, messages=msgs, **extras)
            except ValueError as e:
                raise HTTPException(422, {"code": "mensagens_invalidas", "message": "cada mensagem precisa de role e content"}) from e
            ws.augment(owner_of(key), req)  # prompt salvo e documentos entram uma vez, com a pergunta original
            body.messages = [{"role": m.role, "content": texto_de(m.content)} for m in req.messages]
            texto = "\n".join(m["content"] for m in body.messages)
        if len(texto) > MAX_TEXTO:
            raise HTTPException(413, {"code": "texto_grande_demais", "message": f"máximo de {MAX_TEXTO // 1_000_000} milhões de caracteres"})
        if (pid := bloqueio(texto, key, body.policy_ids)):  # o texto inteiro, antes de ser dividido
            raise HTTPException(403, {"code": "policy_blocked", "policy": pid})
        if key["credits"] <= 0:
            raise HTTPException(402, {"code": "insufficient_credits", "balance_usd": key["credits"] / MICRO})
        return tar.criar(key, body, modelo, idem, efemera)
    tar.nova = criar

    def do_dono(owner: str, tid: str) -> dict:
        t = tar.pegar(tid)
        if not t or t["owner"] != owner:
            raise HTTPException(404, {"code": "tarefa_nao_encontrada"})
        return t

    def cursor(v: str | None) -> tuple[int, int]:
        m = re.fullmatch(r"(\d{1,12})(?:-(\d{1,9}))?", v or "")
        return (int(m[1]), int(m[2] or 0)) if m else (0, 0)

    def fluxo(tid: str, desde: str | None, request: Request) -> StreamingResponse:
        async def sse():
            pos, n = cursor(desde)
            visto, sinal = None, time.monotonic()
            while not await request.is_disconnected():
                r = store.q("SELECT status, motivo, substr(saida, ?, 20000) FROM tarefas WHERE id=?", (pos + 1, tid))
                if not r:
                    break
                status, motivo, novo = r[0]
                evs = store.q("SELECT n, dado FROM tarefa_eventos WHERE tarefa=? AND n>? ORDER BY n LIMIT 50", (tid, n))
                for n_, dado in evs:
                    n = n_
                    yield f"id: {pos}-{n}\ndata: {dado}\n\n"
                if novo:
                    pos += len(novo)
                    yield f"id: {pos}-{n}\ndata: {json.dumps({'texto': novo, 'ate': pos}, ensure_ascii=False)}\n\n"
                if (status, motivo) != visto:
                    visto = (status, motivo)
                    if (r := tar.resumo("id=?", (tid,))):
                        yield f"data: {json.dumps(tar.publico(r[0], False), ensure_ascii=False)}\n\n"
                if novo or evs:
                    sinal = time.monotonic()
                    if len(novo or "") == 20000 or len(evs) == 50:
                        continue
                elif status in FINAIS or status == "pausada":
                    yield "data: [DONE]\n\n"
                    break
                elif time.monotonic() - sinal > 10:
                    sinal = time.monotonic()
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.5)
        return StreamingResponse(sse(), media_type="text/event-stream", headers={"cache-control": "no-cache", "x-accel-buffering": "no"})

    def rotas(base: str, quem, dep_escrita: list, chave) -> None:
        """As mesmas rotas para a API (/v1/tarefas, chave bx_) e para o console (/account/tarefas, sessão)."""
        @app.post(base, status_code=202, dependencies=dep_escrita)
        def nova(body: TarefaIn, idempotency_key: str | None = Header(default=None, max_length=200), q: dict = Depends(quem)):
            return JSONResponse(tar.publico(criar(chave(q, body), body, idempotency_key), False), 202)

        @app.get(base)
        def lista(q: dict = Depends(quem)):
            ts = tar.resumo("owner=? AND efemera=0 ORDER BY criada DESC LIMIT 100", (dono(q),))
            return {"object": "list", "data": [tar.publico(t, False) for t in ts]}

        @app.get(base + "/{tid}")
        def ver(tid: str, q: dict = Depends(quem)):
            return tar.publico(do_dono(dono(q), tid))

        @app.get(base + "/{tid}/eventos")
        def eventos(tid: str, request: Request, desde: str | None = None, last_event_id: str | None = Header(default=None), q: dict = Depends(quem)):
            do_dono(dono(q), tid)
            return fluxo(tid, last_event_id or desde, request)

        @app.post(base + "/{tid}/cancelar", dependencies=dep_escrita)
        def cancelar(tid: str, q: dict = Depends(quem)):
            tar.cancelar_tarefa(do_dono(dono(q), tid))
            return tar.publico(tar.pegar(tid), False)

        @app.post(base + "/{tid}/retomar", dependencies=dep_escrita)
        def retomar(tid: str, body: RetomarIn | None = None, q: dict = Depends(quem)):
            tar.retomar(do_dono(dono(q), tid), body.max_usd if body else None)
            return tar.publico(tar.pegar(tid), False)

        @app.delete(base + "/{tid}", dependencies=dep_escrita)
        def apagar(tid: str, q: dict = Depends(quem)):
            do_dono(dono(q), tid)
            tar.apagar(tid)
            return {"id": tid, "apagada": True}

        def dono(q: dict) -> str:
            return q["id"] if base.startswith("/account") else owner_of(q)

    def chave_da_conta(user: dict, body: TarefaIn) -> dict:
        if not body.key_id:
            raise HTTPException(422, {"code": "key_required", "message": "escolha a chave que paga a tarefa"})
        own_key(user, body.key_id)
        key = load_key("k.id=?", body.key_id)
        if key is None:
            raise HTTPException(403, {"code": "key_inactive"})
        return key

    rotas("/v1/tarefas", require_key, [], lambda key, body: key)
    rotas("/account/tarefas", current_user, [Depends(csrf)], chave_da_conta)
    return tar
