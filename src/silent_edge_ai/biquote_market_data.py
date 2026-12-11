"""Read-only BiQuote REST adapter for supported FX and metals instruments."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from silent_edge_ai.models import Candle

BIQUOTE_BASE_URL = "https://biquote.io"
BIQUOTE_SYMBOLS = {"EUR/USD": "EURUSD", "GBP/USD": "GBPUSD", "USD/JPY": "USDJPY", "XAU/USD": "XAUUSD", "XAG/USD": "XAGUSD"}
BIQUOTE_INTERVALS = frozenset({"1m", "5m", "15m", "30m", "1h", "4h", "1d"})

class BiQuoteMarketDataError(RuntimeError):
    """Raised for invalid or unavailable BiQuote market data."""

@dataclass(frozen=True)
class BiQuoteTick:
    symbol: str
    bid: float
    ask: float
    mid: float
    spread: float
    timestamp: datetime
    source: str
    market_state: str
    stale: bool
    quote_age_seconds: float

@dataclass(frozen=True)
class BiQuoteCandle:
    symbol: str
    interval: str
    candle: Candle
    is_open: bool
    tick_volume: int

class BiQuotePublicClient:
    """Unauthenticated public REST client. No order or demo-trading methods."""
    def __init__(self, base_url: str = BIQUOTE_BASE_URL, timeout: float = 12.0):
        if not base_url.startswith("https://"):
            raise ValueError("BiQuote base URL must use HTTPS")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        query = f"?{urlencode(params, doseq=True)}" if params else ""
        request = Request(f"{self.base_url}{path}{query}", headers={
            "Accept": "application/json", "User-Agent": "SILENT-EDGE-AI/0.1"
        })
        try:
            with urlopen(request, timeout=self.timeout) as response:
                if response.status != 200:
                    raise BiQuoteMarketDataError(f"BiQuote HTTP {response.status}")
                return json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise BiQuoteMarketDataError(f"BiQuote HTTP {exc.code} for {path}") from exc
        except (URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BiQuoteMarketDataError(f"BiQuote request failed for {path}: {exc}") from exc

    @staticmethod
    def provider_symbol(symbol: str) -> str:
        if symbol in BIQUOTE_SYMBOLS:
            return BIQUOTE_SYMBOLS[symbol]
        raise ValueError(f"Unsupported BiQuote symbol mapping: {symbol}")

    def latest_tick(self, symbol: str, allow_stale: bool = False) -> BiQuoteTick:
        provider_symbol = self.provider_symbol(symbol)
        payload = self._get_json(f"/api/{provider_symbol}", {"allowStale": str(allow_stale).lower()})
        try:
            timestamp = datetime.fromisoformat(str(payload["timestamp"])).astimezone(UTC)
            bid, ask, mid = float(payload["bid"]), float(payload["ask"]), float(payload["mid"])
            age = float(payload["quoteAgeSeconds"])
            spread = float(payload.get("spread", ask - bid))
            if not all(isfinite(v) for v in (bid, ask, mid, age, spread)):
                raise ValueError("non-finite quote field")
            if min(bid, ask, mid) <= 0 or ask < bid or age < 0:
                raise ValueError("invalid quote values")
            return BiQuoteTick(symbol, bid, ask, mid, spread, timestamp,
                str(payload.get("source", "unknown")), str(payload.get("marketState", "unknown")),
                bool(payload.get("stale", True)), age)
        except (KeyError, TypeError, ValueError) as exc:
            raise BiQuoteMarketDataError(f"Invalid BiQuote tick payload for {provider_symbol}") from exc

    def candles(self, symbol: str, interval: str = "5m", limit: int = 100) -> list[BiQuoteCandle]:
        provider_symbol = self.provider_symbol(symbol)
        if interval not in BIQUOTE_INTERVALS:
            raise ValueError(f"Unsupported BiQuote interval: {interval}")
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        payload = self._get_json(f"/api/{provider_symbol}/ohlc", {"interval": interval, "limit": limit})
        try:
            if payload["symbol"] != provider_symbol or payload["interval"] != interval:
                raise ValueError("response symbol or interval mismatch")
            bars = payload["bars"]
            if not isinstance(bars, list):
                raise TypeError("bars must be a list")
            result = []
            for bar in bars:
                timestamp = datetime.fromisoformat(str(bar["openTime"]))
                if timestamp.tzinfo is None:
                    raise ValueError("openTime must include a timezone")
                timestamp = timestamp.astimezone(UTC)
                candle = Candle(timestamp=timestamp, open=float(bar["open"]), high=float(bar["high"]),
                    low=float(bar["low"]), close=float(bar["close"]), volume=float(bar.get("volume", 0)))
                result.append(BiQuoteCandle(symbol, interval, candle, bool(bar["isOpen"]), int(bar.get("tickVolume", 0))))
            return result
        except (KeyError, TypeError, ValueError) as exc:
            raise BiQuoteMarketDataError(f"Invalid BiQuote OHLC payload for {provider_symbol} {interval}") from exc

    def active_symbols(self) -> list[dict[str, Any]]:
        payload = self._get_json("/api/active")
        if not isinstance(payload, list):
            raise BiQuoteMarketDataError("BiQuote active-symbol response must be a list")
        return payload

    def search_symbols(self, query: str, live_only: bool = True) -> list[dict[str, Any]]:
        if not query.strip():
            raise ValueError("query is required")
        payload = self._get_json("/api/symbols/search", {
            "q": query, "liveOnly": str(live_only).lower(), "limit": 50
        })
        if not isinstance(payload, list):
            raise BiQuoteMarketDataError("BiQuote symbol search must return a list")
        return payload
