"""Read-only Twelve Data price stream for FX and precious metals.

This adapter is credential-gated and does not place orders. Provider price
updates are snapshots, not exchange trade prints; normalized ticks therefore
carry zero trade volume. Never interpret that volume as traded quantity.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from math import isfinite
from typing import Any
from urllib.parse import quote

from websockets.exceptions import WebSocketException

from silent_edge_ai.live_market import CandleUpdate, LiveCandleAggregator, TradeTick

TWELVE_DATA_WS_URL = "wss://ws.twelvedata.com/v1/quotes/price"
TWELVE_DATA_STREAM_SYMBOLS = frozenset(
    {"EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD"}
)


class TwelveDataMarketDataError(ValueError):
    """Raised when a Twelve Data price event is invalid."""


def twelvedata_subscription(symbols: tuple[str, ...]) -> dict[str, Any]:
    """Build a subscription for explicitly supported FX and metals symbols."""
    if not symbols:
        raise ValueError("At least one symbol is required")
    if len(set(symbols)) != len(symbols):
        raise ValueError("Duplicate symbols are not allowed")
    unknown = sorted(set(symbols) - TWELVE_DATA_STREAM_SYMBOLS)
    if unknown:
        raise ValueError(
            "Unsupported Twelve Data FX/metals symbols: " + ", ".join(unknown)
        )
    return {"action": "subscribe", "params": {"symbols": ",".join(symbols)}}


def parse_twelvedata_price_message(
    message: str | bytes, subscribed_symbols: tuple[str, ...]
) -> list[TradeTick]:
    """Parse Twelve Data price events; ignore status/acknowledgement events."""
    if isinstance(message, bytes):
        try:
            message = message.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TwelveDataMarketDataError("Frame is not valid UTF-8") from exc
    try:
        payload = json.loads(message)
    except (TypeError, json.JSONDecodeError) as exc:
        raise TwelveDataMarketDataError("Frame is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise TwelveDataMarketDataError("Frame must be a JSON object")

    event = payload.get("event")
    if event == "subscribe-status":
        failed = payload.get("fails") or []
        if failed:
            raise TwelveDataMarketDataError(
                "Provider rejected symbols: " + ", ".join(map(str, failed))
            )
        if payload.get("status") not in (None, "ok"):
            raise TwelveDataMarketDataError("Subscription was not accepted")
        return []
    if event == "heartbeat" or event == "status":
        return []
    if event != "price":
        return []

    symbol = payload.get("symbol")
    if symbol not in subscribed_symbols:
        raise TwelveDataMarketDataError(
            f"Unexpected price symbol from provider: {symbol}"
        )
    try:
        timestamp = float(payload["timestamp"])
        price = float(payload["price"])
        if not isfinite(timestamp) or timestamp <= 0:
            raise ValueError("timestamp must be finite and positive")
        if not isfinite(price) or price <= 0:
            raise ValueError("price must be finite and positive")
        moment = datetime.fromtimestamp(timestamp, tz=UTC)
        # Twelve Data's price event is a quote/price update, not a trade print.
        # Zero volume is intentional and prevents inventing trade size.
        return [TradeTick(symbol, moment, price, 0.0, None)]
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise TwelveDataMarketDataError("Invalid Twelve Data price event") from exc


class TwelveDataPublicPriceClient:
    """Credential-gated public price stream with reconnect and heartbeat."""

    def __init__(
        self,
        api_key: str,
        initial_reconnect_delay: float = 1.0,
        maximum_reconnect_delay: float = 30.0,
        connector: Callable[..., Any] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("A Twelve Data API key is required")
        if initial_reconnect_delay <= 0 or maximum_reconnect_delay < initial_reconnect_delay:
            raise ValueError("Reconnect delays must be positive and maximum >= initial")
        self._api_key = api_key.strip()
        self.initial_reconnect_delay = initial_reconnect_delay
        self.maximum_reconnect_delay = maximum_reconnect_delay
        self._connector = connector
        self._sleep = sleep
        self._status_callback = status_callback

    async def stream_ticks(
        self, symbols: tuple[str, ...] = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")
    ) -> AsyncIterator[TradeTick]:
        """Yield normalized FX/metals price updates; reconnect after transient errors."""
        subscription = twelvedata_subscription(symbols)
        connector = self._connector
        if connector is None:
            try:
                from websockets.asyncio.client import connect
            except ImportError as exc:
                raise RuntimeError("Install project dependencies to use streaming") from exc
            connector = connect

        url = f"{TWELVE_DATA_WS_URL}?apikey={quote(self._api_key, safe='')}"
        delay = self.initial_reconnect_delay
        while True:
            try:
                if self._status_callback is not None:
                    self._status_callback("Connecting to Twelve Data price stream")
                async with connector(
                    url, ping_interval=None, close_timeout=10
                ) as websocket:
                    await websocket.send(json.dumps(subscription))
                    if self._status_callback is not None:
                        self._status_callback("Twelve Data subscription sent")
                    delay = self.initial_reconnect_delay
                    last_heartbeat = asyncio.get_running_loop().time()
                    while True:
                        try:
                            raw_message = await asyncio.wait_for(
                                websocket.recv(), timeout=10
                            )
                        except TimeoutError:
                            await websocket.send(json.dumps({"action": "heartbeat"}))
                            last_heartbeat = asyncio.get_running_loop().time()
                            continue
                        now = asyncio.get_running_loop().time()
                        if now - last_heartbeat >= 10:
                            await websocket.send(json.dumps({"action": "heartbeat"}))
                            last_heartbeat = now
                        for tick in parse_twelvedata_price_message(raw_message, symbols):
                            yield tick
            except asyncio.CancelledError:
                raise
            except (
                OSError, TimeoutError, ConnectionError,
                WebSocketException, TwelveDataMarketDataError,
            ) as exc:
                if self._status_callback is not None:
                    self._status_callback(
                        f"Twelve Data error {type(exc).__name__}: {exc}; "
                        f"reconnecting in {delay:.1f}s"
                    )
                await self._sleep(delay)
                delay = min(delay * 2, self.maximum_reconnect_delay)

    async def stream_candles(
        self,
        symbols: tuple[str, ...] = (
            "EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD"
        ),
        aggregator: LiveCandleAggregator | None = None,
    ) -> AsyncIterator[CandleUpdate]:
        """Feed provider price updates into the shared provisional/closed candle engine."""
        engine = aggregator or LiveCandleAggregator()
        async for tick in self.stream_ticks(symbols):
            for update in engine.ingest(tick):
                yield update
