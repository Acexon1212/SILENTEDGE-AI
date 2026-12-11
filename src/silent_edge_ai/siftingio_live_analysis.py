"""Closed-candle SiftingIO stream bridge into the existing analysis pipeline.

History is bootstrapped from REST. Live quote ticks are aggregated into
provisional/closed candles by the provider-neutral aggregator. Only closed
candles enter the analysis buffers; the first observed candle per timeframe
is discarded by the stream adapter because it may be partial at connection.
No orders are placed.
"""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from silent_edge_ai.instruments import get_instrument
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import MarketAnalysis, analyze_market
from silent_edge_ai.siftingio_live_market_data import (
    SiftingIOLiveClient,
    SiftingIOLiveError,
)
from silent_edge_ai.siftingio_market_data import SiftingIOClient

SYMBOLS = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")
INTERVALS = {5: "5m", 15: "15m", 60: "1h", 240: "4h"}
INTERVAL_DELTAS = {
    timeframe: timedelta(minutes=minutes)
    for minutes, timeframe in INTERVALS.items()
}


@dataclass(frozen=True)
class SiftingIOLiveAnalysisUpdate:
    """An analysis computed from the latest fully closed candle set."""

    symbol: str
    candle_timestamp: datetime
    analysis: MarketAnalysis
    initial: bool = False


class SiftingIOLiveAnalyzer:
    """Bootstrap five FX/metals markets and rescore on every closed 5m bar."""

    def __init__(
        self,
        *,
        rest_client: SiftingIOClient | None = None,
        stream_client: SiftingIOLiveClient | None = None,
        symbols: tuple[str, ...] = SYMBOLS,
        history_limit: int = 2000,
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        if not 200 <= history_limit <= 2000:
            raise ValueError("history_limit must be between 200 and 2000")
        self.rest_client = rest_client or SiftingIOClient()
        self.stream_client = stream_client or SiftingIOLiveClient()
        self.symbols = tuple(symbols)
        for symbol in self.symbols:
            get_instrument(symbol)
        self.history_limit = history_limit
        self._status_callback = status_callback
        self._history: dict[str, dict[str, deque[Candle]]] = {}
        self.bootstrap_errors: dict[str, str] = {}
        self._bootstrapped = False

    def _status(self, message: str) -> None:
        if self._status_callback is not None:
            self._status_callback(message)

    @staticmethod
    def _closed_only(
        candles_by_timeframe: dict[str, list[Candle]],
        *,
        now: datetime,
    ) -> dict[str, list[Candle]]:
        result: dict[str, list[Candle]] = {}
        for timeframe, candles in candles_by_timeframe.items():
            delta = INTERVAL_DELTAS[timeframe]
            result[timeframe] = [
                candle for candle in candles
                if candle.timestamp.astimezone(UTC) + delta <= now
            ]
        return result

    def _bootstrap_symbol(self, symbol: str) -> None:
        raw = self.rest_client.candles_by_timeframe(
            symbol,
            minimum=200,
            page_limit=self.history_limit,
            max_pages=5,
        )
        now = datetime.now(UTC)
        closed = self._closed_only(raw, now=now)
        insufficient = {
            timeframe: len(rows)
            for timeframe, rows in closed.items()
            if len(rows) < 200
        }
        if insufficient:
            raise SiftingIOLiveError(
                f"{symbol}: fewer than 200 fully closed bars after filtering: {insufficient}",
                code="insufficient_history",
            )
        self._history[symbol] = {
            timeframe: deque(rows[-self.history_limit:], maxlen=self.history_limit)
            for timeframe, rows in closed.items()
        }
        self._status(
            f"Bootstrapped {symbol}: "
            + ", ".join(
                f"{timeframe}={len(rows)}"
                for timeframe, rows in self._history[symbol].items()
            )
        )

    def bootstrap(self) -> None:
        """Load sufficient REST history before any live updates are analyzed."""
        self.bootstrap_errors.clear()
        for symbol in self.symbols:
            try:
                self._bootstrap_symbol(symbol)
            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
                self.bootstrap_errors[symbol] = f"{type(exc).__name__}: {exc}"
                self._status(f"Bootstrap failed for {symbol}: {self.bootstrap_errors[symbol]}")
        if not self._history:
            details = "; ".join(
                f"{symbol}: {error}" for symbol, error in self.bootstrap_errors.items()
            )
            raise SiftingIOLiveError(
                f"No SiftingIO markets could be bootstrapped: {details}",
                code="bootstrap_failed",
            )
        self._bootstrapped = True

    def _analyze(self, symbol: str, *, initial: bool) -> SiftingIOLiveAnalysisUpdate:
        rows = self._history[symbol]
        data = {timeframe: list(candles) for timeframe, candles in rows.items()}
        analysis = analyze_market(
            symbol=symbol,
            category=get_instrument(symbol).category,
            candles_by_timeframe=data,
            # The live FX/metals WebSocket supplies quotes, not traded volume.
            volume_available=False,
        )
        return SiftingIOLiveAnalysisUpdate(
            symbol=symbol,
            candle_timestamp=rows["5m"][-1].timestamp,
            analysis=analysis,
            initial=initial,
        )

    def history_snapshot(self, symbol: str) -> dict[str, tuple[Candle, ...]]:
        """Return immutable copies of the latest closed-candle histories."""
        if symbol not in self._history:
            raise KeyError(symbol)
        return {name: tuple(rows) for name, rows in self._history[symbol].items()}

    async def stream_analyses(self) -> AsyncIterator[SiftingIOLiveAnalysisUpdate]:
        """Yield initial REST analyses, then refresh on each closed 5m candle.

        A detected gap causes that symbol's history to be reloaded from REST.
        The gap candle itself is never inserted or analyzed.
        """
        if not self._bootstrapped:
            await asyncio.to_thread(self.bootstrap)

        for symbol in self.symbols:
            if symbol in self._history:
                yield self._analyze(symbol, initial=True)

        resync_pending: set[str] = set()
        async with aclosing(self.stream_client.stream_candles()) as candle_stream:
            async for update in candle_stream:
                if update.symbol not in self._history or not update.closed:
                    continue
                timeframe = INTERVALS.get(update.interval_minutes)
                if timeframe is None:
                    continue
                if update.missing_intervals_before:
                    if update.symbol not in resync_pending:
                        resync_pending.add(update.symbol)
                        self._status(
                            f"Gap detected for {update.symbol} {timeframe}; "
                            "reloading REST history before resuming analysis"
                        )
                        await asyncio.to_thread(self._bootstrap_symbol, update.symbol)
                    continue

                if timeframe == "5m":
                    resync_pending.discard(update.symbol)

                history = self._history[update.symbol][timeframe]
                if history and update.candle.timestamp <= history[-1].timestamp:
                    continue
                history.append(update.candle)

                if timeframe == "5m":
                    yield self._analyze(update.symbol, initial=False)
