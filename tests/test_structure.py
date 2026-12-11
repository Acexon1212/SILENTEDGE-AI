from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.models import Candle
from silent_edge_ai.structure import analyze_market_structure


def make_candles(rows):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        Candle(start + timedelta(minutes=index), *row)
        for index, row in enumerate(rows)
    ]


def test_swing_is_only_available_after_right_confirmation_bars():
    candles = make_candles([
        (2, 3, 1, 2, 10),
        (3, 4, 2, 3, 10),
        (4, 8, 3, 7, 10),
        (3, 5, 2, 4, 10),
        (2, 4, 1, 3, 10),
    ])
    result = analyze_market_structure(candles, pivot_left=2, pivot_right=2)
    high = next(point for point in result.swings if point.kind == "HIGH")
    assert high.pivot_index == 2
    assert high.confirmation_index == 4
    assert high.confirmed_time == candles[4].timestamp


def test_close_beyond_confirmed_swing_is_bullish_bos():
    candles = make_candles([
        (2, 3, 1, 2, 10),
        (3, 4, 2, 3, 10),
        (4, 8, 3, 7, 10),
        (3, 5, 2, 4, 10),
        (2, 4, 1, 3, 10),
        (8, 10, 7, 9, 10),
    ])
    result = analyze_market_structure(candles, pivot_left=2, pivot_right=2)
    bos = [event for event in result.events if event.kind == "BOS"]
    assert any(event.direction == "BULLISH" and event.candle_index == 5 for event in bos)


def test_wick_through_swing_and_close_back_is_sweep():
    candles = make_candles([
        (2, 3, 1, 2, 10),
        (3, 4, 2, 3, 10),
        (4, 8, 3, 7, 10),
        (3, 5, 2, 4, 10),
        (2, 4, 1, 3, 10),
        (7, 9, 6, 7, 10),
    ])
    result = analyze_market_structure(candles, pivot_left=2, pivot_right=2)
    sweeps = [event for event in result.events if event.kind == "LIQUIDITY_SWEEP"]
    assert any(event.direction == "BEARISH" and event.candle_index == 5 for event in sweeps)


def test_three_candle_fair_value_gap():
    bullish = make_candles([
        (10, 12, 9, 11, 10),
        (12, 15, 11, 14, 10),
        (16, 18, 15, 17, 10),
    ])
    result = analyze_market_structure(bullish)
    assert len(result.fair_value_gaps) == 1
    gap = result.fair_value_gaps[0]
    assert gap.direction == "BULLISH"
    assert (gap.lower, gap.upper) == (12, 15)
    assert gap.candle_index == 2


def test_bearish_fvg_is_detected():
    candles = make_candles([
        (16, 18, 15, 17, 10),
        (14, 17, 12, 13, 10),
        (10, 13, 8, 9, 10),
    ])
    result = analyze_market_structure(candles)
    gap = result.fair_value_gaps[0]
    assert gap.direction == "BEARISH"
    assert (gap.lower, gap.upper) == (13, 15)


def test_non_chronological_candles_are_rejected():
    candles = make_candles([
        (2, 3, 1, 2, 10),
        (3, 4, 2, 3, 10),
    ])
    with pytest.raises(ValueError, match="chronological"):
        analyze_market_structure(candles[::-1])


def test_empty_candle_input_is_safe():
    result = analyze_market_structure([])
    assert result.swings == ()
    assert result.events == ()
    assert result.fair_value_gaps == ()



def test_bearish_choch_after_bullish_structure_is_detected():
    candles = make_candles([
        (2, 3, 1, 2, 10),
        (3, 4, 2, 3, 10),
        (4, 8, 3, 7, 10),
        (3, 5, 2, 4, 10),
        (2, 4, 1, 3, 10),
        (8, 10, 7, 9, 10),  # bullish BOS
        (8, 9, 6, 8, 10),
        (7, 8, 5, 6, 10),
        (6, 7, 4, 5, 10),  # swing low
        (6, 7, 5, 6, 10),
        (7, 8, 6, 7, 10),  # confirms swing low
        (4, 5, 2, 3, 10),  # close below confirmed low: bearish CHoCH
    ])
    result = analyze_market_structure(candles, pivot_left=2, pivot_right=2)
    assert any(
        event.kind == "CHOCH" and event.direction == "BEARISH"
        and event.candle_index == 11
        for event in result.events
    )



def test_bearish_break_after_bullish_bos_is_choch():
    candles = make_candles([
        (2, 3, 1, 2, 10),
        (3, 4, 2, 3, 10),
        (4, 8, 3, 7, 10),
        (3, 5, 2, 4, 10),
        (2, 4, 1, 3, 10),
        (8, 10, 7, 9, 10),
        (7, 8, 5, 6, 10),
        (6, 7, 4, 5, 10),
        (7, 8, 5, 7, 10),
        (8, 9, 6, 8, 10),
        (5, 7, 2, 3, 10),
    ])
    result = analyze_market_structure(candles, pivot_left=2, pivot_right=2)
    assert any(
        event.kind == "BOS" and event.direction == "BULLISH"
        for event in result.events
    )
    assert any(
        event.kind == "CHOCH"
        and event.direction == "BEARISH"
        and event.candle_index == 10
        for event in result.events
    )
