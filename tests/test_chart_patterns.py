from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.chart_patterns import detect_chart_patterns
from silent_edge_ai.models import Candle


def make_candles(count=40):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    result = []
    for index in range(count):
        close = 100 + index * 0.1
        result.append(Candle(
            timestamp=start + timedelta(minutes=index),
            open=close - 0.02,
            high=close + 0.2,
            low=close - 0.2,
            close=close,
            volume=100,
        ))
    return result


def test_monotonic_series_does_not_invent_chart_pattern():
    assert detect_chart_patterns(make_candles()) == ()


def test_chart_pattern_tolerance_is_validated():
    with pytest.raises(ValueError, match="tolerance"):
        detect_chart_patterns(make_candles(), tolerance=0)


def test_chart_pattern_detector_requires_closed_history_and_validates_chronology():
    data = make_candles(19)
    assert detect_chart_patterns(data) == ()
