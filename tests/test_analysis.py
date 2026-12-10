"""Integration tests for candle-to-indicator analysis."""

from datetime import datetime, timedelta, timezone

import pytest

from silent_edge_ai.analysis import analyze_candles
from silent_edge_ai.models import Candle


def make_candles(count: int, close_fn=None):
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    result = []
    for index in range(count):
        close = close_fn(index) if close_fn else 100.0 + index
        result.append(
            Candle(
                timestamp=start + timedelta(hours=index),
                open=close - 0.2,
                high=close + 1.0,
                low=close - 1.0,
                close=close,
                volume=10.0,
            )
        )
    return result


def test_analysis_reports_insufficient_history_without_fabricating_values():
    snapshot = analyze_candles(make_candles(100))
    assert snapshot.ready is False
    assert snapshot.trend == "INSUFFICIENT_DATA"
    assert snapshot.ema_200 is None
    assert snapshot.rsi_14 is not None
    assert snapshot.bollinger_middle is not None


def test_analysis_calculates_full_indicator_snapshot():
    snapshot = analyze_candles(make_candles(220))
    assert snapshot.ready is True
    assert snapshot.trend == "BULLISH_ALIGNMENT"
    assert snapshot.ema_20 is not None
    assert snapshot.ema_50 is not None
    assert snapshot.ema_200 is not None
    assert snapshot.rsi_14 == 100.0
    assert snapshot.bollinger_lower is not None
    assert snapshot.bollinger_middle is not None
    assert snapshot.bollinger_upper is not None
    assert snapshot.to_dict()["timestamp"].endswith("+00:00")


def test_analysis_rejects_empty_candles():
    with pytest.raises(ValueError, match="At least one"):
        analyze_candles([])


def test_analysis_rejects_out_of_order_candles():
    candles = make_candles(3)
    candles[1], candles[2] = candles[2], candles[1]
    with pytest.raises(ValueError, match="strictly increasing"):
        analyze_candles(candles)
