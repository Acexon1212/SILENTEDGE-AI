from datetime import UTC, datetime

from silent_edge_ai.liquidity_intelligence import analyze_liquidity_intelligence
from silent_edge_ai.models import Candle
from silent_edge_ai.sessions import SessionContext
from silent_edge_ai.structure import StructureAnalysis, StructureEvent, SwingPoint


def test_empty_series_returns_unavailable_metrics():
    result = analyze_liquidity_intelligence(
        candles=[],
        structure=StructureAnalysis((), (), ()),
        session=SessionContext((), False, None, None, False),
        relative_volume=None,
        atr_value=None,
        rsi_value=None,
        timeframe_directions=[None, None, None, None],
    )
    assert result.directional_vote is None
    assert result.crowd_panic_index is None
    assert result.reward_risk_to_liquidity is None


def test_displacement_velocity_is_body_divided_by_atr():
    candle = Candle(
        datetime(2026, 1, 1, tzinfo=UTC),
        100, 104, 99, 103, 100,
    )
    swing = SwingPoint(
        "HIGH", 110, datetime(2025, 12, 31, tzinfo=UTC),
        datetime(2025, 12, 31, tzinfo=UTC), 0, 2,
    )
    result = analyze_liquidity_intelligence(
        candles=[candle],
        structure=StructureAnalysis(
            (swing,),
            (StructureEvent(
                "LIQUIDITY_SWEEP", "BULLISH", 99.0,
                datetime(2025, 12, 31, 23, 45, tzinfo=UTC), 0,
                datetime(2025, 12, 31, 23, 44, tzinfo=UTC),
            ),),
            (),
        ),
        session=SessionContext((), False, None, None, False),
        relative_volume=1.0,
        atr_value=1.0,
        rsi_value=55.0,
        timeframe_directions=[1, 1, 1, 1],
    )
    assert result.displacement_velocity_atr == 3.0
    assert result.mtf_confluence == 100
    assert result.reward_risk_qualified is True
    assert result.reward_risk_to_liquidity == 7 / 1.5
    assert result.directional_vote == 1


def test_smart_money_requires_a_sweep_before_displacement():
    candle = Candle(
        datetime(2026, 1, 1, tzinfo=UTC),
        100, 104, 99, 103, 100,
    )
    swing = SwingPoint(
        "HIGH", 110, datetime(2025, 12, 31, tzinfo=UTC),
        datetime(2025, 12, 31, tzinfo=UTC), 0, 2,
    )
    same_candle_sweep = StructureEvent(
        "LIQUIDITY_SWEEP", "BULLISH", 99.0,
        candle.timestamp, 0, candle.timestamp,
    )
    result = analyze_liquidity_intelligence(
        candles=[candle],
        structure=StructureAnalysis((swing,), (same_candle_sweep,), ()),
        session=SessionContext((), False, None, None, False),
        relative_volume=1.0,
        atr_value=1.0,
        rsi_value=55.0,
        timeframe_directions=[1, 1, 1, 1],
    )
    assert result.directional_vote is None
    assert "NO_RECENT_LIQUIDITY_SWEEP" in result.reasons


def test_invalid_equal_swing_tolerance_is_rejected():
    candle = Candle(
        datetime(2026, 1, 1, tzinfo=UTC),
        100, 101, 99, 100, 100,
    )
    import pytest

    with pytest.raises(ValueError, match="tolerance"):
        analyze_liquidity_intelligence(
            candles=[candle],
            structure=StructureAnalysis((), (), ()),
            session=SessionContext((), False, None, None, False),
            relative_volume=1.0,
            atr_value=1.0,
            rsi_value=50.0,
            timeframe_directions=[1, 1, 1, 1],
            tolerance=0,
        )



def test_missing_displacement_is_not_reported_as_direction_conflict():
    candle = Candle(
        datetime(2026, 1, 1, tzinfo=UTC),
        100, 104, 99, 103, 100,
    )
    swing = SwingPoint(
        "HIGH", 110, datetime(2025, 12, 31, tzinfo=UTC),
        datetime(2025, 12, 31, tzinfo=UTC), 0, 2,
    )
    sweep = StructureEvent(
        "LIQUIDITY_SWEEP", "BULLISH", 99.0,
        datetime(2025, 12, 31, 23, 45, tzinfo=UTC), 0,
        datetime(2025, 12, 31, 23, 44, tzinfo=UTC),
    )
    result = analyze_liquidity_intelligence(
        candles=[candle],
        structure=StructureAnalysis((swing,), (sweep,), ()),
        confirmation_structure=StructureAnalysis((), (), ()),
        session=SessionContext((), False, None, None, False),
        relative_volume=1.0,
        atr_value=1.0,
        rsi_value=55.0,
        timeframe_directions=[1, 1, 1, 1],
    )
    assert "DISPLACEMENT_NOT_CONFIRMED_AFTER_SWEEP" in result.reasons
    assert "SWEEP_DISPLACEMENT_DIRECTION_CONFLICT" not in result.reasons
