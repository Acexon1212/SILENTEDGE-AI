from datetime import UTC, datetime, timedelta

from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import _trend_pullback_setup_vote
from silent_edge_ai.structure import StructureAnalysis, StructureEvent


def _trend_candles(count: int = 80, *, bullish: bool = True) -> list[Candle]:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = []
    for index in range(count):
        close = 100 + index * (0.4 if bullish else -0.4)
        open_price = close - 0.05 if bullish else close + 0.05
        candles.append(Candle(
            timestamp=start + timedelta(minutes=15 * index),
            open=open_price,
            high=max(open_price, close) + 0.15,
            low=min(open_price, close) - 0.15,
            close=close,
            volume=100.0,
        ))
    return candles


def _confirmation_after(pullback_candle: Candle, direction: str):
    start = pullback_candle.timestamp + timedelta(minutes=15)
    candles = [
        Candle(
            timestamp=start + timedelta(minutes=5 * index),
            open=120.0,
            high=120.4,
            low=119.8,
            close=120.2,
            volume=50.0,
        )
        for index in range(3)
    ]
    event = StructureEvent(
        "BOS", direction, 120.0, candles[-1].timestamp, 2,
        candles[0].timestamp,
    )
    return candles, StructureAnalysis((), (event,), ())


def test_trend_pullback_playbook_confirms_without_liquidity_sweep_or_displacement():
    setup = _trend_candles()
    # Make the last 15m candle probe the EMA20 area, then close bullish above it.
    from silent_edge_ai.indicators import ema

    fast = ema([row.close for row in setup], 20)[-1]
    last = setup[-1]
    setup[-1] = Candle(
        timestamp=last.timestamp,
        open=last.open,
        high=last.high,
        low=fast - 0.05,
        close=last.close,
        volume=last.volume,
    )
    confirmation_candles, confirmation = _confirmation_after(setup[-1], "BULLISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=confirmation,
        confirmation_candles=confirmation_candles,
    )

    assert vote == 1
    assert status == "TREND_PULLBACK_CONFIRMED"



def test_trend_pullback_rejects_a_stale_5m_structure_trigger():
    setup = _trend_candles()
    from silent_edge_ai.indicators import ema

    fast = ema([row.close for row in setup], 20)[-1]
    last = setup[-1]
    setup[-1] = Candle(
        timestamp=last.timestamp,
        open=last.open,
        high=last.high,
        low=fast - 0.05,
        close=last.close,
        volume=last.volume,
    )
    confirmation_candles, _ = _confirmation_after(setup[-1], "BULLISH")
    stale_event = StructureEvent(
        "BOS", "BULLISH", 120.0,
        confirmation_candles[1].timestamp, 1,
        confirmation_candles[0].timestamp,
    )
    stale_confirmation = StructureAnalysis((), (stale_event,), ())

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=stale_confirmation,
        confirmation_candles=confirmation_candles,
    )

    assert vote is None
    assert status == "WAIT: no 5m BOS/CHoCH after the 15m pullback"


def test_trend_pullback_playbook_waits_without_a_later_structure_trigger():
    setup = _trend_candles()
    from silent_edge_ai.indicators import ema

    fast = ema([row.close for row in setup], 20)[-1]
    last = setup[-1]
    setup[-1] = Candle(
        timestamp=last.timestamp,
        open=last.open,
        high=last.high,
        low=fast - 0.05,
        close=last.close,
        volume=last.volume,
    )
    confirmation_candles, _ = _confirmation_after(setup[-1], "BULLISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=StructureAnalysis((), (), ()),
        confirmation_candles=confirmation_candles,
    )

    assert vote is None
    assert status == "WAIT: no 5m BOS/CHoCH after the 15m pullback"


def test_trend_pullback_playbook_rejects_misaligned_higher_timeframes():
    setup = _trend_candles()
    confirmation_candles, confirmation = _confirmation_after(setup[-1], "BULLISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=0,
        setup_candles=setup,
        confirmation=confirmation,
        confirmation_candles=confirmation_candles,
    )

    assert vote is None
    assert status == "WAIT: 4h and 1h trend are not aligned"



def test_trend_pullback_rejects_a_deep_break_through_ema20():
    from silent_edge_ai.indicators import ema

    setup = _trend_candles()
    fast = ema([row.close for row in setup], 20)[-1]
    last = setup[-1]
    setup[-1] = Candle(
        timestamp=last.timestamp,
        open=last.open,
        high=last.high,
        low=fast - 5.0,
        close=last.close,
        volume=last.volume,
    )
    confirmation_candles, confirmation = _confirmation_after(setup[-1], "BULLISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=confirmation,
        confirmation_candles=confirmation_candles,
    )

    assert vote is None
    assert status == "WAIT: no 15m EMA20 pullback and rejection"
