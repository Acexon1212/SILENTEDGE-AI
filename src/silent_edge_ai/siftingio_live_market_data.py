"""Authenticated, read-only SiftingIO FX and commodities WebSocket feed.

The API key is sent in the first JSON frame, never in the URL. FX and
commodities ticks are quote-derived midpoint observations; their size/volume
is not represented as traded volume. Four-hour candles are built only from
four consecutive, complete closed hourly candles.
"""
from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from math import isfinite
from typing import Any

from websockets.exceptions import WebSocketException

from silent_edge_ai.live_market import CandleUpdate, LiveCandleAggregator, TradeTick
from silent_edge_ai.models import Candle

SIFTINGIO_WS_URL = "wss://stream.sifting.io/ws/v1"
SIFTINGIO_PRODUCTS = {
    "EUR/USD": ("fx", "EURUSD"),
    "GBP/USD": ("fx", "GBPUSD"),
    "USD/JPY": ("fx", "USDJPY"),
    "XAU/USD": ("com", "XAUUSD"),
    "XAG/USD": ("com", "XAGUSD"),
}


class SiftingIOLiveError(RuntimeError):
    """Raised for invalid SiftingIO live-stream frames or protocol errors."""

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.code = code


def siftingio_subscriptions() -> tuple[dict[str, Any], ...]:
    """Return one subscription per product, within the five-symbol free limit."""
    return (
        {"op": "subscribe", "product": "fx", "symbols": ["EURUSD", "GBPUSD", "USDJPY"]},
        {"op": "subscribe", "product": "com", "symbols": ["XAUUSD", "XAGUSD"]},
    )


def parse_siftingio_tick(message: str | bytes) -> TradeTick | None:
    """Convert an FX/commodity quote frame into a canonical midpoint tick."""
    if isinstance(message, bytes):
        try:
            message = message.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SiftingIOLiveError("WebSocket frame is not UTF-8") from exc
    try:
        payload = json.loads(message)
    except (TypeError, json.JSONDecodeError) as exc:
        raise SiftingIOLiveError("WebSocket frame is not valid JSON") from exc
    if not isinstance(payload, dict):
        raise SiftingIOLiveError("WebSocket frame must be a JSON object")

    frame = payload.get("f")
    if frame == "error":
        raise SiftingIOLiveError(
            f"SiftingIO error {payload.get('code', 'unknown')}: "
            f"{payload.get('message', 'no message')}",
            code=str(payload.get("code", "unknown")),
        )
    if frame != "tick":
        return None

    product = payload.get("class")
    symbol = payload.get("s")
    reverse = {provider: canonical for canonical, (kind, provider) in SIFTINGIO_PRODUCTS.items()}
    expected_product = SIFTINGIO_PRODUCTS[reverse[symbol]][0] if symbol in reverse else None
    # The live endpoint currently labels precious-metal spot ticks as "spot",
    # while its subscription product remains "com".
    valid_product = (
        product == expected_product
        or (expected_product == "com" and product == "spot")
    )
    if symbol not in reverse or not valid_product:
        raise SiftingIOLiveError(f"Unexpected SiftingIO {product!r} symbol {symbol!r}")
    try:
        bid = float(payload["b"])
        ask = float(payload["a"])
        timestamp_ms = int(payload["t"])
        if not isfinite(bid) or not isfinite(ask) or bid <= 0 or ask <= 0 or ask < bid:
            raise ValueError("invalid bid/ask")
        if timestamp_ms <= 0:
            raise ValueError("invalid timestamp")
        price = (bid + ask) / 2.0
        timestamp = datetime.fromtimestamp(timestamp_ms / 1000, tz=UTC)
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise SiftingIOLiveError("Invalid SiftingIO quote tick") from exc

    # FX and commodity feeds are quote streams; no consolidated traded size.
    return TradeTick(reverse[symbol], timestamp, price, 0.0, None)


