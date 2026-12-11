"""Closed-candle pattern recognition; patterns are evidence, not trade triggers."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from silent_edge_ai.models import Candle


@dataclass(frozen=True)
class CandlePattern:
    name: str
    direction: int
    index: int
    confirmed_at: datetime


def detect_candlestick_patterns(
    candles: Sequence[Candle], *, lookback: int = 3
) -> tuple[CandlePattern, ...]:
    """Detect common reversal/continuation formations on completed candles."""
    if lookback < 1:
        raise ValueError("lookback must be positive")
    patterns: list[CandlePattern] = []
    for i, candle in enumerate(candles):
        body = abs(candle.close - candle.open)
        span = candle.high - candle.low
        lower = min(candle.open, candle.close) - candle.low
        upper = candle.high - max(candle.open, candle.close)
        prior = candles[max(0, i - lookback):i]
        prior_down = bool(prior) and prior[-1].close < prior[0].close
        prior_up = bool(prior) and prior[-1].close > prior[0].close
        if span > 0 and body <= span * 0.1:
            patterns.append(CandlePattern("DOJI", 0, i, candle.timestamp))
        if span > 0 and body > 0 and upper >= 2 * body and lower <= body and prior_down:
            patterns.append(CandlePattern("INVERTED_HAMMER", 1, i, candle.timestamp))
        if span > 0 and body > 0 and lower >= 2 * body and upper <= body and prior_up:
            patterns.append(CandlePattern("HANGING_MAN", -1, i, candle.timestamp))
        if span > 0 and body > 0 and lower >= 2 * body and upper <= body and prior_down:
            patterns.append(CandlePattern("HAMMER", 1, i, candle.timestamp))
        if span > 0 and body > 0 and upper >= 2 * body and lower <= body and prior_up:
            patterns.append(CandlePattern("SHOOTING_STAR", -1, i, candle.timestamp))
        if i >= 1:
            previous = candles[i - 1]
            prev_body_low, prev_body_high = sorted((previous.open, previous.close))
            body_low, body_high = sorted((candle.open, candle.close))
            if (
                previous.close < previous.open and candle.close > candle.open
                and body_low <= prev_body_low and body_high >= prev_body_high
            ):
                patterns.append(CandlePattern("BULLISH_ENGULFING", 1, i, candle.timestamp))
            if (
                previous.close > previous.open and candle.close < candle.open
                and body_low <= prev_body_low and body_high >= prev_body_high
            ):
                patterns.append(CandlePattern("BEARISH_ENGULFING", -1, i, candle.timestamp))
        if i >= 1:
            previous = candles[i - 1]
            midpoint = (previous.open + previous.close) / 2
            if (
                previous.close < previous.open and candle.close > candle.open
                and candle.open <= previous.close and candle.close > midpoint
                and candle.close < previous.open
            ):
                patterns.append(CandlePattern("PIERCING_LINE", 1, i, candle.timestamp))
            if (
                previous.close > previous.open and candle.close < candle.open
                and candle.open >= previous.close and candle.close < midpoint
                and candle.close > previous.open
            ):
                patterns.append(CandlePattern("DARK_CLOUD_COVER", -1, i, candle.timestamp))
        if i >= 2:
            first, middle = candles[i - 2], candles[i - 1]
            middle_body = abs(middle.close - middle.open)
            first_body = abs(first.close - first.open)
            if (
                first.close < first.open and candle.close > candle.open
                and first_body > 0 and middle_body <= first_body * 0.4
                and candle.close >= (first.open + first.close) / 2
            ):
                patterns.append(CandlePattern("MORNING_STAR", 1, i, candle.timestamp))
            if (
                first.close > first.open and candle.close < candle.open
                and first_body > 0 and middle_body <= first_body * 0.4
                and candle.close <= (first.open + first.close) / 2
            ):
                patterns.append(CandlePattern("EVENING_STAR", -1, i, candle.timestamp))
        if i >= 2:
            trio = candles[i - 2:i + 1]
            if all(c.close > c.open for c in trio) and all(
                trio[j].close > trio[j - 1].close for j in (1, 2)
            ):
                patterns.append(CandlePattern("THREE_WHITE_SOLDIERS", 1, i, candle.timestamp))
            if all(c.close < c.open for c in trio) and all(
                trio[j].close < trio[j - 1].close for j in (1, 2)
            ):
                patterns.append(CandlePattern("THREE_BLACK_CROWS", -1, i, candle.timestamp))
    return tuple(patterns)
