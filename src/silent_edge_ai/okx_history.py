"""Read-only OKX REST history adapter for closed spot candles.

Only confirmed candles are returned. This history bootstrap is intended to pair
with the public OKX trade WebSocket; no credentials or order permissions exist.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from math import isfinite
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from typing import Any
from urllib.request import Request, urlopen

from silent_edge_ai.models import Candle

OKX_HISTORY_URL = "https://www.okx.com/api/v5/market/history-candles"
OKX_HISTORY_INSTRUMENTS = {
    "BTC/USDT": "BTC-USDT",
    "ETH/USDT": "ETH-USDT",
    "SOL/USDT": "SOL-USDT",
}
OKX_HISTORY_BARS = {"5m", "15m", "1H", "4H"}
TIMEFRAME_TO_BAR = {"5m": "5m", "15m": "15m", "1h": "1H", "4h": "4H"}


class OKXHistoryError(RuntimeError):
    """Raised when OKX historical market data is unavailable or invalid."""


def parse_okx_history(payload: dict[str, Any]) -> list[Candle]:
    """Parse OKX history-candles response, retaining confirmed rows only."""
    if not isinstance(payload, dict):
        raise OKXHistoryError("OKX history response must be an object")
    if payload.get("code") != "0":
        raise OKXHistoryError(
            f"OKX history API error {payload.get('code', 'unknown')}: "
            f"{payload.get('msg', 'no message')}"
        )
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise OKXHistoryError("OKX history response data must be a list")
    candles: dict[int, Candle] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 9:
            raise OKXHistoryError("OKX returned a malformed history candle")
        try:
            timestamp_ms = int(row[0])
            values = [float(row[index]) for index in range(1, 5)]
            volume = float(row[5])
            confirmed = row[8] == "1"
            if timestamp_ms <= 0 or not all(isfinite(value) for value in (*values, volume)):
                raise ValueError("non-finite or invalid candle values")
            if volume < 0 or values[0] <= 0 or values[1] <= 0 or values[2] <= 0 or values[3] <= 0:
                raise ValueError("non-positive OHLC or negative volume")
            if values[2] > min(values[0], values[3]) or values[1] < max(values[0], values[3]) or values[2] > values[1]:
                raise ValueError("inconsistent OHLC range")
            if confirmed:
                candles[timestamp_ms] = Candle.from_epoch(
                    timestamp_ms / 1000,
                    open=values[0],
                    high=values[1],
                    low=values[2],
                    close=values[3],
                    volume=volume,
                )
        except (TypeError, ValueError, OverflowError) as exc:
            raise OKXHistoryError("Invalid OKX history candle") from exc
    return [candles[key] for key in sorted(candles)]


class OKXPublicHistoryClient:
    """Fetch confirmed OHLC candles from the public OKX REST API."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 15.0,
        json_fetcher: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.timeout_seconds = timeout_seconds
        self._json_fetcher = json_fetcher or self._fetch_json

    def _fetch_json(self, url: str) -> dict[str, Any]:
        request = Request(url, headers={"User-Agent": "SILENT-EDGE-AI/0.1"})
        try:
            with urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise OKXHistoryError(f"Unable to retrieve OKX history: {exc}") from exc
        if not isinstance(payload, dict):
            raise OKXHistoryError("OKX returned an unexpected response format")
        return payload

    def candles(self, symbol: str, timeframe: str, *, limit: int = 300) -> list[Candle]:
        """Fetch up to 300 most recent confirmed candles for a supported pair."""
        try:
            instrument = OKX_HISTORY_INSTRUMENTS[symbol.upper()]
        except KeyError as exc:
            raise ValueError(f"Unsupported OKX history symbol: {symbol}") from exc
        try:
            bar = TIMEFRAME_TO_BAR[timeframe]
        except KeyError as exc:
            raise ValueError(f"Unsupported OKX history timeframe: {timeframe}") from exc
        if not 1 <= limit <= 300:
            raise ValueError("limit must be between 1 and 300")
        query = urlencode({"instId": instrument, "bar": bar, "limit": str(limit)})
        payload = self._json_fetcher(f"{OKX_HISTORY_URL}?{query}")
        candles = parse_okx_history(payload)
        return candles[-limit:]

    def candles_by_timeframe(
        self, symbol: str, *, minimum: int = 200, limit: int = 300
    ) -> dict[str, list[Candle]]:
        """Bootstrap all four analysis timeframes from confirmed OHLC history."""
        if minimum < 200:
            raise ValueError("minimum cannot be below 200 for EMA200 context")
        if not minimum <= limit <= 300:
            raise ValueError("limit must be >= minimum and <= 300")
        result = {
            timeframe: self.candles(symbol, timeframe, limit=limit)
            for timeframe in ("5m", "15m", "1h", "4h")
        }
        insufficient = {
            timeframe: len(rows)
            for timeframe, rows in result.items()
            if len(rows) < minimum
        }
        if insufficient:
            raise OKXHistoryError(
                f"{symbol}: insufficient confirmed history (need {minimum} each): "
                f"{insufficient}"
            )
        return result
