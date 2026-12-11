"""Authenticated SiftingIO REST adapter for FX and commodity market data.

Credentials are read only from SIFTINGIO_API_KEY. This module is read-only:
it never places orders or accesses broker accounts.
"""
from __future__ import annotations

import gzip
import json
import os
import time
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from silent_edge_ai.models import Candle

BASE_URL = "https://api.sifting.io"
SYMBOLS = {
    "EUR/USD": ("forex", "EURUSD"),
    "GBP/USD": ("forex", "GBPUSD"),
    "USD/JPY": ("forex", "USDJPY"),
    "XAU/USD": ("commodities", "XAUUSD"),
    "XAG/USD": ("commodities", "XAGUSD"),
}
INTERVALS = frozenset({"1m", "5m", "15m", "1h"})
INTERVAL_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}


class SiftingIOMarketDataError(RuntimeError):
    """Raised when SiftingIO data is unavailable or invalid."""


class SiftingIOClient:
    """Small authenticated REST client; API key is never stored on disk."""

    def __init__(
        self, api_key: str | None = None, *, timeout: float = 20.0,
        request_interval: float = 1.05, rate_limit_retries: int = 3,
    ):
        key = api_key or os.environ.get("SIFTINGIO_API_KEY")
        if not key:
            raise SiftingIOMarketDataError("SIFTINGIO_API_KEY is not configured")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if request_interval < 0 or rate_limit_retries < 0:
            raise ValueError("request_interval and rate_limit_retries cannot be negative")
        self._api_key = key
        self.timeout = timeout
        self.request_interval = request_interval
        self.rate_limit_retries = rate_limit_retries
        self._last_request_at = 0.0

    @staticmethod
    def provider_symbol(symbol: str) -> tuple[str, str]:
        try:
            return SYMBOLS[symbol.upper()]
        except KeyError as exc:
            raise ValueError(f"Unsupported SiftingIO symbol: {symbol}") from exc

    def _get(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        query = urlencode(params)
        request = Request(
            f"{BASE_URL}{path}?{query}",
            headers={
                "X-API-Key": self._api_key,
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
                "User-Agent": "SILENT-EDGE-AI/0.1",
            },
        )
        for attempt in range(self.rate_limit_retries + 1):
            wait = self.request_interval - (time.monotonic() - self._last_request_at)
            if wait > 0:
                time.sleep(wait)
            self._last_request_at = time.monotonic()
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    raw = response.read()
                    if response.headers.get("Content-Encoding", "").lower() == "gzip":
                        raw = gzip.decompress(raw)
                    payload = json.loads(raw.decode("utf-8"))
            except HTTPError as exc:
                if exc.code in (429, 500, 502, 503, 504):
                    if attempt >= self.rate_limit_retries:
                        category = "rate limit" if exc.code == 429 else "temporary server failure"
                        raise SiftingIOMarketDataError(
                            f"SiftingIO {category} (HTTP {exc.code}) for {path} after retries"
                        ) from exc
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    try:
                        delay = max(1.0, float(retry_after)) if retry_after else 2.0 ** attempt
                    except (TypeError, ValueError):
                        delay = 2.0 ** attempt
                    time.sleep(min(delay, 30.0))
                    continue
                if exc.code in (401, 403):
                    detail = "authentication or market entitlement rejected"
                else:
                    detail = f"HTTP {exc.code}"
                raise SiftingIOMarketDataError(f"SiftingIO {detail} for {path}") from exc
            except (URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise SiftingIOMarketDataError(
                    f"SiftingIO request failed for {path}: {exc}"
                ) from exc
            if not isinstance(payload, dict):
                raise SiftingIOMarketDataError("SiftingIO response must be a JSON object")
            return payload
        raise SiftingIOMarketDataError(f"SiftingIO request failed for {path}")

    def historical_candles(
        self,
        symbol: str,
        interval: str,
        *,
        start: datetime,
        end: datetime | None = None,
        limit: int = 2000,
        max_pages: int = 5,
    ) -> list[Candle]:
        market, ticker = self.provider_symbol(symbol)
        if interval not in INTERVALS:
            raise ValueError(f"Unsupported SiftingIO interval: {interval}")
        if start.tzinfo is None or (end is not None and end.tzinfo is None):
            raise ValueError("start and end must be timezone-aware")
        if not 1 <= limit <= 2000 or max_pages < 1:
            raise ValueError("limit must be 1..2000 and max_pages must be positive")
        path = f"/v1/hist/{market}/{ticker}/bars"
        params = {
            "start": start.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "interval": interval,
            "limit": str(limit),
            "order": "desc",
        }
        if end is not None:
            params["end"] = end.astimezone(UTC).isoformat().replace("+00:00", "Z")
        rows: list[Candle] = []
        cursor: str | None = None
        for _ in range(max_pages):
            if cursor:
                params["cursor"] = cursor
            payload = self._get(path, params)
            data = payload.get("data")
            meta = payload.get("meta", {})
            if not isinstance(data, list) or not isinstance(meta, dict):
                raise SiftingIOMarketDataError("Invalid SiftingIO historical response envelope")
            for bar in data:
                try:
                    stamp = datetime.fromtimestamp(int(bar["t"]) / 1000, tz=UTC)
                    values = [float(bar[k]) for k in ("o", "h", "l", "c")]
                    volume = float(bar.get("v", 0) or 0)
                    if not all(isfinite(v) for v in (*values, volume)):
                        raise ValueError("non-finite OHLCV")
                    rows.append(Candle(
                        timestamp=stamp, open=values[0], high=values[1],
                        low=values[2], close=values[3], volume=max(0.0, volume),
                    ))
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise SiftingIOMarketDataError("Invalid bar in SiftingIO response") from exc
            cursor = meta.get("next_cursor")
            if not cursor:
                break
        unique = {c.timestamp: c for c in rows}
        return [unique[t] for t in sorted(unique)]

    @staticmethod
    def aggregate_minutes(minutes: list[Candle], interval_seconds: int) -> list[Candle]:
        """Aggregate only complete, consecutive minute candles on UTC boundaries."""
        if interval_seconds not in (300, 900):
            raise ValueError("interval_seconds must be 300 or 900")
        by_time = {int(c.timestamp.timestamp()): c for c in minutes}
        result: list[Candle] = []
        for stamp in sorted(by_time):
            if stamp % interval_seconds:
                continue
            count = interval_seconds // 60
            group = [by_time.get(stamp + offset * 60) for offset in range(count)]
            if any(c is None for c in group):
                continue
            bars = [c for c in group if c is not None]
            result.append(Candle(
                timestamp=bars[0].timestamp,
                open=bars[0].open,
                high=max(c.high for c in bars),
                low=min(c.low for c in bars),
                close=bars[-1].close,
                volume=sum(c.volume for c in bars),
            ))
        return result

    @staticmethod
    def derive_four_hour(hourly: list[Candle]) -> list[Candle]:
        """Aggregate only four consecutive UTC hourly candles on 4h boundaries."""
        by_time = {int(c.timestamp.timestamp()): c for c in hourly}
        result = []
        for stamp in sorted(by_time):
            if stamp % 14400:
                continue
            group = [by_time.get(stamp + offset * 3600) for offset in range(4)]
            if any(c is None for c in group):
                continue
            bars = [c for c in group if c is not None]
            result.append(Candle(
                timestamp=bars[0].timestamp,
                open=bars[0].open,
                high=max(c.high for c in bars),
                low=min(c.low for c in bars),
                close=bars[-1].close,
                volume=sum(c.volume for c in bars),
            ))
        return result

    def candles_by_timeframe(
        self, symbol: str, *, minimum: int = 200, lookback_days: int = 365,
        page_limit: int = 2000, max_pages: int = 5,
    ) -> dict[str, list[Candle]]:
        if minimum < 200:
            raise ValueError("minimum cannot be below 200 (EMA200 context)")
        end = datetime.now(UTC)
        start = end - timedelta(days=lookback_days)
        # Build 5m bars from the finer 1m history. Some FX/metals feeds return
        # fewer than 200 native 5m bars even when deeper minute history exists.
        minute = self.historical_candles(symbol, "1m", start=start, end=end, limit=page_limit, max_pages=max_pages)
        five = self.aggregate_minutes(minute, 300)
        if len(five) < minimum:
            # Some commodity feeds have thinner 1m coverage than native 5m bars.
            native_five = self.historical_candles(
                symbol, "5m", start=start, end=end, limit=page_limit, max_pages=max_pages
            )
            if len(native_five) > len(five):
                five = native_five
        fifteen = self.historical_candles(symbol, "15m", start=start, end=end, limit=page_limit, max_pages=max_pages)
        hourly = self.historical_candles(symbol, "1h", start=start, end=end, limit=page_limit, max_pages=max_pages)
        four = self.derive_four_hour(hourly)
        result = {"5m": five, "15m": fifteen, "1h": hourly, "4h": four}
        insufficient = {tf: len(bars) for tf, bars in result.items() if len(bars) < minimum}
        if insufficient:
            raise SiftingIOMarketDataError(
                f"{symbol}: insufficient closed history (need {minimum} each): {insufficient}"
            )
        return result
