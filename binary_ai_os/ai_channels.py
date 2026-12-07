"""Canais de uma IA: Telegram, WhatsApp (Cloud API da Meta), Slack, e-mail (IMAP/SMTP) e webhook.

Cada canal recebe mensagens num webhook público (/hooks/{ia}/{canal}) com verificação de origem
(segredo do Telegram, assinatura HMAC da Meta e do Slack, segredo do webhook), responde com a
própria IA (AiHub.reply, com memória curta por conversa) e envia a resposta pelo canal.
O e-mail é lido por IMAP a cada minuto e respondido por SMTP.

Segredos ficam no secrets.json da IA (0600) e nunca voltam pela API.
"""

from __future__ import annotations

import email
import email.utils
import hashlib
import hmac
import imaplib
import ipaddress
import json
import secrets
import smtplib
import socket
import threading
import time
from email.message import EmailMessage
from urllib.parse import urlparse

import httpx

GRAPH = "https://graph.facebook.com/v21.0"
CHANNELS = {
    "telegram": {"label": "Telegram", "secret": ["bot_token"], "public": []},
    "whatsapp": {"label": "WhatsApp (Cloud API)", "secret": ["access_token", "app_secret"], "public": ["phone_number_id"]},
    "slack": {"label": "Slack", "secret": ["bot_token", "signing_secret"], "public": []},
    "email": {"label": "E-mail", "secret": ["password"],
              "public": ["imap_host", "imap_port", "smtp_host", "smtp_port", "username", "from_address"]},
    "webhook": {"label": "Webhook (HTTP)", "secret": [], "public": []},
}
MEMORY_TURNS = 10


def safe_public_url(url: str) -> str | None:
    """Erro se a URL apontar para rede interna (evita a ferramenta virar ponte para o servidor)."""
    try:
        u = urlparse(url)
    except ValueError:
        return "URL inválida"
    if u.scheme not in ("https", "http") or not u.hostname:
        return "use http(s)://"
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except OSError:
        return "host não encontrado"
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return "endereço interno não é permitido"
    return None


