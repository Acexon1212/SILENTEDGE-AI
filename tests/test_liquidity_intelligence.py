from datetime import UTC, datetime, timedelta

from silent_edge_ai.liquidity_intelligence import analyze_liquidity_intelligence
from silent_edge_ai.models import Candle
from silent_edge_ai.sessions import SessionContext
from silent_edge_ai.structure import StructureAnalysis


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
    result = analyze_liquidity_intelligence(
        candles=[candle],
        structure=StructureAnalysis((), (), ()),
        session=SessionContext((), False, None, None, False),
        relative_volume=1.0,
        atr_value=2.0,
        rsi_value=55.0,
        timeframe_directions=[1, 1, 1, 1],
    )
    assert result.displacement_velocity_atr == 1.5
    assert result.mtf_confluence == 100
    assert result.directional_vote == 1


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
