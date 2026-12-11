"""Read-only Kraken OHLC polling analyzer for USD-quoted crypto markets."""
from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from silent_edge_ai.instruments import get_instrument
from silent_edge_ai.market_data import KrakenPublicDataClient
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import MarketAnalysis, analyze_market

KRAKEN_SYMBOLS = ("BTC/USD", "ETH/USD", "SOL/USD")
KRAKEN_PAIRS = {"BTC/USD": "XBTUSD", "ETH/USD": "ETHUSD", "SOL/USD": "SOLUSD"}
KRAKEN_INTERVALS = {"5m": 5, "15m": 15, "1h": 60, "4h": 240}
DELTAS = {"5m": timedelta(minutes=5), "15m": timedelta(minutes=15),
          "1h": timedelta(hours=1), "4h": timedelta(hours=4)}


@dataclass(frozen=True)
class KrakenLiveAnalysisUpdate:
    symbol: str
    candle_timestamp: datetime
    analysis: MarketAnalysis
    initial: bool = False


class KrakenLiveAnalyzer:
    """Poll closed Kraken OHLC candles and analyze only newly closed 5m bars."""

    def __init__(
        self,
        *,
        data_client: KrakenPublicDataClient | None = None,
        symbols: tuple[str, ...] = KRAKEN_SYMBOLS,
        history_limit: int = 300,
        poll_seconds: float = 20.0,
        status_callback: Callable[[str], None] | None = None,
    ) -> None:
        if not 200 <= history_limit <= 720:
            raise ValueError("history_limit must be between 200 and 720")
        if poll_seconds < 10:
            raise ValueError("poll_seconds must be at least 10")
        self.data_client = data_client or KrakenPublicDataClient()
        self.symbols = tuple(symbols)
        for symbol in self.symbols:
            if symbol not in KRAKEN_PAIRS:
                raise ValueError(f"Unsupported Kraken USD pair: {symbol}")
            get_instrument(symbol)
        self.history_limit = history_limit
        self.poll_seconds = poll_seconds
        self.status_callback = status_callback
        self._history: dict[str, dict[str, deque[Candle]]] = {}
        self._bootstrapped = False

    def _status(self, message: str) -> None:
        if self.status_callback:
            self.status_callback(message)

    def _fetch_symbol(self, symbol: str) -> dict[str, list[Candle]]:
        pair = KRAKEN_PAIRS[symbol]
        now = datetime.now(UTC)
        result: dict[str, list[Candle]] = {}
        for index, (timeframe, interval) in enumerate(KRAKEN_INTERVALS.items()):
            if index:
                time.sleep(1.1)
            rows = self.data_client.get_ohlc(pair=pair, interval=interval)
            closed = [
                candle for candle in rows
                if candle.timestamp + DELTAS[timeframe] <= now
            ]
            result[timeframe] = closed[-self.history_limit:]
        insufficient = {
            timeframe: len(rows) for timeframe, rows in result.items()
            if len(rows) < 200
        }
        if insufficient:
            raise RuntimeError(
                f"{symbol}: insufficient closed Kraken history: {insufficient}"
            )
        return result

    def bootstrap(self) -> None:
        for symbol in self.symbols:
            history = self._fetch_symbol(symbol)
            self._history[symbol] = {
                timeframe: deque(rows, maxlen=self.history_limit)
                for timeframe, rows in history.items()
            }
            self._status(f"Bootstrapped Kraken {symbol} closed candles")
        self._bootstrapped = True

    def history_snapshot(self, symbol: str) -> dict[str, tuple[Candle, ...]]:
        if symbol not in self._history:
            raise KeyError(symbol)
        return {timeframe: tuple(rows) for timeframe, rows in self._history[symbol].items()}

    def _analyze(self, symbol: str, initial: bool) -> KrakenLiveAnalysisUpdate:
        rows = {timeframe: list(bars) for timeframe, bars in self._history[symbol].items()}
        analysis = analyze_market(
            symbol=symbol,
            category=get_instrument(symbol).category,
            candles_by_timeframe=rows,
            volume_available=True,
        )
        return KrakenLiveAnalysisUpdate(
            symbol, self._history[symbol]["5m"][-1].timestamp, analysis, initial
        )

    async def stream_analyses(self) -> AsyncIterator[KrakenLiveAnalysisUpdate]:
        if not self._bootstrapped:
            await asyncio.to_thread(self.bootstrap)
        for symbol in self.symbols:
            yield self._analyze(symbol, True)

        while True:
            for symbol in self.symbols:
                try:
                    latest = await asyncio.to_thread(
                        self.data_client.get_ohlc, KRAKEN_PAIRS[symbol], 5
                    )
                    now = datetime.now(UTC)
                    closed = [
                        candle for candle in latest
                        if candle.timestamp + DELTAS["5m"] <= now
                    ]
                    history = self._history[symbol]["5m"]
                    new_rows = [c for c in closed if not history or c.timestamp > history[-1].timestamp]
                    if not new_rows:
                        continue
                    refreshed = await asyncio.to_thread(self._fetch_symbol, symbol)
                    self._history[symbol] = {
                        timeframe: deque(rows, maxlen=self.history_limit)
                        for timeframe, rows in refreshed.items()
                    }
                    self._status(f"Updated Kraken {symbol} closed 5m candle")
                    yield self._analyze(symbol, False)
                except (OSError, RuntimeError, ValueError, TypeError) as exc:
                    self._status(f"Kraken {symbol} data error: {type(exc).__name__}: {exc}")
            await asyncio.sleep(self.poll_seconds)
