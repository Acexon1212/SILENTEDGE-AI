"""Read-only OKX public WebSocket adapter for spot trade streams.

No API keys or private account permissions are used. The adapter normalizes
OKX public trades into TradeTick; candle construction remains provider-neutral.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

from websockets.exceptions import WebSocketException

from silent_edge_ai.live_market import CandleUpdate, LiveCandleAggregator, TradeTick
from silent_edge_ai.volume_profile import TradeVolumeProfile

OKX_PUBLIC_WS_URL = "wss://ws.okx.com:8443/ws/v5/public"

OKX_SPOT_INSTRUMENTS = {
    "BTC/USDT": "BTC-USDT",
    "ETH/USDT": "ETH-USDT",
    "SOL/USDT": "SOL-USDT",
}


class OKXMarketDataError(ValueError):
    """Raised when an OKX public market-data message is invalid."""


def okx_subscription(symbols: tuple[str, ...]) -> dict[str, Any]:
    """Build a public trades subscription for supported canonical symbols."""
    if not symbols:
        raise ValueError("At least one symbol is required")
    if len(set(symbols)) != len(symbols):
        raise ValueError("Duplicate symbols are not allowed")
    unknown = sorted(set(symbols) - set(OKX_SPOT_INSTRUMENTS))
    if unknown:
        raise ValueError("Unsupported OKX spot symbols: " + ", ".join(unknown))
    return {
        "op": "subscribe",
        "args": [
            {"channel": "trades", "instId": OKX_SPOT_INSTRUMENTS[symbol]}
            for symbol in symbols
        ],
    }


def parse_okx_trade_message(message: str | bytes) -> list[TradeTick]:
    """Parse one OKX trades-channel frame into normalized trade ticks."""
    if isinstance(message, bytes):
        try:
            message = message.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise OKXMarketDataError("OKX frame is not valid UTF-8") from exc
    try:
        payload = json.loads(message)
    except (TypeError, json.JSONDecodeError) as exc:
        raise OKXMarketDataError("OKX frame is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise OKXMarketDataError("OKX frame must be a JSON object")
    if payload.get("event") == "error":
        raise OKXMarketDataError(
            f"OKX subscription error {payload.get('code', 'unknown')}: "
            f"{payload.get('msg', 'no message')}"
        )
    arg = payload.get("arg")
    if not isinstance(arg, dict) or arg.get("channel") != "trades":
        return []
    inst_id = arg.get("instId")
    reverse_symbols = {value: key for key, value in OKX_SPOT_INSTRUMENTS.items()}
    if inst_id not in reverse_symbols:
        raise OKXMarketDataError(f"Unexpected OKX instrument: {inst_id}")
    if "data" not in payload:
        return []
    rows = payload["data"]
    if not isinstance(rows, list):
        raise OKXMarketDataError("OKX trades frame data must be a list")
    ticks: list[TradeTick] = []
    symbol = reverse_symbols[inst_id]
    for row in rows:
        if not isinstance(row, dict):
            raise OKXMarketDataError("OKX trade row must be an object")
        try:
            timestamp_ms = int(row["ts"])
            price = float(row["px"])
            quantity = float(row["sz"])
            trade_id = str(row["tradeId"])
            side = row.get("side")
            aggressor_side = side if side in ("buy", "sell") else None
            timestamp = datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
            ticks.append(
                TradeTick(symbol, timestamp, price, quantity, trade_id, aggressor_side)
            )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise OKXMarketDataError("Invalid OKX trade row") from exc
    return ticks


class OKXPublicTradesClient:
    """Reconnectable public OKX spot trade stream; read-only and credential-free."""

    def __init__(
        self,
        url: str = OKX_PUBLIC_WS_URL,
        initial_reconnect_delay: float = 1.0,
        maximum_reconnect_delay: float = 30.0,
        connector: Callable[..., Any] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        if initial_reconnect_delay <= 0 or maximum_reconnect_delay < initial_reconnect_delay:
            raise ValueError("Reconnect delays must be positive and maximum >= initial")
        self.url = url
        self.initial_reconnect_delay = initial_reconnect_delay
        self.maximum_reconnect_delay = maximum_reconnect_delay
        self._connector = connector
        self._sleep = sleep
        self._status_callback = status_callback
        self.latest_ticks: dict[str, TradeTick] = {}
        self.volume_profile = TradeVolumeProfile(source="OKX_PUBLIC_TRADES")

    def volume_profile_snapshot(self, symbol: str) -> dict[str, Any]:
        """Return bounded trade-derived profile variants for dashboard display."""
        from datetime import datetime, UTC
        today = datetime.now(UTC).date()
        return {
            "stream_window": self.volume_profile.snapshot(symbol),
            "utc_session": self.volume_profile.snapshot(symbol, session_date=today),
            "recent_trades": self.volume_profile.snapshot(symbol, limit=2_000),
        }

    async def stream_ticks(
        self, symbols: tuple[str, ...] = ("BTC/USDT",)
    ) -> AsyncIterator[TradeTick]:
        """Yield public trades, reconnecting after transient disconnects."""
        subscription = okx_subscription(symbols)
        connector = self._connector
        if connector is None:
            try:
                from websockets.asyncio.client import connect
            except ImportError as exc:
                raise RuntimeError("Install project dependencies to use OKX streaming") from exc
            connector = connect
        delay = self.initial_reconnect_delay
        while True:
            try:
                if self._status_callback is not None:
                    self._status_callback("Connecting to OKX public WebSocket")
                async with connector(
                    self.url, ping_interval=20, ping_timeout=20, close_timeout=10
                ) as websocket:
                    if self._status_callback is not None:
                        self._status_callback("WebSocket connected; subscribing to trades")
                    await websocket.send(json.dumps(subscription))
                    if self._status_callback is not None:
                        self._status_callback("Trade subscription sent")
                    delay = self.initial_reconnect_delay
                    while True:
                        try:
                            raw_message = await asyncio.wait_for(
                                websocket.recv(), timeout=25
                            )
                        except TimeoutError:
                            await websocket.send("ping")
                            try:
                                raw_message = await asyncio.wait_for(
                                    websocket.recv(), timeout=10
                                )
                            except TimeoutError as exc:
                                raise ConnectionError(
                                    "OKX heartbeat pong was not received"
                                ) from exc
                        if raw_message == "ping" or raw_message == b"ping":
                            await websocket.send("pong")
                            continue
                        if raw_message == "pong" or raw_message == b"pong":
                            continue
                        for tick in parse_okx_trade_message(raw_message):
                            self.latest_ticks[tick.symbol] = tick
                            self.volume_profile.add(tick)
                            yield tick
            except asyncio.CancelledError:
                raise
            except (OSError, TimeoutError, ConnectionError, WebSocketException, OKXMarketDataError) as exc:
                if self._status_callback is not None:
                    self._status_callback(
                        f"Feed error {type(exc).__name__}: {exc}; reconnecting in {delay:.1f}s"
                    )
                await self._sleep(delay)
                delay = min(delay * 2, self.maximum_reconnect_delay)

    async def stream_candles(
        self,
        symbols: tuple[str, ...] = ("BTC/USDT",),
        aggregator: LiveCandleAggregator | None = None,
    ) -> AsyncIterator[CandleUpdate]:
        """Yield provisional and finalized candles from the public trade feed."""
        engine = aggregator or LiveCandleAggregator()
        async for tick in self.stream_ticks(symbols):
            for update in engine.ingest(tick):
                yield update