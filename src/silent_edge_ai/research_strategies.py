# ruff: noqa: I001
"""Three independent, research-only BTC/USD strategy candidates.

All candidates consume the existing closed-candle MarketAnalysis snapshot.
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
    analysis: object,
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
    analysis: object, candles: tuple[Candle, ...], decision_time: datetime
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



def _adx_last(candles: tuple[Candle, ...], period: int = 14) -> float | None:
    """Causal Wilder ADX from closed candles; None until fully warmed up."""
    if len(candles) < period * 2 + 1:
        return None
    trs, plus_dm, minus_dm = [], [], []
    for previous, current in zip(candles, candles[1:]):
        up = current.high - previous.high
        down = previous.low - current.low
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
        trs.append(max(
            current.high - current.low,
            abs(current.high - previous.close),
            abs(current.low - previous.close),
        ))
    tr_sum = sum(trs[:period])
    plus_sum = sum(plus_dm[:period])
    minus_sum = sum(minus_dm[:period])
    dx_values = []
    for index in range(period - 1, len(trs)):
        if index >= period:
            tr_sum = tr_sum - tr_sum / period + trs[index]
            plus_sum = plus_sum - plus_sum / period + plus_dm[index]
            minus_sum = minus_sum - minus_sum / period + minus_dm[index]
        if tr_sum <= 0:
            dx_values.append(0.0)
            continue
        plus_di = 100.0 * plus_sum / tr_sum
        minus_di = 100.0 * minus_sum / tr_sum
        denominator = plus_di + minus_di
        dx_values.append(0.0 if denominator <= 0 else
                         100.0 * abs(plus_di - minus_di) / denominator)
    if len(dx_values) < period:
        return None
    current_adx = sum(dx_values[:period]) / period
    for value in dx_values[period:]:
        current_adx = ((current_adx * (period - 1)) + value) / period
    return current_adx


def build_trend_pullback_experiment_builder(
    *,
    name: str,
    target_r: float,
    adx_threshold: float | None,
    analysis_cache: dict[datetime, object],
    setup_cache: dict[tuple[str, datetime], BacktestSetup | None],
):
    """Experimental layered pullback; does not alter the three core strategies."""
    if target_r not in (1.5, 2.0):
        raise ValueError("target_r must be 1.5 or 2.0")
    if adx_threshold not in (None, 20.0, 25.0):
        raise ValueError("ADX threshold must be None, 20, or 25")

    from silent_edge_ai.indicators import ema

    def build(decision_time: datetime, visible: Mapping[str, tuple[Candle, ...]]):
        key = (name, decision_time)
        if key in setup_cache:
            return setup_cache[key]
        analysis = analysis_cache[decision_time]
        four_hour = analysis.timeframes["4h"].direction
        one_hour = analysis.timeframes["1h"].direction
        five = analysis.timeframes["5m"]
        fifteen = visible["15m"]
        five_candles = visible["5m"]
        setup = None
        if (
            four_hour in (-1, 1) and one_hour == four_hour
            and len(fifteen) >= 52 and len(five_candles) >= 3
            and five.ema_20 is not None and five.ema_50 is not None
        ):
            if adx_threshold is None or (
                (adx_value := _adx_last(visible["1h"])) is not None
                and adx_value >= adx_threshold
            ):
                closes = [c.close for c in fifteen]
                highs = [c.high for c in fifteen]
                lows = [c.low for c in fifteen]
                fast_values = ema(closes, 20)
                slow_values = ema(closes, 50)
                atr_values = market_pipeline.atr(highs, lows, closes, 14)
                direction = four_hour
                # A pullback must touch the 15m EMA20 within 0.25 ATR.
                # It is invalidated if any later close crosses EMA50.
                touch_index = None
                for index in range(max(49, len(fifteen) - 4), len(fifteen)):
                    fast, slow, current_atr = (
                        fast_values[index], slow_values[index], atr_values[index]
                    )
                    if fast is None or slow is None or current_atr is None or current_atr <= 0:
                        continue
                    candle = fifteen[index]
                    tolerance = 0.25 * current_atr
                    touched = (
                        abs(candle.low - fast) <= tolerance
                        if direction == 1 else abs(candle.high - fast) <= tolerance
                    )
                    held_ema50 = candle.close > slow if direction == 1 else candle.close < slow
                    if touched and held_ema50:
                        touch_index = index
                if touch_index is not None:
                    valid_hold = all(
                        (fifteen[i].close > slow_values[i] if direction == 1
                         else fifteen[i].close < slow_values[i])
                        for i in range(touch_index, len(fifteen))
                        if slow_values[i] is not None
                    )
                    latest = five_candles[-1]
                    previous = five_candles[-2]
                    confirmation = (
                        latest.close > latest.open and latest.close > previous.high
                        and five.ema_20 > five.ema_50 and latest.close > five.ema_20
                        if direction == 1 else
                        latest.close < latest.open and latest.close < previous.low
                        and five.ema_20 < five.ema_50 and latest.close < five.ema_20
                    )
                    events = [
                        event for event in analysis.structure_15m.events
                        if event.kind == "BOS"
                    ]
                    matching_bos = bool(events) and events[-1].direction == (
                        "BULLISH" if direction == 1 else "BEARISH"
                    )
                    atr5 = five.atr
                    if valid_hold and confirmation and matching_bos and atr5 is not None and atr5 > 0:
                        swings = analysis.structure_5m.swings
                        if direction == 1:
                            levels = [s.price for s in swings if s.kind == "LOW" and s.price < latest.close]
                            stop = max(levels) - 0.2 * atr5 if levels else latest.close - 1.5 * atr5
                        else:
                            levels = [s.price for s in swings if s.kind == "HIGH" and s.price > latest.close]
                            stop = min(levels) + 0.2 * atr5 if levels else latest.close + 1.5 * atr5
                        risk = abs(latest.close - stop)
                        if 0 < risk <= 3.0 * atr5:
                            target = latest.close + direction * target_r * risk
                            setup = BacktestSetup(decision_time, direction, stop, target)
        setup_cache[key] = setup
        return setup

    return build

def _sweep_reversal(
    analysis: object, candles: tuple[Candle, ...], decision_time: datetime
) -> BacktestSetup | None:
    events = analysis.structure_5m.events
    sweep = _latest_event(events, "LIQUIDITY_SWEEP")
    choch = _latest_event(events, "CHOCH")
    if sweep is None or choch is None or choch.candle_index <= sweep.candle_index:
        return None
    if sweep.direction != choch.direction:
        return None
    if not 0 <= sweep.candle_index < len(candles):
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
    if not (current.low <= gap.upper and current.high >= gap.lower):
        return None

    # The protective stop belongs beyond the actual sweep wick, not an
    # unrelated nearest swing. Keep the same 3 ATR structural-risk ceiling.
    atr_value = analysis.timeframes["5m"].atr
    if atr_value is None or atr_value <= 0:
        return None
    sweep_candle = candles[sweep.candle_index]
    stop = (
        sweep_candle.low - 0.1 * atr_value
        if direction == 1
        else sweep_candle.high + 0.1 * atr_value
    )
    risk = abs(current.close - stop)
    if risk <= 0 or risk > 3.0 * atr_value:
        return None
    target = current.close + direction * 2.0 * risk
    return BacktestSetup(decision_time, direction, stop, target)


def _range_rejection(
    analysis: object, candles: tuple[Candle, ...], decision_time: datetime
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
    analysis_cache: dict[datetime, object],
    setup_cache: dict[tuple[str, datetime], BacktestSetup | None],
):
    """Return a causal callback; cache each analysis and strategy decision once."""
    if strategy not in STRATEGIES:
        raise ValueError(f"Unknown focused strategy: {strategy}")

    consumed_sweep_sequences: set[tuple[datetime, datetime]] = set()

    def build(decision_time: datetime, visible: Mapping[str, tuple[Candle, ...]]):
        key = (strategy, decision_time)
        if key in setup_cache:
            return setup_cache[key]
        analysis = analysis_cache.get(decision_time)
        if analysis is None:
            analysis = market_pipeline.analyze_market(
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
        if strategy == "sweep_reversal" and setup is not None:
            sweep = _latest_event(analysis.structure_5m.events, "LIQUIDITY_SWEEP")
            choch = _latest_event(analysis.structure_5m.events, "CHOCH")
            if sweep is not None and choch is not None:
                # One entry attempt per confirmed sweep/structure-shift pair.
                # Timestamps remain stable when rolling history indices shift.
                sequence = (sweep.time, choch.time)
                if sequence in consumed_sweep_sequences:
                    setup = None
                else:
                    consumed_sweep_sequences.add(sequence)
        setup_cache[key] = setup
        return setup

    return build
