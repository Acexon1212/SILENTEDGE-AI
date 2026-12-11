"""Three independent, research-only BTC/USD strategy candidates.

All candidates consume the existing closed-candle market_pipeline.market_pipeline.MarketAnalysis snapshot.
They preserve the production pipeline and never place orders.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

import silent_edge_ai.pipeline as market_pipeline

from silent_edge_ai.backtest import BacktestSetup
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.structure import StructureEvent


STRATEGIES = ("trend_continuation", "sweep_reversal", "range_rejection")
_BULLISH_PATTERNS = {
    "HAMMER", "BULLISH_ENGULFING", "MORNING_STAR", "THREE_WHITE_SOLDIERS",
}
_BEARISH_PATTERNS = {
    "SHOOTING_STAR", "BEARISH_ENGULFING", "EVENING_STAR", "THREE_BLACK_CROWS",
}


def _make_setup(
    analysis: market_pipeline.MarketAnalysis,
    candles: tuple[Candle, ...],
    decision_time: datetime,
    direction: int,
) -> BacktestSetup | None:
    if not candles or direction not in (-1, 1):
        return None
    close = candles[-1].close
    atr_value = analysis.timeframes["5m"].atr
    if atr_value is None or atr_value <= 0:
        return None
    swings = analysis.structure_5m.swings
    if direction == 1:
        supports = [point.price for point in swings if point.kind == "LOW" and point.price < close]
        stop = max(supports) - 0.1 * atr_value if supports else close - 1.5 * atr_value
        if not 0 < stop < close:
            stop = close - 1.5 * atr_value
    else:
        resistances = [point.price for point in swings if point.kind == "HIGH" and point.price > close]
        stop = min(resistances) + 0.1 * atr_value if resistances else close + 1.5 * atr_value
        if stop <= close:
            stop = close + 1.5 * atr_value
    risk = abs(close - stop)
    if risk <= 0:
        return None
    target = close + direction * 2.0 * risk
    return BacktestSetup(decision_time, direction, stop, target)


def _latest_event(events: tuple[StructureEvent, ...], kind: str) -> StructureEvent | None:
    return next((event for event in reversed(events) if event.kind == kind), None)


def _trend_continuation(
    analysis: market_pipeline.MarketAnalysis, candles: tuple[Candle, ...], decision_time: datetime
) -> BacktestSetup | None:
    four_hour = analysis.timeframes["4h"].direction
    one_hour = analysis.timeframes["1h"].direction
    five = analysis.timeframes["5m"]
    if four_hour not in (-1, 1) or one_hour != four_hour:
        return None
    breaks = [event for event in analysis.structure_15m.events if event.kind in {"BOS", "CHOCH"}]
    bos = breaks[-1] if breaks else None
    if bos is None or bos.kind != "BOS" or bos.direction != ("BULLISH" if four_hour == 1 else "BEARISH"):
        return None
    if five.ema_20 is None or five.ema_50 is None:
        return None
    aligned = (
        five.ema_20 > five.ema_50 and five.latest_close > five.ema_20
        if four_hour == 1
        else five.ema_20 < five.ema_50 and five.latest_close < five.ema_20
    )
    return _make_setup(analysis, candles, decision_time, four_hour) if aligned else None


def _sweep_reversal(
    analysis: market_pipeline.MarketAnalysis, candles: tuple[Candle, ...], decision_time: datetime
) -> BacktestSetup | None:
    events = analysis.structure_5m.events
    sweep = _latest_event(events, "LIQUIDITY_SWEEP")
    choch = _latest_event(events, "CHOCH")
    if sweep is None or choch is None or choch.candle_index <= sweep.candle_index:
        return None
    if sweep.direction != choch.direction:
        return None
    direction = 1 if choch.direction == "BULLISH" else -1
    gaps = [
        gap for gap in analysis.structure_5m.fair_value_gaps
        if gap.direction == choch.direction and gap.candle_index > choch.candle_index
        and gap.candle_index < len(candles) - 1
    ]
    if not gaps:
        return None
    gap = gaps[-1]
    current = candles[-1]
    retraced_into_gap = current.low <= gap.upper and current.high >= gap.lower
    if not retraced_into_gap:
        return None
    return _make_setup(analysis, candles, decision_time, direction)


def _range_rejection(
    analysis: market_pipeline.MarketAnalysis, candles: tuple[Candle, ...], decision_time: datetime
) -> BacktestSetup | None:
    one_hour = analysis.timeframes["1h"].direction
    fifteen = analysis.timeframes["15m"].direction
    if one_hour != 0 and fifteen != 0:
        return None
    patterns = set(analysis.latest_candlestick_patterns)
    bullish = bool(patterns & _BULLISH_PATTERNS)
    bearish = bool(patterns & _BEARISH_PATTERNS)
    if bullish == bearish:
        return None
    current = candles[-1]
    atr_value = analysis.timeframes["5m"].atr
    if atr_value is None or atr_value <= 0:
        return None
    swings = analysis.structure_5m.swings
    if bullish:
        supports = [point.price for point in swings if point.kind == "LOW" and point.price <= current.close]
        near_support = bool(supports) and current.close - max(supports) <= 0.75 * atr_value
        return _make_setup(analysis, candles, decision_time, 1) if near_support else None
    resistances = [point.price for point in swings if point.kind == "HIGH" and point.price >= current.close]
    near_resistance = bool(resistances) and min(resistances) - current.close <= 0.75 * atr_value
    return _make_setup(analysis, candles, decision_time, -1) if near_resistance else None


def build_focused_setup_builder(
    strategy: str,
    *,
    symbol: str,
    category: MarketCategory,
    analysis_cache: dict[datetime, market_pipeline.MarketAnalysis],
    setup_cache: dict[tuple[str, datetime], BacktestSetup | None],
):
    """Return a causal callback; cache each analysis and strategy decision once."""
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown focused strategy: {strategy}")

    def build(decision_time: datetime, visible: Mapping[str, tuple[Candle, ...]]):
        key = (strategy, decision_time)
        if key in setup_cache:
            return setup_cache[key]
        analysis = analysis_cache.get(decision_time)
        if analysis is None:
            analysis = market_pipeline.market_pipeline.analyze_market(
                symbol=symbol,
                category=category,
                candles_by_timeframe=visible,
            )
            analysis_cache[decision_time] = analysis
        candles = visible["5m"]
        builders = {
            "trend_continuation": _trend_continuation,
            "sweep_reversal": _sweep_reversal,
            "range_rejection": _range_rejection,
        }
        setup = builders[strategy](analysis, candles, decision_time)
        setup_cache[key] = setup
        return setup

    return build
