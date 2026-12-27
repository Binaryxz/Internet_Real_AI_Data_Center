"""Avisos do dono: manda o link de aprovação/assinatura por WhatsApp ou e-mail.

Quando o agente propõe uma ação no mundo real (enviar cripto, gastar no cartão, contratar humano,
escalar), o dono recebe um link e aprova/assina de onde estiver — sem precisar abrir o console logado.
O link carrega o token secreto do próprio pedido (magic link) e só serve para aquele.

Mesmo motor do console do Polímata (binary_ai_os/notify.py), replicado aqui para não acoplar os serviços.
Config e segredos ficam na conta (SQLite), nunca no git; a API nunca devolve o segredo em claro.
"""
from __future__ import annotations

import smtplib
import time
from email.message import EmailMessage

import httpx
from fastapi import Depends, FastAPI, HTTPException

GRAPH = "https://graph.facebook.com/v21.0"
COLS = ["channel", "base_url", "wa_phone", "wa_token", "wa_to",
        "em_host", "em_port", "em_user", "em_pass", "em_from", "em_to"]
SECRET = {"wa_token", "em_pass"}


class NotifyError(Exception):
    """Falha ao enviar."""


def _get(store, uid: str) -> dict:
    row = store.q(f"SELECT {','.join(COLS)} FROM owner_notify WHERE user_id=?", (uid,))
    return dict(zip(COLS, row[0])) if row else {}


def ready(store, uid: str) -> bool:
    c = _get(store, uid)
    ch = c.get("channel")
    if ch == "whatsapp":
        return bool(c.get("wa_phone") and c.get("wa_token") and c.get("wa_to"))
    if ch == "email":
        return bool(c.get("em_host") and c.get("em_user") and c.get("em_pass") and c.get("em_to"))
    return False


def base_url(store, uid: str, fallback: str = "") -> str:
    return (_get(store, uid).get("base_url") or fallback or "").rstrip("/")


def public(store, uid: str) -> dict:
    c = _get(store, uid)
    out = {"channel": c.get("channel") or "off", "base_url": c.get("base_url") or ""}
    for k in COLS:
        if k in ("channel", "base_url"):
            continue
        v = c.get(k)
        out[k] = "********" if (k in SECRET and v) else (v or "")
    out["configured"] = ready(store, uid)
    return out


def set_config(store, uid: str, data: dict) -> dict:
    cur = _get(store, uid)
    merged = dict(cur)
    if "channel" in data:
        merged["channel"] = data.get("channel") or "off"
    if "base_url" in data:
        merged["base_url"] = (data.get("base_url") or "").rstrip("/")
    for k in COLS:
        if k in ("channel", "base_url") or k not in data:
            continue
        v = data.get(k)
        if k in SECRET and (v in (None, "", "********")):
            continue  # mantém o segredo atual
        merged[k] = v
    vals = [uid] + [merged.get(k) for k in COLS] + [time.time()]
    store.q(
        f"INSERT INTO owner_notify (user_id, {','.join(COLS)}, updated) "
        f"VALUES ({','.join(['?'] * (len(COLS) + 2))}) "
        f"ON CONFLICT(user_id) DO UPDATE SET "
        + ", ".join(f"{k}=excluded.{k}" for k in COLS + ["updated"]),
        tuple(vals))
    return public(store, uid)


def send(store, uid: str, subject: str, text: str) -> dict:
    c = _get(store, uid)
    ch = c.get("channel")
    if ch == "whatsapp":
        return _send_whatsapp(c, f"{subject}\n\n{text}")
    if ch == "email":
        return _send_email(c, subject, text)
    raise NotifyError("nenhum canal de aviso configurado")


def _send_whatsapp(c: dict, body: str) -> dict:
    for k in ("wa_phone", "wa_token", "wa_to"):
        if not c.get(k):
            raise NotifyError(f"WhatsApp: falta {k}")
    with httpx.Client(timeout=20) as http:
        r = http.post(
            f"{GRAPH}/{c['wa_phone']}/messages",
            headers={"authorization": f"Bearer {c['wa_token']}"},
            json={"messaging_product": "whatsapp", "to": c["wa_to"], "type": "text",
                  "text": {"body": body[:4000], "preview_url": True}})
    if r.status_code >= 300:
        try:
            msg = (r.json().get("error") or {}).get("message") or r.text[:200]
        except Exception:  # noqa: BLE001
            msg = r.text[:200]
        raise NotifyError(f"WhatsApp: {msg}")
    return {"ok": True, "channel": "whatsapp"}


def _send_email(c: dict, subject: str, text: str) -> dict:
    for k in ("em_host", "em_user", "em_pass", "em_to"):
        if not c.get(k):
            raise NotifyError(f"E-mail: falta {k}")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = c.get("em_from") or c["em_user"]
    msg["To"] = c["em_to"]
    msg.set_content(text)
    try:
        with smtplib.SMTP_SSL(c["em_host"], int(c.get("em_port") or 465), timeout=20) as s:
            s.login(c["em_user"], c["em_pass"])
            s.send_message(msg)
    except Exception as e:  # noqa: BLE001
        raise NotifyError(f"E-mail: {type(e).__name__}: {str(e)[:160]}") from None
    return {"ok": True, "channel": "email"}


def review_link(store, uid: str, rid: str, token: str, fallback: str = "") -> str:
    base = base_url(store, uid, fallback)
    path = f"/account/requests/{rid}/review?t={token}"
    return base + path if base else path


def notify_request(store, uid: str, req: dict, fallback: str = "") -> dict:
    """Melhor esforço: manda o link do pedido ao dono. Nunca levanta."""
    link = review_link(store, uid, req.get("id", ""), req.get("token", ""), fallback)
    if not ready(store, uid):
        return {"sent": False, "reason": "sem canal de aviso configurado", "link": link}
    corpo = (f"Nova ação para aprovar: {req.get('rotulo') or req.get('type')}.\n"
             f"{req.get('resumo', '')}\n\nAprovar/assinar: {link}")
    try:
        r = send(store, uid, "Binary — aprovação pendente", corpo)
        return {"sent": True, "link": link, "channel": r.get("channel")}
    except NotifyError as e:
        return {"sent": False, "reason": str(e), "link": link}


def mount(app: FastAPI, *, store, current_user, csrf) -> None:
    store.q("CREATE TABLE IF NOT EXISTS owner_notify (user_id TEXT PRIMARY KEY, channel TEXT, base_url TEXT, "
            "wa_phone TEXT, wa_token TEXT, wa_to TEXT, em_host TEXT, em_port TEXT, em_user TEXT, em_pass TEXT, "
            "em_from TEXT, em_to TEXT, updated REAL)")

    @app.get("/account/notify")
    def notify_get(user: dict = Depends(current_user)):
        return public(store, user["id"])

    @app.put("/account/notify", dependencies=[Depends(csrf)])
    def notify_put(body: dict, user: dict = Depends(current_user)):
        return set_config(store, user["id"], body or {})

    @app.post("/account/notify/test", dependencies=[Depends(csrf)])
    def notify_test(user: dict = Depends(current_user)):
        try:
            return send(store, user["id"], "Binary — teste",
                        "Teste de aviso do dono. Se você recebeu, está tudo certo.")
        except NotifyError as e:
            raise HTTPException(400, {"code": "notify_failed", "message": str(e)}) from None
