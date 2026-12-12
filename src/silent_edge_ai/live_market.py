"""Provider-neutral live trade aggregation into provisional and closed candles.

This module deliberately contains no network client. Exchange adapters can
normalize their public trade messages into TradeTick and feed this engine.
Missing intervals are counted, never synthesized; only a time-bucket rollover
finalizes a candle. All timestamps are UTC and all symbols are canonical.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import UTC, datetime
from math import isfinite

from silent_edge_ai.models import Candle


@dataclass(frozen=True)
class TradeTick:
    """A normalized public market trade from a data provider."""

    symbol: str
    timestamp: datetime
    price: float
    quantity: float
    trade_id: str | None = None
    aggressor_side: str | None = None

    def __post_init__(self) -> None:
        if not self.symbol or self.symbol.strip() != self.symbol:
            raise ValueError("symbol must be a non-empty canonical symbol")
        if self.timestamp.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        if not isfinite(self.price) or self.price <= 0:
            raise ValueError("price must be finite and positive")
        if not isfinite(self.quantity) or self.quantity < 0:
            raise ValueError("quantity must be finite and non-negative")
        if self.aggressor_side not in (None, "buy", "sell"):
            raise ValueError("aggressor_side must be buy, sell, or None")

    @property
    def utc_timestamp(self) -> datetime:
        return self.timestamp.astimezone(UTC)


@dataclass(frozen=True)
class CandleUpdate:
    """A candle update; closed is true only after its time bucket has ended."""

    symbol: str
    interval_minutes: int
    candle: Candle
    closed: bool
    missing_intervals_before: int = 0


@dataclass
class _CandleState:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    last_tick_time: datetime

    def snapshot(self) -> Candle:
        return Candle(
            timestamp=self.timestamp,
            open=self.open,
            high=self.high,
            low=self.low,
            close=self.close,
            volume=self.volume,
        )


class LiveCandleAggregator:
    """Aggregate normalized trades into UTC-aligned candles.

    A tick is applied to each configured timeframe. The current candle is
    emitted with closed=False. When a later bucket begins, the prior candle
    is emitted once with closed=True, followed by the new provisional candle.
    Duplicate trade IDs and out-of-order ticks are ignored.
    """

    def __init__(
        self,
        intervals_minutes: tuple[int, ...] = (5, 15, 60, 240),
        deduplication_limit: int = 20_000,
    ) -> None:
        if not intervals_minutes or any(
            not isinstance(value, int) or value <= 0 for value in intervals_minutes
        ):
            raise ValueError("intervals_minutes must contain positive integers")
        if len(set(intervals_minutes)) != len(intervals_minutes):
            raise ValueError("intervals_minutes must not contain duplicates")
        if deduplication_limit <= 0:
            raise ValueError("deduplication_limit must be positive")
        self.intervals_minutes = tuple(sorted(intervals_minutes))
        self.deduplication_limit = deduplication_limit
        self._states: dict[tuple[str, int], _CandleState] = {}
        self._seen: dict[str, OrderedDict[str, None]] = {}
        self._latest_tick: dict[str, datetime] = {}

    @staticmethod
    def _bucket_start(timestamp: datetime, interval_minutes: int) -> datetime:
        seconds = interval_minutes * 60
        epoch = int(timestamp.timestamp())
        return datetime.fromtimestamp(epoch - epoch % seconds, tz=UTC)

    def ingest(self, tick: TradeTick) -> list[CandleUpdate]:
        """Ingest one trade and return provisional/closed candle updates."""
        symbol = tick.symbol
        timestamp = tick.utc_timestamp

        if tick.trade_id is not None:
            seen = self._seen.setdefault(symbol, OrderedDict())
            if tick.trade_id in seen:
                return []
        previous_tick = self._latest_tick.get(symbol)
        if previous_tick is not None and timestamp < previous_tick:
            return []

        if tick.trade_id is not None:
            seen[tick.trade_id] = None
            while len(seen) > self.deduplication_limit:
                seen.popitem(last=False)
        self._latest_tick[symbol] = timestamp

        updates: list[CandleUpdate] = []
        for interval in self.intervals_minutes:
            bucket = self._bucket_start(timestamp, interval)
            key = (symbol, interval)
            state = self._states.get(key)
            if state is None:
                self._states[key] = _CandleState(
                    bucket, tick.price, tick.price, tick.price, tick.price,
                    tick.quantity, timestamp,
                )
            elif bucket < state.timestamp:
                continue
            elif bucket == state.timestamp:
                state.high = max(state.high, tick.price)
                state.low = min(state.low, tick.price)
                state.close = tick.price
                state.volume += tick.quantity
                state.last_tick_time = timestamp
            else:
                elapsed = int((bucket - state.timestamp).total_seconds() // (interval * 60))
                missing = max(0, elapsed - 1)
                updates.append(
                    CandleUpdate(
                        symbol, interval, state.snapshot(), True, missing
                    )
                )
                self._states[key] = _CandleState(
                    bucket, tick.price, tick.price, tick.price, tick.price,
                    tick.quantity, timestamp,
                )

            current = self._states[key]
            updates.append(
                CandleUpdate(symbol, interval, current.snapshot(), False, 0)
            )
        return updates

    def current_candle(self, symbol: str, interval_minutes: int):
        """Return the current provisional candle, or None if not initialized."""
        if interval_minutes not in self.intervals_minutes:
            raise ValueError(f"Unsupported aggregation interval: {interval_minutes}")
        state = self._states.get((symbol, interval_minutes))
        return None if state is None else state.snapshot()
