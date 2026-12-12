from datetime import UTC, datetime, timedelta

from silent_edge_ai.indicators import ema
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import (
    _confirmed_swing_direction,
    _direction,
    _trend_pullback_setup_vote,
)
from silent_edge_ai.structure import StructureAnalysis, StructureEvent, SwingPoint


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


def _with_ema20_pullback(candles: list[Candle], *, bullish: bool) -> list[Candle]:
    fast = ema([row.close for row in candles], 20)[-1]
    last = candles[-1]
    candles[-1] = Candle(
        timestamp=last.timestamp,
        open=last.open,
        high=last.high if bullish else fast + 0.05,
        low=fast - 0.05 if bullish else last.low,
        close=last.close,
        volume=last.volume,
    )
    return candles


def _confirmation_after(pullback_candle: Candle, direction: str):
    start = pullback_candle.timestamp + timedelta(minutes=15)
    rows = (
        [
            (120.0, 120.4, 119.8, 120.1),
            (120.2, 121.0, 120.1, 120.8),
            (120.8, 121.3, 120.6, 121.1),
            (120.7, 121.0, 119.95, 120.9),
        ]
        if direction == "BULLISH"
        else [
            (120.0, 120.2, 119.8, 119.9),
            (119.8, 119.9, 119.0, 119.2),
            (119.2, 119.4, 118.8, 119.0),
            (119.3, 120.05, 118.9, 119.0),
        ]
    )
    candles = [
        Candle(
            timestamp=start + timedelta(minutes=5 * index),
            open=row[0],
            high=row[1],
            low=row[2],
            close=row[3],
            volume=50.0,
        )
        for index, row in enumerate(rows)
    ]
    event = StructureEvent(
        "BOS", direction, 120.0, candles[1].timestamp, 1,
        candles[0].timestamp,
    )
    return candles, StructureAnalysis((), (event,), ())


def test_trend_pullback_requires_structure_break_then_retest_before_entry():
    setup = _with_ema20_pullback(_trend_candles(), bullish=True)
    confirmation_candles, confirmation = _confirmation_after(setup[-1], "BULLISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=confirmation,
        confirmation_candles=confirmation_candles,
        confirmation_atr=1.0,
        require_retest=True,
    )

    assert vote == 1
    assert status == "TREND_PULLBACK_RETEST_CONFIRMED"


def test_trend_pullback_rejects_a_stale_5m_structure_trigger():
    setup = _with_ema20_pullback(_trend_candles(), bullish=True)
    confirmation_candles, _ = _confirmation_after(setup[-1], "BULLISH")
    last = confirmation_candles[-1]
    confirmation_candles.append(Candle(
        timestamp=last.timestamp + timedelta(minutes=5),
        open=121.0, high=121.2, low=120.7, close=121.1, volume=50.0,
    ))
    stale_event = StructureEvent(
        "BOS", "BULLISH", 120.0,
        confirmation_candles[0].timestamp, 0,
        confirmation_candles[0].timestamp,
    )

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=StructureAnalysis((), (stale_event,), ()),
        confirmation_candles=confirmation_candles,
        confirmation_atr=1.0,
    )

    assert vote is None
    assert status == "WAIT: no 5m BOS/CHoCH on the latest closed candle after the 15m pullback"


def test_trend_pullback_enters_on_the_latest_closed_5m_break_candle():
    setup = _with_ema20_pullback(_trend_candles(), bullish=True)
    confirmation_candles, _ = _confirmation_after(setup[-1], "BULLISH")
    last = confirmation_candles[-1]
    event = StructureEvent(
        "BOS", "BULLISH", 120.0, last.timestamp,
        len(confirmation_candles) - 1, confirmation_candles[-2].timestamp,
    )

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=StructureAnalysis((), (event,), ()),
        confirmation_candles=confirmation_candles,
        confirmation_atr=1.0,
    )

    assert vote == 1
    assert status == "TREND_PULLBACK_BREAK_CONFIRMED"


