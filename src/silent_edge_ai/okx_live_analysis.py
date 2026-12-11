"""Closed-candle OKX spot stream bridge into the shared analysis pipeline."""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from silent_edge_ai.instruments import get_instrument
from silent_edge_ai.models import Candle
from silent_edge_ai.okx_history import OKXPublicHistoryClient
from silent_edge_ai.okx_market_data import OKXPublicTradesClient
from silent_edge_ai.pipeline import MarketAnalysis, analyze_market

OKX_SYMBOLS = ("BTC/USDT", "ETH/USDT", "SOL/USDT")
TIMEFRAMES = ("5m", "15m", "1h", "4h")
INTERVALS = {5: "5m", 15: "15m", 60: "1h"}
DELTAS = {"5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
          "1h": timedelta(hours=1), "4h": timedelta(hours=4)}


@dataclass(frozen=True)
class OKXLiveAnalysisUpdate:
    symbol: str
    candle_timestamp: datetime
    analysis: MarketAnalysis
    initial: bool = False


class OKXLiveAnalyzer:
    """Bootstrap spot history and rescore only after a closed 5m candle."""

    def __init__(
        self,
        *,
        history_client: OKXPublicHistoryClient | None = None,
        stream_client: OKXPublicTradesClient | None = None,
        symbols: tuple[str, ...] = OKX_SYMBOLS,
        history_limit: int = 300,
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        if not 200 <= history_limit <= 300:
            raise ValueError("history_limit must be between 200 and 300")
        self.history_client = history_client or OKXPublicHistoryClient()
        self.stream_client = stream_client or OKXPublicTradesClient(
            status_callback=status_callback
        )
        self.symbols = tuple(symbols)
        for symbol in self.symbols:
            get_instrument(symbol)
        self.history_limit = history_limit
        self.status_callback = status_callback
        self._history: dict[str, dict[str, deque[Candle]]] = {}
        self._bootstrapped = False

    def _status(self, message: str) -> None:
        if self.status_callback:
            self.status_callback(message)

    def bootstrap(self) -> None:
        for symbol in self.symbols:
            history = self.history_client.candles_by_timeframe(
                symbol, minimum=200, limit=self.history_limit
            )
            now = datetime.now(UTC)
            closed = {
                tf: [c for c in bars if c.timestamp + DELTAS[tf] <= now]
                for tf, bars in history.items()
            }
            missing = {tf: len(bars) for tf, bars in closed.items() if len(bars) < 200}
            if missing:
                raise RuntimeError(f"{symbol}: insufficient closed history: {missing}")
            self._history[symbol] = {
                tf: deque(bars[-self.history_limit:], maxlen=self.history_limit)
                for tf, bars in closed.items()
            }
            self._status("Bootstrapped OKX " + symbol + " closed candles")
        self._bootstrapped = True

    def history_snapshot(self, symbol: str) -> dict[str, tuple[Candle, ...]]:
        if symbol not in self._history:
            raise KeyError(symbol)
        return {tf: tuple(rows) for tf, rows in self._history[symbol].items()}

    def _analyze(self, symbol: str, initial: bool) -> OKXLiveAnalysisUpdate:
        rows = {tf: list(bars) for tf, bars in self._history[symbol].items()}
        result = analyze_market(
            symbol=symbol,
            category=get_instrument(symbol).category,
            candles_by_timeframe=rows,
            volume_available=True,
        )
        return OKXLiveAnalysisUpdate(
            symbol, self._history[symbol]["5m"][-1].timestamp, result, initial
        )

    async def stream_analyses(self) -> AsyncIterator[OKXLiveAnalysisUpdate]:
        if not self._bootstrapped:
            await asyncio.to_thread(self.bootstrap)
        for symbol in self.symbols:
            yield self._analyze(symbol, True)

        groups: dict[tuple[str, datetime], dict[datetime, Candle]] = {}
        async for update in self.stream_client.stream_candles(self.symbols):
            if update.symbol not in self._history or not update.closed:
                continue
            tf = INTERVALS.get(update.interval_minutes)
            if tf is None:
                continue
            history = self._history[update.symbol][tf]
            if update.missing_intervals_before:
                self._status(
                    f"OKX gap {update.symbol} {tf}; refreshing history before analysis"
                )
                await asyncio.to_thread(self._reload_symbol, update.symbol)
                groups = {key: value for key, value in groups.items()
                          if key[0] != update.symbol}
                continue
            if history and update.candle.timestamp <= history[-1].timestamp:
                continue
            history.append(update.candle)

            if tf == "1h":
                stamp = update.candle.timestamp
                start = datetime.fromtimestamp(
                    int(stamp.timestamp()) // 14400 * 14400, tz=UTC
                )
                key = (update.symbol, start)
                group = groups.setdefault(key, {})
                group[stamp] = update.candle
                expected = [start + timedelta(hours=i) for i in range(4)]
                if all(hour in group for hour in expected):
                    bars = [group[hour] for hour in expected]
                    four_hour = Candle(
                        timestamp=start,
                        open=bars[0].open,
                        high=max(bar.high for bar in bars),
                        low=min(bar.low for bar in bars),
                        close=bars[-1].close,
                        volume=sum(bar.volume for bar in bars),
                    )
                    h4 = self._history[update.symbol]["4h"]
                    if not h4 or four_hour.timestamp > h4[-1].timestamp:
                        h4.append(four_hour)
                    groups.pop(key, None)

            if tf == "5m":
                yield self._analyze(update.symbol, False)

    def _reload_symbol(self, symbol: str) -> None:
        history = self.history_client.candles_by_timeframe(
            symbol, minimum=200, limit=self.history_limit
        )
        now = datetime.now(UTC)
        self._history[symbol] = {
            tf: deque(
                [c for c in bars if c.timestamp + DELTAS[tf] <= now][-self.history_limit:],
                maxlen=self.history_limit,
            )
            for tf, bars in history.items()
        }
        if any(len(self._history[symbol][tf]) < 200 for tf in TIMEFRAMES):
            raise RuntimeError(f"{symbol}: insufficient closed history after resync")
