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


def test_decision_start_skips_training_and_history_is_bounded():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    data = [candle(start + timedelta(minutes=5 * i), 100 + i) for i in range(8)]
    observed = []

    def builder(decision, history):
        observed.append((decision, history["5m"]))

    build_causal_setups(
        {"5m": data},
        builder,
        decision_start_time=start + timedelta(minutes=25),
        max_history_candles=3,
    )

    assert len(observed) == 4
    assert observed[0][0] == start + timedelta(minutes=25)
    assert len(observed[0][1]) == 3
    assert observed[0][1][-1].timestamp == start + timedelta(minutes=20)
    assert len(observed[-1][1]) == 3


def test_invalid_causal_window_is_rejected():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    data = [candle(start, 100)]
    with pytest.raises(ValueError, match="positive"):
        build_causal_setups({"5m": data}, lambda *_: None, max_history_candles=0)
    with pytest.raises(ValueError, match="timezone-aware"):
        build_causal_setups(
            {"5m": data}, lambda *_: None,
            decision_start_time=datetime(2026, 1, 1),
        )


def test_causal_group_end_time_is_exclusive_to_prevent_fold_boundary_duplicates():
    from silent_edge_ai.causal import build_causal_setup_groups

    start = datetime(2026, 1, 1, tzinfo=UTC)
    data = [candle(start + timedelta(minutes=5 * i), 100 + i) for i in range(4)]
    observed = []

    def builder(decision, history):
        observed.append(decision)
        return {}

    build_causal_setup_groups(
        {"5m": data}, builder,
        decision_start_time=start + timedelta(minutes=5),
        decision_end_time=start + timedelta(minutes=15),
    )
    assert observed == [start + timedelta(minutes=5), start + timedelta(minutes=10)]


def test_appending_future_candles_cannot_change_prior_decision_history():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    original = [
        candle(start + timedelta(minutes=5 * i), 100 + i)
        for i in range(4)
    ]
    extended = original + [
        candle(start + timedelta(minutes=5 * i), 10_000 + i)
        for i in range(4, 8)
    ]

    def snapshot(rows):
        observed = []

        def builder(decision, history):
            observed.append((
                decision,
                tuple((item.timestamp, item.close) for item in history["5m"]),
            ))

        build_causal_setups({"5m": rows}, builder)
        return observed

    baseline = snapshot(original)
    with_future = snapshot(extended)

    assert with_future[:len(baseline)] == baseline
