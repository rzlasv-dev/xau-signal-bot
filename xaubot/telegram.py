"""Kirim pesan Telegram: potong HTML aman (<= 4096), retry terbatas, cadangan teks polos, rahasia disensor."""

from __future__ import annotations

import logging
import os
import re
import time

import requests

from xaubot.data import http_session, redact

log = logging.getLogger(__name__)
LIMIT = 4096
_TAG = re.compile(r"<(/?)([a-zA-Z]+)[^>]*>")


def truncate_html(text: str, limit: int = LIMIT - 10) -> str:
    if len(text) <= limit:
        return text
    cut = text[: limit - 50]
    if cut.rfind("<") > cut.rfind(">"):
        cut = cut[: cut.rfind("<")]
    if cut.rfind("&") > cut.rfind(";"):
        cut = cut[: cut.rfind("&")]
    stack: list[str] = []
    for closing, name in _TAG.findall(cut):
        if closing:
            if stack and stack[-1] == name.lower():
                stack.pop()
        else:
            stack.append(name.lower())
    return cut + "\n…" + "".join(f"</{t}>" for t in reversed(stack))


class Telegram:
    def __init__(self, token: str | None = None, chat_id: str | None = None, session: requests.Session | None = None, retries: int = 3):
        self.token = token or os.getenv("TELEGRAM_TOKEN")
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        self.session = session or http_session()
        self.retries = retries

    def send(self, html_text: str) -> bool:
        if not (self.token and self.chat_id):
            log.error("TELEGRAM_TOKEN / TELEGRAM_CHAT_ID belum diset.")
            return False
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        body = truncate_html(html_text)
        secrets = (self.token, self.chat_id)
        for attempt in range(1, self.retries + 1):
            try:
                res = self.session.post(
                    url, json={"chat_id": self.chat_id, "text": body, "parse_mode": "HTML", "disable_web_page_preview": True}, timeout=12
                )
                if res.status_code == 200:
                    return True
                log.warning("Telegram HTTP %s (percobaan %d): %s", res.status_code, attempt, redact(res.text[:200], secrets))
                if res.status_code == 400:  # format HTML ditolak -> kirim teks polos sekali
                    plain = re.sub(r"<[^>]+>", "", body)[:LIMIT]
                    return self.session.post(url, json={"chat_id": self.chat_id, "text": plain}, timeout=12).status_code == 200
                if res.status_code not in (429, 500, 502, 503, 504):
                    return False
            except requests.RequestException as exc:
                log.warning("Koneksi Telegram gagal (percobaan %d): %s", attempt, redact(exc, secrets))
            if attempt < self.retries:
                time.sleep(attempt)
        return False
