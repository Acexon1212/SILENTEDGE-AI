"""Confirmed geometric chart-pattern detection on closed candles.

Patterns are reported only after a close beyond a measured boundary. Geometry
is derived from confirmed swing pivots, so these are rule-based candidates,
not discretionary chart interpretation or proof of future direction.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from silent_edge_ai.models import Candle
from silent_edge_ai.structure import StructureAnalysis, SwingPoint, analyze_market_structure


@dataclass(frozen=True)
class ChartPattern:
    name: str
    direction: int
    confirmed_at: datetime
    boundary: float


def _fit(points: Sequence[SwingPoint]) -> tuple[float, float]:
    xs = [float(point.pivot_index) for point in points]
    ys = [point.price for point in points]
    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    denominator = sum((x - x_mean) ** 2 for x in xs)
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys)) / denominator
    return slope, y_mean - slope * x_mean


def _at(line: tuple[float, float], index: int) -> float:
    return line[0] * index + line[1]


def _flat(slope: float, span: int, price: float, tolerance: float) -> bool:
    return abs(slope) * span <= price * tolerance


def detect_chart_patterns(
    candles: Sequence[Candle],
    *,
    tolerance: float = 0.003,
) -> tuple[ChartPattern, ...]:
    """Detect breakouts from channels, triangles, wedges and double pivots."""
    if not 0 < tolerance < 0.1:
        raise ValueError("tolerance must be between 0 and 0.1")
    if len(candles) < 20:
        return ()
    structure: StructureAnalysis = analyze_market_structure(list(candles))
    highs = [point for point in structure.swings if point.kind == "HIGH"]
    lows = [point for point in structure.swings if point.kind == "LOW"]
    if len(highs) < 2 or len(lows) < 2:
        return ()
    last = candles[-1]
    index = len(candles) - 1
    found: list[ChartPattern] = []

    # Double top/bottom: two comparable confirmed pivots and a close through
    # the intervening reaction level.
    if len(highs) >= 2 and len(lows) >= 1:
        first, second = highs[-2:]
        neckline = lows[-1].price
        similar = abs(first.price - second.price) / max(first.price, second.price) <= tolerance
        if similar and last.close < neckline:
            found.append(ChartPattern("DOUBLE_TOP_BREAKDOWN", -1, last.timestamp, neckline))
    if len(lows) >= 2 and len(highs) >= 1:
        first, second = lows[-2:]
        resistance = highs[-1].price
        similar = abs(first.price - second.price) / max(first.price, second.price) <= tolerance
        if similar and last.close > resistance:
            found.append(ChartPattern("DOUBLE_BOTTOM_BREAKOUT", 1, last.timestamp, resistance))

    if len(highs) >= 3 and len(lows) >= 3:
        hs, ls = highs[-3:], lows[-3:]
        high_line, low_line = _fit(hs), _fit(ls)
        span = max(hs[-1].pivot_index, ls[-1].pivot_index) - min(
            hs[0].pivot_index, ls[0].pivot_index
        )
        scale = max(last.close, 1e-12)
        upper, lower = _at(high_line, index), _at(low_line, index)
        high_flat = _flat(high_line[0], span, scale, tolerance)
        low_flat = _flat(low_line[0], span, scale, tolerance)
        parallel = abs(high_line[0] - low_line[0]) * span <= scale * tolerance

        if parallel:
            if high_flat and low_flat:
                name = "HORIZONTAL_CHANNEL"
            elif high_line[0] > 0 and low_line[0] > 0:
                name = "ASCENDING_CHANNEL"
            elif high_line[0] < 0 and low_line[0] < 0:
                name = "DESCENDING_CHANNEL"
            else:
                name = ""
            if name and last.close > upper:
                found.append(ChartPattern(name + "_BREAKOUT", 1, last.timestamp, upper))
            elif name and last.close < lower:
                found.append(ChartPattern(name + "_BREAKDOWN", -1, last.timestamp, lower))

        # Flat resistance with rising lows; or flat support with falling highs.
        if high_flat and low_line[0] > 0 and last.close > upper:
            found.append(ChartPattern("ASCENDING_TRIANGLE_BREAKOUT", 1, last.timestamp, upper))
        if low_flat and high_line[0] < 0 and last.close < lower:
            found.append(ChartPattern("DESCENDING_TRIANGLE_BREAKDOWN", -1, last.timestamp, lower))

        # Flag: a measurable impulse precedes a short counter-trend,
        # approximately parallel consolidation; only the breakout is reported.
        impulse_start = max(0, min(hs[0].pivot_index, ls[0].pivot_index) - 20)
        impulse_end = min(hs[0].pivot_index, ls[0].pivot_index)
        if impulse_end > impulse_start + 2:
            impulse = candles[impulse_end - 1].close - candles[impulse_start].close
            prior_ranges = [
                candle.high - candle.low
                for candle in candles[impulse_start:impulse_end]
            ]
            average_prior_range = sum(prior_ranges) / len(prior_ranges)
            strong_impulse = abs(impulse) >= 2.5 * average_prior_range
            countertrend = (
                impulse > 0 and high_line[0] < 0 and low_line[0] < 0
            ) or (
                impulse < 0 and high_line[0] > 0 and low_line[0] > 0
            )
            if strong_impulse and countertrend and parallel:
                if impulse > 0 and last.close > upper:
                    found.append(ChartPattern("BULL_FLAG_BREAKOUT", 1, last.timestamp, upper))
                elif impulse < 0 and last.close < lower:
                    found.append(ChartPattern("BEAR_FLAG_BREAKDOWN", -1, last.timestamp, lower))

        # Converging boundaries sloping in the same direction.
        if high_line[0] > 0 and low_line[0] > high_line[0] and last.close < lower:
            found.append(ChartPattern("RISING_WEDGE_BREAKDOWN", -1, last.timestamp, lower))
        if low_line[0] < 0 and high_line[0] < low_line[0] and last.close > upper:
            found.append(ChartPattern("FALLING_WEDGE_BREAKOUT", 1, last.timestamp, upper))

        # Head-and-shoulders / inverse: middle pivot is the extreme, shoulders
        # are comparable, and the latest close breaks the latest neckline.
        shoulders_match = abs(hs[0].price - hs[2].price) / scale <= tolerance
        if hs[1].price > hs[0].price and hs[1].price > hs[2].price and shoulders_match:
            neckline = ls[-1].price
            if last.close < neckline:
                found.append(ChartPattern("HEAD_AND_SHOULDERS_BREAKDOWN", -1, last.timestamp, neckline))
        shoulders_match = abs(ls[0].price - ls[2].price) / scale <= tolerance
        if ls[1].price < ls[0].price and ls[1].price < ls[2].price and shoulders_match:
            neckline = hs[-1].price
            if last.close > neckline:
                found.append(ChartPattern("INVERSE_HEAD_AND_SHOULDERS_BREAKOUT", 1, last.timestamp, neckline))

    # De-duplicate names in case a geometry satisfies two nearby rule families.
    unique: dict[str, ChartPattern] = {pattern.name: pattern for pattern in found}
    return tuple(unique.values())
