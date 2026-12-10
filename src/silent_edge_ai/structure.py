"""Non-repainting market-structure primitives over closed, chronological candles.

Swing pivots are emitted only after their right-side confirmation candles exist.
Events are timestamped at the candle that confirms them, never backdated.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass
from datetime import datetime

from silent_edge_ai.indicators import atr
from silent_edge_ai.models import Candle


@dataclass(frozen=True)
class SwingPoint:
    kind: str
    price: float
    pivot_time: datetime
    confirmed_time: datetime
    pivot_index: int
    confirmation_index: int


@dataclass(frozen=True)
class StructureEvent:
    kind: str
    direction: str
    price: float
    time: datetime
    candle_index: int
    reference_time: datetime


@dataclass(frozen=True)
class FairValueGap:
    direction: str
    lower: float
    upper: float
    time: datetime
    candle_index: int
    middle_candle_time: datetime


@dataclass(frozen=True)
class StructureAnalysis:
    swings: tuple[SwingPoint, ...]
    events: tuple[StructureEvent, ...]
    fair_value_gaps: tuple[FairValueGap, ...]


def _validate_candles(candles: tuple[Candle, ...] | list[Candle]) -> None:
    for previous, current in itertools.pairwise(candles):
        if current.timestamp <= previous.timestamp:
            raise ValueError("candles must be strictly chronological")


def analyze_market_structure(
    candles: tuple[Candle, ...] | list[Candle],
    *,
    pivot_left: int = 2,
    pivot_right: int = 2,
    atr_period: int = 14,
    displacement_atr_multiple: float = 1.5,
) -> StructureAnalysis:
    """Detect confirmed swings, BOS/CHoCH, sweeps, FVGs and displacement.

    BOS/CHoCH require a candle close beyond a previously confirmed swing.
    A wick through a swing followed by a close back inside is a liquidity
    sweep. FVGs use the three-candle gap definition. Displacement is a
    directional candle body at least the configured multiple of ATR.
    This is a mechanical research definition, not a claim about institutional
    order flow. Input must contain closed candles in chronological order.
    """
    if not isinstance(pivot_left, int) or isinstance(pivot_left, bool) or pivot_left < 1:
        raise ValueError("pivot_left must be a positive integer")
    if not isinstance(pivot_right, int) or isinstance(pivot_right, bool) or pivot_right < 1:
        raise ValueError("pivot_right must be a positive integer")
    if not isinstance(atr_period, int) or isinstance(atr_period, bool) or atr_period < 1:
        raise ValueError("atr_period must be a positive integer")
    if displacement_atr_multiple <= 0:
        raise ValueError("displacement_atr_multiple must be positive")
    _validate_candles(candles)

    if not candles:
        return StructureAnalysis((), (), ())

    highs = [c.high for c in candles]
    lows = [c.low for c in candles]
    closes = [c.close for c in candles]
    atr_values = atr(highs, lows, closes, atr_period)

    swings: list[SwingPoint] = []
    events: list[StructureEvent] = []
    gaps: list[FairValueGap] = []
    confirmed_highs: list[SwingPoint] = []
    confirmed_lows: list[SwingPoint] = []
    broken_highs: set[int] = set()
    broken_lows: set[int] = set()
    trend = 0

    for index, candle in enumerate(candles):
        pivot_index = index - pivot_right
        if pivot_index >= pivot_left:
            start = pivot_index - pivot_left
            end = pivot_index + pivot_right + 1
            high_window = highs[start:end]
            low_window = lows[start:end]
            pivot_high = highs[pivot_index]
            pivot_low = lows[pivot_index]
            # Strict comparison avoids ambiguous multi-candle equal extrema.
            if pivot_high == max(high_window) and high_window.count(pivot_high) == 1:
                point = SwingPoint(
                    "HIGH", pivot_high, candles[pivot_index].timestamp,
                    candle.timestamp, pivot_index, index,
                )
                swings.append(point)
                confirmed_highs.append(point)
            if pivot_low == min(low_window) and low_window.count(pivot_low) == 1:
                point = SwingPoint(
                    "LOW", pivot_low, candles[pivot_index].timestamp,
                    candle.timestamp, pivot_index, index,
                )
                swings.append(point)
                confirmed_lows.append(point)

        if confirmed_highs:
            swing = confirmed_highs[-1]
            if swing.pivot_index not in broken_highs and candle.close > swing.price:
                kind = "CHOCH" if trend == -1 else "BOS"
                events.append(StructureEvent(
                    kind, "BULLISH", swing.price, candle.timestamp, index,
                    swing.pivot_time,
                ))
                broken_highs.add(swing.pivot_index)
                trend = 1
            elif (
                swing.pivot_index not in broken_highs
                and candle.high > swing.price
                and candle.close < swing.price
            ):
                events.append(StructureEvent(
                    "LIQUIDITY_SWEEP", "BEARISH", swing.price,
                    candle.timestamp, index, swing.pivot_time,
                ))
                # Mark swept to prevent duplicate sweep events on the same level.
                broken_highs.add(swing.pivot_index)

        if confirmed_lows:
            swing = confirmed_lows[-1]
            if swing.pivot_index not in broken_lows and candle.close < swing.price:
                kind = "CHOCH" if trend == 1 else "BOS"
                events.append(StructureEvent(
                    kind, "BEARISH", swing.price, candle.timestamp, index,
                    swing.pivot_time,
                ))
                broken_lows.add(swing.pivot_index)
                trend = -1
            elif (
                swing.pivot_index not in broken_lows
                and candle.low < swing.price
                and candle.close > swing.price
            ):
                events.append(StructureEvent(
                    "LIQUIDITY_SWEEP", "BULLISH", swing.price,
                    candle.timestamp, index, swing.pivot_time,
                ))
                broken_lows.add(swing.pivot_index)

        if index >= 2:
            first = candles[index - 2]
            middle = candles[index - 1]
            if candle.low > first.high:
                gaps.append(FairValueGap(
                    "BULLISH", first.high, candle.low, candle.timestamp,
                    index, middle.timestamp,
                ))
            elif candle.high < first.low:
                gaps.append(FairValueGap(
                    "BEARISH", candle.high, first.low, candle.timestamp,
                    index, middle.timestamp,
                ))

        current_atr = atr_values[index]
        if current_atr is not None and current_atr > 0:
            body = abs(candle.close - candle.open)
            if body >= current_atr * displacement_atr_multiple:
                direction = "BULLISH" if candle.close > candle.open else (
                    "BEARISH" if candle.close < candle.open else ""
                )
                if direction:
                    events.append(StructureEvent(
                        "DISPLACEMENT", direction, body, candle.timestamp,
                        index, candle.timestamp,
                    ))

    return StructureAnalysis(tuple(swings), tuple(events), tuple(gaps))
