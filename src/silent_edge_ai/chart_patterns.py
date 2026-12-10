"""Confirmed-swing chart-pattern candidates and breakout confirmation.

Only already-confirmed swing points are used. A pattern is directional only
after a close beyond its measured boundary; otherwise it remains informational.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from silent_edge_ai.models import Candle
from silent_edge_ai.structure import StructureAnalysis, analyze_market_structure


@dataclass(frozen=True)
class ChartPattern:
    name: str
    direction: int
    confirmed_at: datetime
    boundary: float


def detect_chart_patterns(
    candles: Sequence[Candle],
    *,
    tolerance: float = 0.003,
) -> tuple[ChartPattern, ...]:
    if not 0 < tolerance < 0.1:
        raise ValueError("tolerance must be between 0 and 0.1")
    if len(candles) < 10:
        return ()
    structure: StructureAnalysis = analyze_market_structure(list(candles))
    highs = [point for point in structure.swings if point.kind == "HIGH"]
    lows = [point for point in structure.swings if point.kind == "LOW"]
    if not highs or not lows:
        return ()
    last = candles[-1]
    found: list[ChartPattern] = []
    if len(highs) >= 2 and len(lows) >= 1:
        first_high, second_high = highs[-2:]
        neckline = lows[-1].price
        similar_highs = abs(first_high.price - second_high.price) / max(
            first_high.price, second_high.price
        ) <= tolerance
        if similar_highs and last.close < neckline:
            found.append(ChartPattern("DOUBLE_TOP_BREAKDOWN", -1, last.timestamp, neckline))
    if len(lows) >= 2 and len(highs) >= 1:
        first_low, second_low = lows[-2:]
        resistance = highs[-1].price
        similar_lows = abs(first_low.price - second_low.price) / max(
            first_low.price, second_low.price
        ) <= tolerance
        if similar_lows and last.close > resistance:
            found.append(ChartPattern("DOUBLE_BOTTOM_BREAKOUT", 1, last.timestamp, resistance))
    if len(highs) >= 2 and len(lows) >= 2:
        high_a, high_b = highs[-2:]
        low_a, low_b = lows[-2:]
        if high_b.pivot_index > high_a.pivot_index and low_b.pivot_index > low_a.pivot_index:
            contracting = high_b.price < high_a.price and low_b.price > low_a.price
            if contracting and last.close > high_b.price:
                found.append(\n                    ChartPattern(\n                        "SYMMETRICAL_TRIANGLE_BREAKOUT", 1, last.timestamp, high_b.price\n                    )\n                )
            elif contracting and last.close < low_b.price:
                found.append(\n                    ChartPattern(\n                        "SYMMETRICAL_TRIANGLE_BREAKDOWN", -1, last.timestamp, low_b.price\n                    )\n                )
    return tuple(found)
