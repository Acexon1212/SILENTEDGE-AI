"""Public market-data access and normalization.

This module only reads public Kraken OHLC data. It has no account access,
credential handling, or order-placement capability.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from silent_edge_ai.models import Candle

KRAKEN_OHLC_URL = "https://api.kraken.com/0/public/OHLC"
SUPPORTED_INTERVALS = {1, 5, 15, 30, 60, 240, 1440, 10080, 21600}


class MarketDataError(RuntimeError):
    """Raised when public market data cannot be safely retrieved or parsed."""


def parse_kraken_ohlc(payload: dict[str, Any], pair: str) -> list[Candle]:
    """Convert a Kraken OHLC response into validated candles.

    Kraken includes the currently forming candle as the final row. It is
    intentionally excluded so downstream analysis uses closed candles only.
    """
    errors = payload.get("error", [])
    if errors:
        raise MarketDataError(f"Kraken API error: {', '.join(map(str, errors))}")

    result = payload.get("result")
    if not isinstance(result, dict):
        raise MarketDataError("Kraken response is missing its result object")

    pair_key = next((key for key in result if key != "last"), None)
    if pair_key is None:
        raise MarketDataError("Kraken response contains no OHLC pair data")

    rows = result[pair_key]
    if not isinstance(rows, list):
        raise MarketDataError("Kraken OHLC data is not a list")

    candles: list[Candle] = []
    for row in rows[:-1]:
        if not isinstance(row, list) or len(row) < 7:
            raise MarketDataError("Kraken returned a malformed OHLC row")
        try:
            candles.append(
                Candle.from_epoch(
                    float(row[0]),
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[6]),
                )
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise MarketDataError(f"Invalid OHLC candle: {exc}") from exc

    return candles


class KrakenPublicDataClient:
    """Small read-only client for Kraken's public OHLC endpoint."""

    def __init__(
        self,
        timeout_seconds: float = 10.0,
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
                data = json.loads(response.read().decode("utf-8"))
        except (URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise MarketDataError(f"Unable to retrieve Kraken market data: {exc}") from exc
        if not isinstance(data, dict):
            raise MarketDataError("Kraken returned an unexpected response format")
        return data

    def get_ohlc(
        self,
        pair: str = "XBTUSD",
        interval: int = 60,
        since: int | None = None,
    ) -> list[Candle]:
        """Fetch closed candles for a Kraken pair and interval in minutes."""
        if not pair or not pair.strip():
            raise ValueError("pair must be a non-empty Kraken pair code")
        if interval not in SUPPORTED_INTERVALS:
            raise ValueError(f"Unsupported Kraken interval: {interval}")
        if since is not None and since < 0:
            raise ValueError("since must be a non-negative Unix timestamp")

        query = f"pair={pair.strip()}&interval={interval}"
        if since is not None:
            query += f"&since={since}"
        payload = self._json_fetcher(f"{KRAKEN_OHLC_URL}?{query}")
        return parse_kraken_ohlc(payload, pair)

    @staticmethod
    def latest_timestamp(candles: list[Candle]) -> datetime | None:
        """Return the latest candle timestamp, or None for an empty response."""
        if not candles:
            return None
        return max(candle.timestamp for candle in candles).astimezone(timezone.utc)