class Channels:
    def __init__(self, hub):
        self.hub = hub
        self.http = httpx.Client(timeout=30)
        self._stop = threading.Event()
        self._mail_thread: threading.Thread | None = None

    # ---------------------------------------------------------- configuração
    def public(self, root: str) -> dict:
        c, sec = self.hub.cfg(root), self.hub.secrets(root).get("channels", {})
        out = {}
        for ch, meta in CHANNELS.items():
            pub = c["integrations"].get(ch, {})
            have = sec.get(ch, {})
            out[ch] = {"label": meta["label"], "enabled": pub.get("enabled", False),
                       "config": {k: pub.get("config", {}).get(k) for k in meta["public"]},
                       "secrets": {k: bool(have.get(k)) for k in meta["secret"]},
                       "verify_token": pub.get("verify_token"), "events": pub.get("events", 0),
                       "last_event": pub.get("last_event"), "last_error": pub.get("last_error")}
            if ch == "webhook":
                out[ch]["secrets"] = {"hook_secret": bool(have.get("hook_secret"))}
        return out

    def configure(self, root: str, ch: str, enabled: bool, config: dict, hook_base: str) -> dict:
        if ch not in CHANNELS:
            raise KeyError(ch)
        meta = CHANNELS[ch]
        c, allsec = self.hub.cfg(root), self.hub.secrets(root)
        sec = allsec.setdefault("channels", {}).setdefault(ch, {})
        pub = c["integrations"].setdefault(ch, {})
        pub.setdefault("config", {})
        for k in meta["public"]:
            if k in config and config[k] not in (None, ""):
                pub["config"][k] = str(config[k])[:200]
        for k in meta["secret"]:
            if config.get(k):  # vazio mantém o que já está salvo
                sec[k] = str(config[k])[:4000]
        if ch == "whatsapp":
            pub.setdefault("verify_token", "bxv_" + secrets.token_urlsafe(12))
        if ch == "webhook":
            sec.setdefault("hook_secret", "bxh_" + secrets.token_urlsafe(20))
        if ch == "telegram":
            sec.setdefault("webhook_secret", secrets.token_urlsafe(24))
        pub["enabled"] = enabled
        pub["last_error"] = None
        missing = [k for k in meta["secret"] if not sec.get(k)] + [k for k in meta["public"] if not pub["config"].get(k)]
        if enabled and missing:
            raise ValueError("faltam: " + ", ".join(missing))
        self.hub.save_secrets(root, allsec)
        self.hub.save_cfg(root, c)
        info = {"webhook_url": f"{hook_base}/hooks/{root}/{ch}"}
        if enabled and ch == "telegram":
            info["setup"] = self._telegram_set_webhook(root, info["webhook_url"])
        if ch == "webhook":
            info["hook_secret"] = sec["hook_secret"]  # o dono precisa dele para chamar o webhook
        return info

    def disable(self, root: str, ch: str) -> None:
        c, allsec = self.hub.cfg(root), self.hub.secrets(root)
        if ch == "telegram" and allsec.get("channels", {}).get("telegram", {}).get("bot_token"):
            try:
                self.http.post(f"https://api.telegram.org/bot{allsec['channels']['telegram']['bot_token']}/deleteWebhook")
            except httpx.HTTPError:
                pass
        allsec.get("channels", {}).pop(ch, None)
        c["integrations"].pop(ch, None)
        self.hub.save_secrets(root, allsec)
        self.hub.save_cfg(root, c)

    def test(self, root: str, ch: str) -> dict:
        sec = self.hub.secrets(root).get("channels", {}).get(ch, {})
        pub = self.hub.cfg(root)["integrations"].get(ch, {}).get("config", {})
        try:
            if ch == "telegram":
                r = self.http.get(f"https://api.telegram.org/bot{sec['bot_token']}/getMe").json()
                return {"ok": r.get("ok", False), "detail": (r.get("result") or {}).get("username") or r.get("description")}
            if ch == "slack":
                r = self.http.post("https://slack.com/api/auth.test",
                                   headers={"authorization": f"Bearer {sec['bot_token']}"}).json()
                return {"ok": r.get("ok", False), "detail": r.get("team") or r.get("error")}
            if ch == "whatsapp":
                r = self.http.get(f"{GRAPH}/{pub['phone_number_id']}", headers={"authorization": f"Bearer {sec['access_token']}"})
                j = r.json()
                return {"ok": r.status_code == 200, "detail": j.get("display_phone_number") or (j.get("error") or {}).get("message")}
            if ch == "email":
                with imaplib.IMAP4_SSL(pub["imap_host"], int(pub.get("imap_port") or 993), timeout=20) as m:
                    m.login(pub["username"], sec["password"])
                with smtplib.SMTP_SSL(pub["smtp_host"], int(pub.get("smtp_port") or 465), timeout=20) as s:
                    s.login(pub["username"], sec["password"])
                return {"ok": True, "detail": "IMAP e SMTP aceitaram o login"}
            if ch == "webhook":
                return {"ok": bool(sec.get("hook_secret")), "detail": "pronto para receber POST"}
        except KeyError as e:
            return {"ok": False, "detail": f"falta {e.args[0]}"}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "detail": f"{type(e).__name__}: {str(e)[:160]}"}
        return {"ok": False, "detail": "canal desconhecido"}

    # ------------------------------------------------------------- conversa
    def _note(self, root: str, ch: str, error: str | None = None) -> None:
        c = self.hub.cfg(root)
        pub = c["integrations"].setdefault(ch, {})
        pub["events"] = pub.get("events", 0) + 1
        pub["last_event"] = time.time()
        pub["last_error"] = error
        self.hub.save_cfg(root, c)

    def converse(self, root: str, ch: str, thread: str, text: str) -> str:
        """Resposta da IA com memória curta por conversa (por canal e por chat)."""
        key = hashlib.sha256(f"{ch}:{thread}".encode()).hexdigest()[:24]
        f = self.hub.dir(root) / "memory" / f"{key}.json"
        f.parent.mkdir(exist_ok=True)
        try:
            hist = json.loads(f.read_text())
        except (OSError, ValueError):
            hist = []
        hist.append({"role": "user", "content": text[:4000]})
        out = self.hub.reply(root, hist[-MEMORY_TURNS * 2:])
        hist.append({"role": "assistant", "content": out["content"][:4000]})
        f.write_text(json.dumps(hist[-MEMORY_TURNS * 2:], ensure_ascii=False))
        return out["content"] or "…"

    def enabled(self, root: str, ch: str) -> tuple[dict, dict]:
        pub = self.hub.cfg(root)["integrations"].get(ch, {})
        if not pub.get("enabled"):
            raise PermissionError(ch)
        return pub, self.hub.secrets(root).get("channels", {}).get(ch, {})

    # ------------------------------------------------------------- telegram
    def _telegram_set_webhook(self, root: str, url: str) -> dict:
        sec = self.hub.secrets(root)["channels"]["telegram"]
        try:
            r = self.http.post(f"https://api.telegram.org/bot{sec['bot_token']}/setWebhook",
                               json={"url": url, "secret_token": sec["webhook_secret"], "allowed_updates": ["message"]})
            j = r.json()
            return {"ok": j.get("ok", False), "detail": j.get("description")}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "detail": type(e).__name__}

    def telegram_check(self, root: str, header_secret: str | None) -> bool:
        _, sec = self.enabled(root, "telegram")
        return bool(header_secret) and hmac.compare_digest(sec.get("webhook_secret", ""), header_secret)

    def telegram_handle(self, root: str, update: dict) -> None:
        _, sec = self.enabled(root, "telegram")
        msg = update.get("message") or {}
        text, chat = msg.get("text"), (msg.get("chat") or {}).get("id")
        if not text or chat is None:
            return
        try:
            reply = self.converse(root, "telegram", str(chat), text)
            self.http.post(f"https://api.telegram.org/bot{sec['bot_token']}/sendMessage",
                           json={"chat_id": chat, "text": reply[:4000], "reply_to_message_id": msg.get("message_id")})
            self._note(root, "telegram")
        except Exception as e:  # noqa: BLE001
            self._note(root, "telegram", f"{type(e).__name__}")

    # ------------------------------------------------------------- whatsapp
    def whatsapp_verify(self, root: str, mode: str | None, token: str | None) -> bool:
        pub, _ = self.enabled(root, "whatsapp")
        return mode == "subscribe" and bool(token) and hmac.compare_digest(pub.get("verify_token", ""), token)

    def whatsapp_signature_ok(self, root: str, body: bytes, sig: str | None) -> bool:
        _, sec = self.enabled(root, "whatsapp")
        want = "sha256=" + hmac.new(sec["app_secret"].encode(), body, hashlib.sha256).hexdigest()
        return bool(sig) and hmac.compare_digest(want, sig)

    def whatsapp_handle(self, root: str, payload: dict) -> None:
        pub, sec = self.enabled(root, "whatsapp")
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                for m in (change.get("value") or {}).get("messages", []) or []:
                    if m.get("type") != "text":
                        continue
                    try:
                        reply = self.converse(root, "whatsapp", m["from"], m["text"]["body"])
                        self.http.post(f"{GRAPH}/{pub['config']['phone_number_id']}/messages",
                                       headers={"authorization": f"Bearer {sec['access_token']}"},
                                       json={"messaging_product": "whatsapp", "to": m["from"], "type": "text",
                                             "text": {"body": reply[:4000]}, "context": {"message_id": m.get("id")}})
                        self._note(root, "whatsapp")
                    except Exception as e:  # noqa: BLE001
                        self._note(root, "whatsapp", type(e).__name__)

    # ---------------------------------------------------------------- slack
    def slack_signature_ok(self, root: str, body: bytes, ts: str | None, sig: str | None) -> bool:
        _, sec = self.enabled(root, "slack")
        if not ts or not sig or abs(time.time() - int(ts)) > 300:
            return False
        want = "v0=" + hmac.new(sec["signing_secret"].encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, sig)

    def slack_handle(self, root: str, payload: dict) -> None:
        _, sec = self.enabled(root, "slack")
        ev = payload.get("event") or {}
        if ev.get("bot_id") or ev.get("subtype"):
            return
        if not (ev.get("type") == "app_mention" or (ev.get("type") == "message" and ev.get("channel_type") == "im")):
            return
        import re as _re

        text = _re.sub(r"<@[A-Z0-9]+>", "", ev.get("text") or "").strip()
        if not text:
            return
        try:
            thread = ev.get("thread_ts") or ev.get("ts")
            reply = self.converse(root, "slack", f"{ev.get('channel')}:{thread}", text)
            self.http.post("https://slack.com/api/chat.postMessage", headers={"authorization": f"Bearer {sec['bot_token']}"},
                           json={"channel": ev["channel"], "text": reply[:3900], "thread_ts": thread})
            self._note(root, "slack")
        except Exception as e:  # noqa: BLE001
            self._note(root, "slack", type(e).__name__)

    # -------------------------------------------------------------- webhook
    def webhook_ok(self, root: str, presented: str | None) -> bool:
        _, sec = self.enabled(root, "webhook")
        return bool(presented) and hmac.compare_digest(sec.get("hook_secret", ""), presented)

    # ---------------------------------------------------------------- email
    def start_mail(self, roots) -> None:
        if self._mail_thread and self._mail_thread.is_alive():
            return

        def loop():
            while not self._stop.wait(60):
                for root in list(roots()):
                    try:
                        if self.hub.cfg(root)["integrations"].get("email", {}).get("enabled"):
                            self.mail_poll(root)
                    except Exception:  # noqa: BLE001 — um canal com erro não para os outros
                        continue

        self._mail_thread = threading.Thread(target=loop, daemon=True, name="ai-email")
        self._mail_thread.start()

    def mail_poll(self, root: str) -> int:
        pub, sec = self.enabled(root, "email")
        cfg = pub.get("config", {})
        n = 0
        try:
            with imaplib.IMAP4_SSL(cfg["imap_host"], int(cfg.get("imap_port") or 993), timeout=30) as m:
                m.login(cfg["username"], sec["password"])
                m.select("INBOX")
                _, ids = m.search(None, "UNSEEN")
                for i in ids[0].split()[:20]:
                    _, data = m.fetch(i, "(RFC822)")
                    msg = email.message_from_bytes(data[0][1])
                    sender = email.utils.parseaddr(msg.get("Reply-To") or msg.get("From"))[1]
                    if not sender or sender.lower() == (cfg.get("from_address") or cfg["username"]).lower():
                        continue
                    body = ""
                    for part in msg.walk() if msg.is_multipart() else [msg]:
                        if part.get_content_type() == "text/plain":
                            body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                            break
                    body = body.split("\n> ")[0].strip()[:6000]
                    if not body:
                        continue
                    reply = self.converse(root, "email", sender, f"Assunto: {msg.get('Subject', '')}\n\n{body}")
                    out = EmailMessage()
                    out["From"] = cfg.get("from_address") or cfg["username"]
                    out["To"] = sender
                    subj = msg.get("Subject", "")
                    out["Subject"] = subj if subj.lower().startswith("re:") else f"Re: {subj}"
                    if msg.get("Message-ID"):
                        out["In-Reply-To"] = msg["Message-ID"]
                        out["References"] = msg["Message-ID"]
                    out.set_content(reply)
                    with smtplib.SMTP_SSL(cfg["smtp_host"], int(cfg.get("smtp_port") or 465), timeout=30) as s:
                        s.login(cfg["username"], sec["password"])
                        s.send_message(out)
                    n += 1
            if n:
                self._note(root, "email")
        except Exception as e:  # noqa: BLE001
            self._note(root, "email", type(e).__name__)
        return n
