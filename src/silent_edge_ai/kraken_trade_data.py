"""Read-only Kraken Spot WebSocket v2 trade feed for trade-level profiling."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from typing import Any

from websockets.exceptions import WebSocketException

from silent_edge_ai.live_market import TradeTick
from silent_edge_ai.volume_profile import TradeVolumeProfile

KRAKEN_PUBLIC_WS_URL = "wss://ws.kraken.com/v2"
KRAKEN_TRADE_SYMBOLS = ("BTC/USD", "ETH/USD", "SOL/USD")


class KrakenTradeDataError(ValueError):
    """Raised when a Kraken public trade message is invalid."""


def kraken_trade_subscription(symbols: tuple[str, ...]) -> dict[str, Any]:
    if not symbols or len(set(symbols)) != len(symbols):
        raise ValueError("Unique symbols are required")
    unknown = sorted(set(symbols) - set(KRAKEN_TRADE_SYMBOLS))
    if unknown:
        raise ValueError("Unsupported Kraken trade symbols: " + ", ".join(unknown))
    return {
        "method": "subscribe",
        "params": {"channel": "trade", "symbol": list(symbols), "snapshot": True},
    }


def parse_kraken_trade_message(message: str | bytes) -> list[TradeTick]:
    if isinstance(message, bytes):
        try:
            message = message.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise KrakenTradeDataError("Kraken frame is not valid UTF-8") from exc
    try:
        payload = json.loads(message)
    except (TypeError, json.JSONDecodeError) as exc:
        raise KrakenTradeDataError("Kraken frame is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise KrakenTradeDataError("Kraken frame must be a JSON object")
    if payload.get("success") is False:
        raise KrakenTradeDataError(f"Kraken subscription failed: {payload.get('error', 'Unknown error')}")
    if payload.get("channel") != "trade":
        return []
    rows = payload.get("data", [])
    if not isinstance(rows, list):
        raise KrakenTradeDataError("Kraken trade data must be a list")
    ticks: list[TradeTick] = []
    for row in rows:
        if not isinstance(row, dict):
            raise KrakenTradeDataError("Kraken trade row must be an object")
        try:
            symbol = str(row["symbol"])
            timestamp = datetime.fromisoformat(str(row["timestamp"]).replace("Z", "+00:00"))
            price = float(row["price"])
            quantity = float(row["qty"])
            trade_id = str(row["trade_id"])
            side = row.get("side")
            if symbol not in KRAKEN_TRADE_SYMBOLS or timestamp.tzinfo is None:
                raise ValueError("unsupported symbol or naive timestamp")
            ticks.append(
                TradeTick(symbol, timestamp.astimezone(UTC), price, quantity,
                          trade_id, side if side in ("buy", "sell") else None)
            )
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise KrakenTradeDataError("Invalid Kraken trade row") from exc
    return ticks


class KrakenPublicTradesClient:
    """Reconnectable public trades stream; no API key or private permissions."""

    def __init__(
        self,
        *,
        url: str = KRAKEN_PUBLIC_WS_URL,
        symbols: tuple[str, ...] = KRAKEN_TRADE_SYMBOLS,
        initial_reconnect_delay: float = 1.0,
        maximum_reconnect_delay: float = 30.0,
        connector: Callable[..., Any] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        if initial_reconnect_delay <= 0 or maximum_reconnect_delay < initial_reconnect_delay:
            raise ValueError("Reconnect delays must be positive and maximum >= initial")
        self.url = url
        self.symbols = symbols
        self.subscription = kraken_trade_subscription(symbols)
        self.initial_reconnect_delay = initial_reconnect_delay
        self.maximum_reconnect_delay = maximum_reconnect_delay
        self._connector = connector
        self._sleep = sleep
        self._status_callback = status_callback
        self.latest_ticks: dict[str, TradeTick] = {}
        self.volume_profile = TradeVolumeProfile(source="KRAKEN_PUBLIC_TRADES")

    def volume_profile_snapshot(self, symbol: str) -> dict[str, Any]:
        today = datetime.now(UTC).date()
        return {
            "stream_window": self.volume_profile.snapshot(symbol),
            "utc_session": self.volume_profile.snapshot(symbol, session_date=today),
            "recent_trades": self.volume_profile.snapshot(symbol, limit=2_000),
        }

    async def stream_ticks(self) -> AsyncIterator[TradeTick]:
        connector = self._connector
        if connector is None:
            try:
                from websockets.asyncio.client import connect
            except ImportError as exc:
                raise RuntimeError("Install project dependencies to use Kraken trade streaming") from exc
            connector = connect
        delay = self.initial_reconnect_delay
        while True:
            try:
                if self._status_callback:
                    self._status_callback("Connecting to Kraken public trade WebSocket")
                async with connector(
                    self.url, ping_interval=20, ping_timeout=20, close_timeout=10
                ) as websocket:
                    await websocket.send(json.dumps(self.subscription))
                    if self._status_callback:
                        self._status_callback("Kraken public trade subscription sent")
                    delay = self.initial_reconnect_delay
                    while True:
                        raw = await websocket.recv()
                        for tick in parse_kraken_trade_message(raw):
                            self.latest_ticks[tick.symbol] = tick
                            self.volume_profile.add(tick)
                            if self._status_callback:
                                self._status_callback(f"Updated Kraken public trades for {tick.symbol}")
                            yield tick
            except asyncio.CancelledError:
                raise
            except (OSError, TimeoutError, ConnectionError, WebSocketException,
                    KrakenTradeDataError) as exc:
                if self._status_callback:
                    self._status_callback(
                        f"Kraken trade feed error {type(exc).__name__}: {exc}; "
                        f"reconnecting in {delay:.1f}s"
                    )
                await self._sleep(delay)
                delay = min(delay * 2, self.maximum_reconnect_delay)
