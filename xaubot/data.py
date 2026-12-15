"""Klien Twelve Data: retry HTTP, cache per interval, jeda antar request, rahasia disensor dari log."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from xaubot.candles import normalize, with_atr

log = logging.getLogger(__name__)

API_URL = "https://api.twelvedata.com/time_series"
SECRET_ENV_NAMES = ("TWELVE_API_KEY", "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID")


def redact(text: object, extra: tuple[str | None, ...] = ()) -> str:
    out = str(text)
    for secret in [os.getenv(n) for n in SECRET_ENV_NAMES] + list(extra):
        if secret:
            out = out.replace(secret, "***")
    return out


def http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=1.0,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],  # POST Telegram tidak diulang otomatis supaya pesan tidak dobel
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


class TwelveData:
    def __init__(
        self,
        api_key: str | None = None,
        session: requests.Session | None = None,
        min_gap_seconds: float = 1.0,
        atr_period: int = 14,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.api_key = api_key
        self.session = session or http_session()
        self.min_gap_seconds = min_gap_seconds
        self.atr_period = atr_period
        self._clock = clock
        self._cache: dict[tuple[str, str], tuple[float, pd.DataFrame]] = {}
        self._last_request = 0.0

    def fetch(self, symbol: str, interval: str, outputsize: int, cache_ttl: int = 0, min_bars: int = 20) -> pd.DataFrame | None:
        """DataFrame OHLC + atr (urut naik, UTC), atau data terakhir yang tersimpan bila request gagal."""
        key = (symbol, interval)
        cached = self._cache.get(key)
        if cache_ttl > 0 and cached and (self._clock() - cached[0]) < cache_ttl:
            return cached[1].copy()
        api_key = self.api_key or os.getenv("TWELVE_API_KEY")
        if not api_key:
            log.error("TWELVE_API_KEY belum diset.")
            return self._stale(key)
        if self._last_request > 0:
            wait = self.min_gap_seconds - (self._clock() - self._last_request)
            if wait > 0:
                time.sleep(wait)
        self._last_request = self._clock()
        params = {"symbol": symbol, "interval": interval, "outputsize": outputsize, "timezone": "UTC", "apikey": api_key}
        try:
            resp = self.session.get(API_URL, params=params, timeout=15)
            if resp.status_code != 200:
                log.warning("Twelve Data HTTP %s (%s): %s", resp.status_code, interval, redact(resp.text[:200], (api_key,)))
                return self._stale(key)
            payload = resp.json()
            if "values" not in payload:
                log.warning("Twelve Data error (%s): %s", interval, redact(payload.get("message", "?"), (api_key,)))
                return self._stale(key)
            df = normalize(pd.DataFrame(payload["values"]))
            if len(df) < min_bars:
                log.warning("Data %s terlalu sedikit (%d candle).", interval, len(df))
                return self._stale(key)
            df = with_atr(df, self.atr_period)
            self._cache[key] = (self._clock(), df.copy())
            return df
        except Exception as exc:  # jaringan / JSON rusak
            log.warning("Gagal mengambil data %s: %s", interval, redact(exc, (api_key,)))
            return self._stale(key)

    def _stale(self, key: tuple[str, str]) -> pd.DataFrame | None:
        cached = self._cache.get(key)
        return cached[1].copy() if cached else None
