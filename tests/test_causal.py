from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.backtest import BacktestSetup
from silent_edge_ai.causal import build_causal_setups
from silent_edge_ai.models import Candle


def candle(timestamp, close):
    return Candle(
        timestamp=timestamp, open=close, high=close + 1, low=close - 1,
        close=close, volume=100,
    )


def test_only_fully_closed_higher_timeframe_candles_are_exposed():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    five_minute = [candle(start + timedelta(minutes=5 * i), 100 + i) for i in range(3)]
    hourly = [candle(start, 100), candle(start + timedelta(hours=1), 110)]
    observed = []

    def builder(decision_time, history):
        observed.append((decision_time, history))
        return None

    build_causal_setups(
        {"5m": five_minute, "1h": hourly}, builder, decision_timeframe="5m"
    )

    first_time, first_history = observed[0]
    assert first_time == start + timedelta(minutes=5)
    assert len(first_history["5m"]) == 1
    assert len(first_history["1h"]) == 0

    final_time, final_history = observed[-1]
    assert final_time == start + timedelta(minutes=15)
    assert len(final_history["5m"]) == 3
    assert len(final_history["1h"]) == 0


def test_setup_must_use_decision_close_timestamp():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    data = [candle(start, 100)]
    with pytest.raises(ValueError, match="decision close"):
        build_causal_setups(
            {"5m": data},
            lambda decision, history: BacktestSetup(start, 1, 98, 104),
        )


def test_generated_setup_is_timestamped_at_bar_close():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    data = [candle(start, 100), candle(start + timedelta(minutes=5), 101)]

    def builder(decision, history):
        if len(history["5m"]) < 1:
            return None
        return BacktestSetup(decision, 1, 98, 104)

    setups = build_causal_setups({"5m": data}, builder)
    assert len(setups) == 2
    assert setups[0].signal_time == start + timedelta(minutes=5)
    assert setups[1].signal_time == start + timedelta(minutes=10)


def test_unknown_timeframe_is_rejected():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="Unsupported timeframe"):
        build_causal_setups({"5m": [candle(start, 100)], "2m": []}, lambda *_: None)