class SiftingIOLiveClient:
    """Reconnectable SiftingIO WebSocket client for five FX/metals symbols."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        url: str = SIFTINGIO_WS_URL,
        initial_reconnect_delay: float = 1.0,
        maximum_reconnect_delay: float = 30.0,
        connector: Callable[..., Any] | None = None,
        sleep: Callable[[float], Any] = asyncio.sleep,
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        key = api_key or os.environ.get("SIFTINGIO_API_KEY")
        if not key:
            raise SiftingIOLiveError("SIFTINGIO_API_KEY is not configured")
        if initial_reconnect_delay <= 0 or maximum_reconnect_delay < initial_reconnect_delay:
            raise ValueError("Reconnect delays must be positive and maximum >= initial")
        self._api_key = key
        self.url = url
        self.initial_reconnect_delay = initial_reconnect_delay
        self.maximum_reconnect_delay = maximum_reconnect_delay
        self._connector = connector
        self._sleep = sleep
        self._status_callback = status_callback
        self.latest_ticks: dict[str, TradeTick] = {}

    def _status(self, message: str) -> None:
        if self._status_callback is not None:
            self._status_callback(message)

    async def _connect_and_stream(self) -> AsyncIterator[TradeTick]:
        connector = self._connector
        if connector is None:
            from websockets.asyncio.client import connect
            connector = connect

        async with connector(
            self.url, ping_interval=20, ping_timeout=20, close_timeout=10
        ) as websocket:
            await websocket.send(json.dumps({"op": "auth", "key": self._api_key}))
            try:
                auth_frame = json.loads(await asyncio.wait_for(websocket.recv(), timeout=5))
            except (TimeoutError, json.JSONDecodeError, TypeError) as exc:
                raise SiftingIOLiveError("SiftingIO authentication acknowledgement timed out or was invalid") from exc
            if auth_frame.get("f") == "error":
                raise SiftingIOLiveError(
                    f"SiftingIO authentication failed: {auth_frame.get('code', 'unknown')}",
                    code=str(auth_frame.get("code", "unknown")),
                )
            if auth_frame.get("f") != "ack" or auth_frame.get("op") != "auth":
                raise SiftingIOLiveError("SiftingIO did not acknowledge authentication")
            self._status(
                f"Authenticated tier={auth_frame.get('tier', 'unknown')}; "
                f"connection limit={auth_frame.get('max_conn', 'unknown')}; "
                f"subscriptions limit={auth_frame.get('max_subs', 'unknown')}"
            )

            for operation in siftingio_subscriptions():
                await websocket.send(json.dumps(operation))
                self._status(
                    f"Subscription requested: {operation['product']} "
                    f"{','.join(operation['symbols'])}"
                )

            seconds_since_ping = 0
            while True:
                try:
                    raw = await asyncio.wait_for(websocket.recv(), timeout=1)
                    seconds_since_ping = 0
                except TimeoutError:
                    seconds_since_ping += 1
                    if seconds_since_ping >= 60:
                        await websocket.send(json.dumps({"op": "ping"}))
                        seconds_since_ping = 0
                    continue
                try:
                    control = json.loads(raw)
                except (TypeError, json.JSONDecodeError):
                    control = {}
                if isinstance(control, dict) and control.get("f") == "ack":
                    if control.get("op") == "subscribe":
                        self._status(
                            f"Subscription acknowledged: {control.get('product')} "
                            f"{','.join(control.get('symbols', []))}"
                        )
                    continue
                tick = parse_siftingio_tick(raw)
                if tick is not None:
                    yield tick

    async def stream_ticks(self) -> AsyncIterator[TradeTick]:
        """Yield quote-midpoint ticks indefinitely, reconnecting with backoff."""
        delay = self.initial_reconnect_delay
        while True:
            try:
                self._status("Connecting to SiftingIO live market data")
                async for tick in self._connect_and_stream():
                    delay = self.initial_reconnect_delay
                    self.latest_ticks[tick.symbol] = tick
                    yield tick
            except asyncio.CancelledError:
                raise
            except SiftingIOLiveError as exc:
                if exc.code != "internal":
                    self._status(f"Fatal SiftingIO stream error: {exc}")
                    raise
                self._status(
                    f"Transient SiftingIO error: {exc}; reconnecting in {delay:.1f}s"
                )
                await self._sleep(delay)
                delay = min(delay * 2, self.maximum_reconnect_delay)
            except (OSError, TimeoutError, ConnectionError, WebSocketException) as exc:
                self._status(
                    f"Feed error {type(exc).__name__}: {exc}; reconnecting in {delay:.1f}s"
                )
                await self._sleep(delay)
                delay = min(delay * 2, self.maximum_reconnect_delay)

    async def stream_candles(
        self, aggregator: LiveCandleAggregator | None = None
    ) -> AsyncIterator[CandleUpdate]:
        """Yield 5m/15m/1h updates and complete 4h candles derived from 1h.

        A 4h bar is emitted closed-only after four consecutive closed hourly
        bars aligned to the same UTC 4-hour window. Missing hours invalidate
        that window; no synthetic candles are inserted.
        """
        engine = aggregator or LiveCandleAggregator(intervals_minutes=(5, 15, 60))
        hourly_groups: dict[tuple[str, datetime], dict[datetime, Any]] = {}
        first_closed: set[tuple[str, int]] = set()
        discard_next_closed: set[tuple[str, int]] = set()
        async for tick in self.stream_ticks():
            for update in engine.ingest(tick):
                key = (update.symbol, update.interval_minutes)
                if not update.closed:
                    yield update
                    continue
                # The first observed bucket may have started before we connected.
                # Drop it rather than treating a partial candle as a full one.
                if key not in first_closed:
                    first_closed.add(key)
                    continue
                if key in discard_next_closed:
                    discard_next_closed.remove(key)
                    continue
                if update.missing_intervals_before:
                    discard_next_closed.add(key)
                    if update.interval_minutes == 60:
                        window_seconds = (
                            int(update.candle.timestamp.timestamp()) // 14400 * 14400
                        )
                        window_start = datetime.fromtimestamp(window_seconds, tz=UTC)
                        hourly_groups.pop((update.symbol, window_start), None)
                    yield update
                    continue
                if update.interval_minutes != 60:
                    yield update
                    continue

                # Keep the completed 1h candle visible to downstream analysis.
                yield update

                hour = update.candle.timestamp
                window_seconds = int(hour.timestamp()) // 14400 * 14400
                window_start = datetime.fromtimestamp(window_seconds, tz=UTC)
                group_key = (update.symbol, window_start)
                group = hourly_groups.setdefault(group_key, {})
                group[hour] = update.candle
                expected = [window_start + timedelta(hours=i) for i in range(4)]
                if all(stamp in group for stamp in expected):
                    bars = [group[stamp] for stamp in expected]
                    four_hour = Candle(
                        timestamp=window_start,
                        open=bars[0].open,
                        high=max(bar.high for bar in bars),
                        low=min(bar.low for bar in bars),
                        close=bars[-1].close,
                        volume=0.0,
                    )
                    yield CandleUpdate(update.symbol, 240, four_hour, True, 0)
                    hourly_groups.pop(group_key, None)
                # Discard expired incomplete windows instead of filling gaps.
                for old_key in list(hourly_groups):
                    if old_key[0] == update.symbol and old_key[1] < window_start:
                        hourly_groups.pop(old_key, None)
