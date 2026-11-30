"""Pengirim Telegram: potong HTML aman <= 4096, retry terbatas, fallback plain-text, sensor rahasia di log."""

from __future__ import annotations

import logging
import os
import re
import time

import requests

from xaubot.data.twelvedata import create_http_session, redact

log = logging.getLogger(__name__)
TELEGRAM_LIMIT = 4096
_TAG_RE = re.compile(r"<(/?)([a-zA-Z]+)[^>]*>")


def truncate_html(text: str, limit: int = TELEGRAM_LIMIT - 10) -> str:
    """Memotong pesan tanpa merusak tag HTML (tag yang terbuka ditutup kembali)."""
    if len(text) <= limit:
        return text
    suffix = "\n…"
    cut = text[: limit - len(suffix) - 40]
    # Jangan berhenti di tengah tag atau entitas
    last_lt, last_gt = cut.rfind("<"), cut.rfind(">")
    if last_lt > last_gt:
        cut = cut[:last_lt]
    last_amp, last_semi = cut.rfind("&"), cut.rfind(";")
    if last_amp > last_semi:
        cut = cut[:last_amp]
    stack: list[str] = []
    for closing, name in _TAG_RE.findall(cut):
        name = name.lower()
        if closing:
            if stack and stack[-1] == name:
                stack.pop()
        else:
            stack.append(name)
    return cut + suffix + "".join(f"</{t}>" for t in reversed(stack))


class TelegramSender:
    def __init__(
        self,
        token: str | None = None,
        chat_id: str | None = None,
        session: requests.Session | None = None,
        max_retries: int = 3,
    ):
        self.token = token or os.getenv("TELEGRAM_TOKEN")
        self.chat_id = chat_id or os.getenv("TELEGRAM_CHAT_ID")
        self.session = session or create_http_session()
        self.max_retries = max_retries

    @property
    def configured(self) -> bool:
        return bool(self.token and self.chat_id)

    def send(self, html_text: str) -> bool:
        if not self.configured:
            log.error("TELEGRAM_TOKEN / TELEGRAM_CHAT_ID belum diset.")
            return False
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        body = truncate_html(html_text)
        payload = {"chat_id": self.chat_id, "text": body, "parse_mode": "HTML", "disable_web_page_preview": True}
        secrets = (self.token, self.chat_id)
        for attempt in range(1, self.max_retries + 1):
            try:
                res = self.session.post(url, json=payload, timeout=12)
                if res.status_code == 200:
                    return True
                log.warning(
                    "Telegram HTTP %s (percobaan %d): %s", res.status_code, attempt, redact(res.text[:200], secrets)
                )
                if res.status_code == 400:
                    plain = {
                        "chat_id": self.chat_id,
                        "text": re.sub(r"<[^>]+>", "", body)[:TELEGRAM_LIMIT],
                        "disable_web_page_preview": True,
                    }
                    return self.session.post(url, json=plain, timeout=12).status_code == 200
                if res.status_code not in (429, 500, 502, 503, 504):
                    return False
            except requests.RequestException as exc:
                log.warning("Error koneksi Telegram (percobaan %d): %s", attempt, redact(exc, secrets))
            if attempt < self.max_retries:
                time.sleep(1.0 * attempt)
        return False
