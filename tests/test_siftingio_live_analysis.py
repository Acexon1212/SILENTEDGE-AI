import asyncio
from collections import deque
from datetime import UTC, datetime, timedelta

from silent_edge_ai.live_market import CandleUpdate
from silent_edge_ai.models import Candle
from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveAnalyzer


def make_candles(count=220):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        Candle(
            timestamp=start + timedelta(minutes=index),
            open=100 + index * 0.2,
            high=101 + index * 0.2,
            low=99 + index * 0.2,
            close=100.05 + index * 0.2,
            volume=100 + index,
        )
        for index in range(count)
    ]


def test_closed_only_filter_removes_current_unclosed_bar():
    now = datetime(2026, 1, 1, 1, 2, tzinfo=UTC)
    candles = {
        "5m": [
            Candle(now - timedelta(minutes=10), 1, 2, 0.5, 1.5, 0),
            Candle(now - timedelta(minutes=2), 1, 2, 0.5, 1.5, 0),
        ],
        "15m": [Candle(now - timedelta(minutes=10), 1, 2, 0.5, 1.5, 0)],
        "1h": [Candle(now - timedelta(minutes=30), 1, 2, 0.5, 1.5, 0)],
        "4h": [Candle(now - timedelta(hours=3), 1, 2, 0.5, 1.5, 0)],
    }
    filtered = SiftingIOLiveAnalyzer._closed_only(candles, now=now)
    assert len(filtered["5m"]) == 1
    assert len(filtered["15m"]) == 0
    assert len(filtered["1h"]) == 0
    assert len(filtered["4h"]) == 0


def test_analyzer_emits_initial_and_closed_five_minute_analysis(monkeypatch):
    from silent_edge_ai import siftingio_live_analysis as module

    candles = {timeframe: make_candles() for timeframe in ("4h", "1h", "15m", "5m")}
    analyzer = SiftingIOLiveAnalyzer(
        rest_client=object(), stream_client=object(), symbols=("EUR/USD",)
    )
    analyzer._history["EUR/USD"] = {
        timeframe: deque(rows, maxlen=1000) for timeframe, rows in candles.items()
    }
    analyzer._bootstrapped = True

    class FakeStream:
        async def stream_candles(self):
            next_candle = Candle(
                timestamp=candles["5m"][-1].timestamp + timedelta(minutes=5),
                open=145, high=146, low=144, close=145.5, volume=200,
            )
            yield CandleUpdate("EUR/USD", 5, next_candle, True, 0)

    analyzer.stream_client = FakeStream()
    original = module.analyze_market
    calls = []

    def counted_analyze(**kwargs):
        calls.append(kwargs["symbol"])
        return original(**kwargs)

    monkeypatch.setattr(module, "analyze_market", counted_analyze)

    async def collect():
        return [item async for item in analyzer.stream_analyses()]

    updates = asyncio.run(collect())
    assert len(updates) == 2
    assert updates[0].initial is True
    assert updates[1].initial is False
    assert updates[1].symbol == "EUR/USD"
    assert calls == ["EUR/USD", "EUR/USD"]



def test_bootstrap_keeps_successful_symbols_when_another_symbol_fails(monkeypatch):
    from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveError

    analyzer = SiftingIOLiveAnalyzer(
        rest_client=object(),
        stream_client=object(),
        symbols=("EUR/USD", "GBP/USD"),
    )

    def bootstrap_symbol(symbol):
        if symbol == "GBP/USD":
            raise SiftingIOLiveError("temporary HTTP 503", code="provider_error")
        analyzer._history[symbol] = {
            timeframe: deque(make_candles(), maxlen=2000)
            for timeframe in ("5m", "15m", "1h", "4h")
        }

    monkeypatch.setattr(analyzer, "_bootstrap_symbol", bootstrap_symbol)
    analyzer.bootstrap()

    assert analyzer._bootstrapped is True
    assert "EUR/USD" in analyzer._history
    assert "GBP/USD" not in analyzer._history
    assert "temporary HTTP 503" in analyzer.bootstrap_errors["GBP/USD"]


def test_bootstrap_fails_when_no_symbol_has_usable_history(monkeypatch):
    import pytest
    from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveError

    analyzer = SiftingIOLiveAnalyzer(
        rest_client=object(),
        stream_client=object(),
        symbols=("EUR/USD",),
    )

    def fail_bootstrap(_symbol):
        raise SiftingIOLiveError("provider unavailable", code="provider_error")

    monkeypatch.setattr(analyzer, "_bootstrap_symbol", fail_bootstrap)
    with pytest.raises(SiftingIOLiveError, match="No SiftingIO markets"):
        analyzer.bootstrap()
