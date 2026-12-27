"""Notificador do dono: manda o link de aprovação/assinatura por WhatsApp ou e-mail.

Quando o agente propõe uma ação no mundo real (contratar humano, enviar cripto, gastar no cartão,
escalar), o dono recebe um link e aprova/rejeita de onde estiver — sem precisar abrir o console com a
chave de admin. O link carrega um token secreto da própria ação (magic link), e só serve para aquela.

Config e segredos ficam num arquivo 0600 em data_dir (`owner_notify.json`), nunca no git. Envio:
- WhatsApp: Cloud API da Meta (graph.facebook.com), texto simples.
- E-mail: SMTP (SSL).
A API nunca devolve os segredos (access_token/senha): só diz se está configurado.
"""
from __future__ import annotations

import json
import os
import smtplib
from email.message import EmailMessage
from pathlib import Path

import httpx

GRAPH = "https://graph.facebook.com/v21.0"
SECRET_KEYS = {"whatsapp": ["access_token"], "email": ["password"]}


class NotifyError(Exception):
    """Falha ao configurar ou enviar."""


class OwnerNotifier:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._http = httpx.Client(timeout=20)

    # ---- persistência ----
    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text())
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, cfg: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(cfg, ensure_ascii=False))
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    # ---- leitura segura (sem segredos) ----
    def public_config(self) -> dict:
        cfg = self._load()
        out = {"channel": cfg.get("channel", "off"), "base_url": cfg.get("base_url", "")}
        for ch, secret in SECRET_KEYS.items():
            c = dict(cfg.get(ch) or {})
            for k in secret:
                if c.get(k):
                    c[k] = "********"  # existe, mas não revela
            out[ch] = c
        out["configured"] = self.ready()
        return out

    def ready(self) -> bool:
        cfg = self._load()
        ch = cfg.get("channel")
        c = cfg.get(ch) or {}
        if ch == "whatsapp":
            return bool(c.get("phone_number_id") and c.get("access_token") and c.get("to"))
        if ch == "email":
            return bool(c.get("smtp_host") and c.get("username") and c.get("password") and c.get("to"))
        return False

    # ---- escrita (mescla, preserva segredo quando vem mascarado/vazio) ----
    def set_config(self, data: dict) -> dict:
        cfg = self._load()
        if "channel" in data:
            cfg["channel"] = data["channel"]
        if "base_url" in data:
            cfg["base_url"] = (data.get("base_url") or "").rstrip("/")
        for ch in ("whatsapp", "email"):
            if ch not in data or not isinstance(data[ch], dict):
                continue
            cur = dict(cfg.get(ch) or {})
            for k, v in data[ch].items():
                if k in SECRET_KEYS.get(ch, []) and (v in (None, "", "********")):
                    continue  # mantém o segredo atual
                cur[k] = v
            cfg[ch] = cur
        self._save(cfg)
        return self.public_config()

    def base_url(self, fallback: str = "") -> str:
        return (self._load().get("base_url") or fallback or "").rstrip("/")

    # ---- envio ----
    def send(self, subject: str, text: str) -> dict:
        cfg = self._load()
        ch = cfg.get("channel")
        if ch == "whatsapp":
            return self._send_whatsapp(cfg.get("whatsapp") or {}, f"{subject}\n\n{text}")
        if ch == "email":
            return self._send_email(cfg.get("email") or {}, subject, text)
        raise NotifyError("nenhum canal de notificação configurado")

    def _send_whatsapp(self, c: dict, body: str) -> dict:
        for k in ("phone_number_id", "access_token", "to"):
            if not c.get(k):
                raise NotifyError(f"WhatsApp: falta {k}")
        r = self._http.post(
            f"{GRAPH}/{c['phone_number_id']}/messages",
            headers={"authorization": f"Bearer {c['access_token']}"},
            json={"messaging_product": "whatsapp", "to": c["to"], "type": "text",
                  "text": {"body": body[:4000], "preview_url": True}},
        )
        ok = r.status_code < 300
        if not ok:
            try:
                msg = (r.json().get("error") or {}).get("message") or r.text[:200]
            except Exception:  # noqa: BLE001
                msg = r.text[:200]
            raise NotifyError(f"WhatsApp: {msg}")
        return {"ok": True, "channel": "whatsapp", "detail": "mensagem enviada"}

    def _send_email(self, c: dict, subject: str, text: str) -> dict:
        for k in ("smtp_host", "username", "password", "to"):
            if not c.get(k):
                raise NotifyError(f"E-mail: falta {k}")
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = c.get("from") or c["username"]
        msg["To"] = c["to"]
        msg.set_content(text)
        try:
            with smtplib.SMTP_SSL(c["smtp_host"], int(c.get("smtp_port") or 465), timeout=20) as s:
                s.login(c["username"], c["password"])
                s.send_message(msg)
        except Exception as e:  # noqa: BLE001
            raise NotifyError(f"E-mail: {type(e).__name__}: {str(e)[:160]}")
        return {"ok": True, "channel": "email", "detail": "e-mail enviado"}
