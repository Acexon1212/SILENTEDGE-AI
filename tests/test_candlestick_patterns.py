from datetime import UTC, datetime, timedelta

from silent_edge_ai.candlestick_patterns import detect_candlestick_patterns
from silent_edge_ai.models import Candle


def candle(index, open_, high, low, close):
    return Candle(
        timestamp=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=index),
        open=open_, high=high, low=low, close=close, volume=100,
    )


def test_detects_bullish_engulfing():
    data = [
        candle(0, 10, 11, 8, 9),
        candle(1, 8.5, 12, 8, 11.5),
    ]
    found = detect_candlestick_patterns(data)
    assert any(item.name == "BULLISH_ENGULFING" and item.direction == 1 for item in found)


def test_detects_bearish_engulfing():
    data = [
        candle(0, 9, 11, 8, 10),
        candle(1, 10.5, 11, 7, 7.5),
    ]
    found = detect_candlestick_patterns(data)
    assert any(item.name == "BEARISH_ENGULFING" and item.direction == -1 for item in found)


def test_pattern_detection_rejects_invalid_lookback():
    assert detect_candlestick_patterns([], lookback=1) == ()


def test_detects_doji():
    found = detect_candlestick_patterns([candle(0, 10.0, 11.0, 9.0, 10.05)])
    assert any(item.name == "DOJI" and item.direction == 0 for item in found)
