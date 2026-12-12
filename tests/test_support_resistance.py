from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.models import Candle
from silent_edge_ai.structure import (
    StructureAnalysis,
    StructureEvent,
    SwingPoint,
)
from silent_edge_ai.support_resistance import analyze_support_resistance


def make_candles(count: int = 6, close: float = 100.0) -> list[Candle]:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    return [
        Candle(start + timedelta(minutes=5 * index), close, close + 2,
               close - 2, close, 10)
        for index in range(count)
    ]


def swing(kind: str, price: float, candles: list[Candle],
          pivot_index: int, confirmation_index: int) -> SwingPoint:
    return SwingPoint(
        kind=kind,
        price=price,
        pivot_time=candles[pivot_index].timestamp,
        confirmed_time=candles[confirmation_index].timestamp,
        pivot_index=pivot_index,
        confirmation_index=confirmation_index,
    )


def test_builds_nearest_confirmed_support_and_resistance_candidates():
    candles = make_candles()
    structure = StructureAnalysis(
        swings=(
            swing("HIGH", 110, candles, 0, 2),
            swing("LOW", 90, candles, 1, 3),
            swing("HIGH", 105, candles, 2, 4),
            swing("LOW", 95, candles, 3, 5),
            swing("HIGH", 99, candles, 4, 5),
            swing("LOW", 101, candles, 4, 5),
        ),
        events=(),
        fair_value_gaps=(),
    )

    result = analyze_support_resistance(
        candles=candles, structure=structure, timeframe="5m"
    )

    assert result.reference_close == 100
    assert [level.price for level in result.support] == [95, 90]
    assert [level.price for level in result.resistance] == [105, 110]
    assert {level.price for level in result.broken} == {99, 101}
    assert result.support[0].age_bars == 0
    assert result.support[1].distance_percent == pytest.approx(10.0)


def test_bos_or_choch_invalidates_the_referenced_swing_level():
    candles = make_candles()
    broken_pivot = candles[2].timestamp
    structure = StructureAnalysis(
        swings=(
            swing("HIGH", 105, candles, 2, 4),
            swing("LOW", 95, candles, 3, 5),
        ),
        events=(
            StructureEvent(
                "BOS", "BULLISH", 105, candles[5].timestamp, 5, broken_pivot
            ),
        ),
        fair_value_gaps=(),
    )

    result = analyze_support_resistance(
        candles=candles, structure=structure, timeframe="15m"
    )

    assert not result.resistance
    assert [level.price for level in result.broken] == [105]
    assert [level.price for level in result.support] == [95]


def test_swept_levels_are_not_mislabelled_as_untouched_levels():
    candles = make_candles()
    swept_pivot = candles[0].timestamp
    structure = StructureAnalysis(
        swings=(swing("HIGH", 105, candles, 0, 2),),
        events=(
            StructureEvent(
                "LIQUIDITY_SWEEP", "BEARISH", 105,
                candles[5].timestamp, 5, swept_pivot
            ),
        ),
        fair_value_gaps=(),
    )

    result = analyze_support_resistance(
        candles=candles, structure=structure, timeframe="1h"
    )

    assert not result.resistance
    assert [level.price for level in result.swept] == [105]
    assert result.swept[0].status == "SWEPT"


def test_empty_structure_returns_empty_level_sets():
    result = analyze_support_resistance(
        candles=make_candles(),
        structure=StructureAnalysis((), (), ()),
        timeframe="4h",
    )
    assert result.reference_close == 100
    assert result.support == result.resistance == result.swept == result.broken == ()


def test_rejects_invalid_timeframe_and_unconfirmed_future_index():
    candles = make_candles()
    structure = StructureAnalysis(
        swings=(swing("LOW", 95, candles, 1, 5),),
        events=(),
        fair_value_gaps=(),
    )
    with pytest.raises(ValueError, match="Unsupported timeframe"):
        analyze_support_resistance(
            candles=candles, structure=structure, timeframe="1d"
        )

    invalid = SwingPoint(
        "LOW", 95, candles[1].timestamp, candles[5].timestamp, 1, 6
    )
    with pytest.raises(ValueError, match="confirmation index"):
        analyze_support_resistance(
            candles=candles,
            structure=StructureAnalysis((invalid,), (), ()),
            timeframe="5m",
        )