def test_trend_pullback_does_not_chase_a_break_without_retest():
    setup = _with_ema20_pullback(_trend_candles(), bullish=True)
    confirmation_candles, confirmation = _confirmation_after(setup[-1], "BULLISH")
    last = confirmation_candles[-1]
    confirmation_candles[-1] = Candle(
        timestamp=last.timestamp, open=121.0, high=121.3, low=120.5,
        close=121.1, volume=last.volume,
    )

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=confirmation,
        confirmation_candles=confirmation_candles,
        confirmation_atr=1.0,
        require_retest=True,
    )

    assert vote is None
    assert status == "WAIT: waiting for a 5m retest and directional reclaim of the broken level"


def test_trend_pullback_accepts_a_bearish_retest_after_the_15m_pullback():
    setup = _with_ema20_pullback(_trend_candles(bullish=False), bullish=False)
    confirmation_candles, confirmation = _confirmation_after(setup[-1], "BEARISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=-1,
        setup_candles=setup,
        confirmation=confirmation,
        confirmation_candles=confirmation_candles,
        confirmation_atr=1.0,
        require_retest=True,
    )

    assert vote == -1
    assert status == "TREND_PULLBACK_RETEST_CONFIRMED"


def test_trend_pullback_waits_without_a_structure_break():
    setup = _with_ema20_pullback(_trend_candles(), bullish=True)
    confirmation_candles, _ = _confirmation_after(setup[-1], "BULLISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=1,
        setup_candles=setup,
        confirmation=StructureAnalysis((), (), ()),
        confirmation_candles=confirmation_candles,
        confirmation_atr=1.0,
    )

    assert vote is None
    assert status == "WAIT: no 5m BOS/CHoCH on the latest closed candle after the 15m pullback"


def test_trend_pullback_rejects_misaligned_higher_timeframes():
    setup = _trend_candles()
    confirmation_candles, confirmation = _confirmation_after(setup[-1], "BULLISH")

    vote, status = _trend_pullback_setup_vote(
        context_direction=0,
        setup_candles=setup,
        confirmation=confirmation,
        confirmation_candles=confirmation_candles,
        confirmation_atr=1.0,
    )

    assert vote is None
    assert status == "WAIT: higher-timeframe EMA trend and 4H swing structure are not aligned"


def test_trend_pullback_rejects_a_deep_break_through_ema20():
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
        confirmation_atr=1.0,
    )

    assert vote is None
    assert status == "WAIT: no 15m EMA20 pullback and rejection"


def test_higher_timeframe_ema_direction_requires_price_and_slope_follow_through():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    prices = [100.0 + index * 0.1 for index in range(230)]
    aligned = [
        Candle(
            start + timedelta(hours=4 * index),
            price - 0.01, price + 0.05, price - 0.05, price, 100.0,
        )
        for index, price in enumerate(prices)
    ]
    assert _direction(aligned, (20, 50, 200), require_price_and_slope=True) == 1

    # Preserve the stacked averages briefly while price falls back below EMA20.
    prices.extend([prices[-1] - 0.8, prices[-1] - 1.0, prices[-1] - 1.2])
    weakened = [
        Candle(
            start + timedelta(hours=4 * index),
            price - 0.01, price + 0.05, price - 0.05, price, 100.0,
        )
        for index, price in enumerate(prices)
    ]
    assert _direction(weakened, (20, 50, 200)) == 1
    assert _direction(weakened, (20, 50, 200), require_price_and_slope=True) == 0


def test_confirmed_swing_direction_uses_higher_highs_and_higher_lows():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    swings = (
        SwingPoint("HIGH", 110.0, start, start, 1, 3),
        SwingPoint("LOW", 100.0, start, start, 2, 4),
        SwingPoint("HIGH", 115.0, start, start, 5, 7),
        SwingPoint("LOW", 105.0, start, start, 6, 8),
    )
    assert _confirmed_swing_direction(StructureAnalysis(swings, (), ())) == 1
