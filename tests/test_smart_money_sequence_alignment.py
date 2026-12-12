from datetime import UTC, datetime

from silent_edge_ai.liquidity_intelligence import analyze_liquidity_intelligence
from silent_edge_ai.models import Candle
from silent_edge_ai.sessions import SessionContext
from silent_edge_ai.structure import StructureAnalysis, StructureEvent, SwingPoint


def _inputs(*, displacement_direction: str = "BULLISH", displacement_time=None, latest_time=None):
    latest_time = latest_time or datetime(2026, 1, 2, 0, 15, tzinfo=UTC)
    latest = Candle(latest_time, 102.0, 103.5, 101.5, 103.0, 100.0)
    swing = SwingPoint(
        "HIGH", 110.0,
        datetime(2026, 1, 1, 12, 0, tzinfo=UTC),
        datetime(2026, 1, 1, 12, 10, tzinfo=UTC),
        10, 12,
    )
    sweep = StructureEvent(
        "LIQUIDITY_SWEEP", "BULLISH", 99.0,
        datetime(2026, 1, 1, 23, 45, tzinfo=UTC), 20,
        datetime(2026, 1, 1, 23, 30, tzinfo=UTC),
    )
    displacement = StructureEvent(
        # This event was emitted by structure analysis only after meeting
        # the 1.5x ATR threshold at its own candle close. Current ATR may differ.
        "DISPLACEMENT", displacement_direction, 1.2,
        displacement_time or datetime(2026, 1, 2, 0, 5, tzinfo=UTC),
        30, datetime(2026, 1, 2, 0, 5, tzinfo=UTC),
    )
    return latest, swing, sweep, displacement


def _analyze(latest, swing, sweep, displacement):
    return analyze_liquidity_intelligence(
        candles=[latest],
        structure=StructureAnalysis((swing,), (sweep,), ()),
        confirmation_structure=StructureAnalysis((), (displacement,), ()),
        session=SessionContext((), False, None, None, False),
        relative_volume=1.5,
        atr_value=1.0,
        rsi_value=55.0,
        timeframe_directions=[1, 1, 1, 1],
    )


def test_smart_money_uses_prior_displacement_when_latest_candle_is_later_bos():
    latest, swing, sweep, displacement = _inputs()
    result = _analyze(latest, swing, sweep, displacement)

    assert result.displacement_velocity_atr == 1.2
    assert result.directional_vote == 1
    assert result.status == "CONFIRMED_BULLISH"


def test_smart_money_rejects_displacement_that_conflicts_with_sweep():
    latest, swing, sweep, displacement = _inputs(displacement_direction="BEARISH")
    result = _analyze(latest, swing, sweep, displacement)

    assert result.directional_vote is None
    assert "SWEEP_DISPLACEMENT_DIRECTION_CONFLICT" in result.reasons


def test_smart_money_rejects_displacement_older_than_confirmation_window():
    latest, swing, sweep, displacement = _inputs(
        displacement_time=datetime(2026, 1, 2, 0, 0, tzinfo=UTC),
        latest_time=datetime(2026, 1, 2, 0, 20, tzinfo=UTC),
    )
    result = _analyze(latest, swing, sweep, displacement)

    assert result.directional_vote is None
    assert "DISPLACEMENT_NOT_CONFIRMED_AFTER_SWEEP" in result.reasons
