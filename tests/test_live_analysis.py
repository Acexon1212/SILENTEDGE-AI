"""Tests for closed-candle live analysis input validation."""
from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.biquote_market_data import BiQuoteCandle
from silent_edge_ai.live_analysis import closed_candles_by_timeframe
from silent_edge_ai.models import Candle


class StubProvider:
    def __init__(self, count: int = 220):
        self.count = count
        self.calls: list[tuple[str, str, int]] = []

    def candles(self, symbol: str, interval: str, limit: int) -> list[BiQuoteCandle]:
        self.calls.append((symbol, interval, limit))
        step = {"4h": 240, "1h": 60, "15m": 15, "5m": 5}[interval]
        start = datetime(2025, 1, 1, tzinfo=UTC)
        return [
            BiQuoteCandle(
                symbol,
                interval,
                Candle(
                    start + timedelta(minutes=i * step),
                    100 + i * 0.01,
                    101 + i * 0.01,
                    99 + i * 0.01,
                    100.5 + i * 0.01,
                    0,
                ),
                i == self.count - 1,
                0,
            )
            for i in range(self.count)
        ]


def test_live_loader_uses_only_closed_candles_for_all_four_timeframes():
    provider = StubProvider()
    result = closed_candles_by_timeframe(provider, "EUR/USD")
    assert set(result) == {"4h", "1h", "15m", "5m"}
    assert all(len(rows) == 219 for rows in result.values())
    start = datetime(2025, 1, 1, tzinfo=UTC)
    step_by_timeframe = {"4h": 240, "1h": 60, "15m": 15, "5m": 5}
    for timeframe, rows in result.items():
        assert rows[-1].timestamp == start + timedelta(
            minutes=218 * step_by_timeframe[timeframe]
        )
    assert len(provider.calls) == 4


def test_live_loader_rejects_insufficient_history():
    with pytest.raises(ValueError, match="at least 200 closed"):
        closed_candles_by_timeframe(StubProvider(100), "EUR/USD")


def test_live_loader_rejects_unknown_index_symbol_before_provider_call():
    provider = StubProvider()
    with pytest.raises(ValueError, match="Unknown research instrument"):
        closed_candles_by_timeframe(provider, "US100")
    assert provider.calls == []
