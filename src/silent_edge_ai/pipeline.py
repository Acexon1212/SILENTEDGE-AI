"""End-to-end, closed-candle analysis pipeline for paper research.

The pipeline converts market candles into explicit evidence votes and a
research-only signal. It never places orders or fetches data itself.
"""
from __future__ import annotations

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, timedelta

from silent_edge_ai.candlestick_patterns import detect_candlestick_patterns
from silent_edge_ai.chart_patterns import detect_chart_patterns
from silent_edge_ai.indicator_profiles import get_indicator_profile
from silent_edge_ai.indicators import (
    atr,
    average_range,
    bollinger_bands,
    ema,
    macd,
    rate_of_change,
    relative_volume,
    rsi,
    session_vwap,
    stochastic_rsi,
)
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.liquidity_intelligence import (
    LiquidityIntelligence,
    analyze_liquidity_intelligence,
)
from silent_edge_ai.models import Candle
from silent_edge_ai.sessions import session_context
from silent_edge_ai.signals import (
    EvidenceGroup,
    SignalAction,
    SignalConfig,
    SignalStrength,
    TradeSignal,
    generate_signal,
)
from silent_edge_ai.structure import StructureAnalysis, analyze_market_structure

REQUIRED_TIMEFRAMES = ("4h", "1h", "15m", "5m")


@dataclass(frozen=True)
class TimeframeEvidence:
    timeframe: str
    latest_close: float
    ema_20: float | None
    ema_50: float | None
    ema_200: float | None
    rsi: float | None
    macd_histogram: float | None
    roc: float | None
    atr: float | None
    average_range: float | None
    bollinger_width: float | None
    relative_volume: float | None
    session_vwap: float | None
    direction: int | None


@dataclass(frozen=True)
class MarketAnalysis:
    symbol: str
    category: MarketCategory
    timeframes: Mapping[str, TimeframeEvidence]
    votes: Mapping[EvidenceGroup, int | None]
    structure_4h: StructureAnalysis
    structure_1h: StructureAnalysis
    structure_15m: StructureAnalysis
    structure_5m: StructureAnalysis
    signal: TradeSignal
    active_sessions: tuple[str, ...]
    latest_candlestick_patterns: tuple[str, ...]
    candlestick_patterns_by_timeframe: Mapping[str, tuple[str, ...]]
    market_status: str
    market_status_reason: str
    latest_chart_patterns: tuple[str, ...]
    chart_patterns_by_timeframe: Mapping[str, tuple[str, ...]]
    liquidity_intelligence: LiquidityIntelligence
    setup_sequence_status: str
    proposed_stop_price: float | None = None
    # Expose independent higher-timeframe gates for research diagnostics.
    four_hour_ema_direction: int | None = None
    four_hour_swing_direction: int | None = None
    four_hour_combined_direction: int | None = None
    one_hour_ema_direction: int | None = None
    final_context_direction: int | None = None


def _validate_series(candles: Sequence[Candle], timeframe: str) -> None:
    if not candles:
        raise ValueError(f"{timeframe} requires at least one closed candle")
    for previous, current in itertools.pairwise(candles):
        if current.timestamp <= previous.timestamp:
            raise ValueError(f"{timeframe} candles must be strictly chronological")


def _direction(
    candles: Sequence[Candle],
    periods: tuple[int, ...],
    *,
    require_price_and_slope: bool = False,
) -> int | None:
    """Return EMA-stack direction, optionally requiring price and EMA20 follow-through."""
    closes = [candle.close for candle in candles]
    series = [ema(closes, period) for period in periods]
    values = [items[-1] for items in series]
    if any(value is None for value in values):
        return None
    numeric = [value for value in values if value is not None]
    bullish_stack = all(left > right for left, right in itertools.pairwise(numeric))
    bearish_stack = all(left < right for left, right in itertools.pairwise(numeric))
    if not require_price_and_slope:
        return 1 if bullish_stack else -1 if bearish_stack else 0
    if len(closes) < 4 or series[0][-4] is None or series[0][-1] is None:
        return None
    fast_now = series[0][-1]
    fast_prior = series[0][-4]
    if bullish_stack and closes[-1] > fast_now and fast_now > fast_prior:
        return 1
    if bearish_stack and closes[-1] < fast_now and fast_now < fast_prior:
        return -1
    return 0


def _confirmed_swing_direction(structure: StructureAnalysis) -> int | None:
    """Classify confirmed 4H structure from the last two highs and lows."""
    highs = [swing.price for swing in structure.swings if swing.kind == "HIGH"]
    lows = [swing.price for swing in structure.swings if swing.kind == "LOW"]
    if len(highs) < 2 or len(lows) < 2:
        return None
    if highs[-1] > highs[-2] and lows[-1] > lows[-2]:
        return 1
    if highs[-1] < highs[-2] and lows[-1] < lows[-2]:
        return -1
    return 0


def _timeframe_evidence(
    timeframe: str, candles: Sequence[Candle], profile
) -> TimeframeEvidence:
    closes = [c.close for c in candles]
    highs = [c.high for c in candles]
    lows = [c.low for c in candles]
    volumes = [c.volume for c in candles]
    ema20_period, ema50_period, ema200_period = profile.ema_periods
    ema20 = ema(closes, ema20_period)[-1]
    ema50 = ema(closes, ema50_period)[-1]
    ema200 = ema(closes, ema200_period)[-1]
    rsi_value = rsi(closes, profile.rsi_period)[-1]
    macd_line, macd_signal, macd_hist = macd(
        closes, profile.macd_fast, profile.macd_slow, profile.macd_signal
    )
    roc_value = rate_of_change(closes, profile.roc_period)[-1]
    atr_value = atr(
        highs, lows, closes, profile.atr_period
    )[-1]
    range_value = average_range(
        highs, lows, profile.average_range_period
    )[-1]
    bands = bollinger_bands(
        closes, profile.bollinger_period, profile.bollinger_deviations
    )[-1]
    volume_ratio = relative_volume(
        volumes, profile.relative_volume_period
    )[-1]
    vwap_values = session_vwap(
        highs, lows, closes, volumes,
        [c.timestamp.astimezone(UTC).date() for c in candles],
    )
    vwap_value = vwap_values[-1]
    stoch_k, stoch_d = stochastic_rsi(
        closes, profile.stoch_rsi_period,
        profile.stoch_rsi_k, profile.stoch_rsi_d,
    )
    # Calculate Stoch RSI as part of the configured evidence set. It is
    # intentionally not allowed to override trend or structure by itself.
    _ = stoch_k[-1], stoch_d[-1], macd_line[-1], macd_signal[-1]
    width = None
    if bands is not None and bands[1] != 0:
        width = (bands[2] - bands[0]) / abs(bands[1])
    direction_periods = (
        profile.ema_periods if timeframe in ("4h", "1h")
        else profile.ema_periods[:2]
    )
    return TimeframeEvidence(
        timeframe=timeframe,
        latest_close=closes[-1],
        ema_20=ema20,
        ema_50=ema50,
        ema_200=ema200,
        rsi=rsi_value,
        macd_histogram=macd_hist[-1],
        roc=roc_value,
        atr=atr_value,
        average_range=range_value,
        bollinger_width=width,
        relative_volume=volume_ratio,
        session_vwap=vwap_value,
        direction=_direction(
            candles,
            direction_periods,
            require_price_and_slope=timeframe in ("4h", "1h"),
        ),
    )


def _momentum_vote(evidence: TimeframeEvidence) -> int | None:
    values = (evidence.macd_histogram, evidence.rsi, evidence.roc)
    if any(value is None for value in values):
        return None
    macd_histogram, rsi_value, roc_value = values
    rsi_vote = 1 if 50 < rsi_value < 70 else -1 if 30 < rsi_value < 50 else 0
    votes = (
        1 if macd_histogram > 0 else -1 if macd_histogram < 0 else 0,
        rsi_vote,
        1 if roc_value > 0 else -1 if roc_value < 0 else 0,
    )
    total = sum(votes)
    return 1 if total > 0 else -1 if total < 0 else 0


def _fvg_vote(
    candles: Sequence[Candle], structure: StructureAnalysis
) -> int | None:
    """Return directional evidence only when the latest closed candle reacts at an active FVG.

    A gap is ignored after a close-through invalidation or a full traversal.
    A bullish reaction must close in the upper half of the zone; bearish is
    the inverse. This is confluence evidence, never a standalone trigger.
    """
    if len(candles) < 3 or not structure.fair_value_gaps:
        return None
    latest = candles[-1]
    reactions: list[int] = []
    for gap in reversed(structure.fair_value_gaps):
        later = candles[gap.candle_index + 1:]
        midpoint = (gap.lower + gap.upper) / 2
        if gap.direction == "BULLISH":
            invalidated = any(row.close < gap.lower for row in later)
            filled = any(row.low <= gap.lower for row in later)
            interacted = latest.low <= gap.upper and latest.high >= gap.lower
            if not invalidated and not filled and interacted and latest.close >= midpoint:
                reactions.append(1)
        else:
            invalidated = any(row.close > gap.upper for row in later)
            filled = any(row.high >= gap.upper for row in later)
            interacted = latest.high >= gap.lower and latest.low <= gap.upper
            if not invalidated and not filled and interacted and latest.close <= midpoint:
                reactions.append(-1)
        if reactions:
            break
    return reactions[0] if reactions else None


def _structural_stop(
    structure: StructureAnalysis, direction: int | None, entry: float
) -> float | None:
    """Return the latest confirmed 5m swing on the protective side of entry.

    The structure object is built only from the supplied closed 5m candles,
    so its confirmed pivots are already causal. Do not compare their timestamps
    with the open time of a different timeframe's candle.
    """
    if direction == 1:
        valid = [
            swing.price for swing in structure.swings
            if swing.kind == "LOW" and swing.price < entry
        ]
    elif direction == -1:
        valid = [
            swing.price for swing in structure.swings
            if swing.kind == "HIGH" and swing.price > entry
        ]
    else:
        return None
    return valid[-1] if valid else None


def _trend_pullback_setup_vote(
    *,
    context_direction: int | None,
    setup_candles: Sequence[Candle],
    confirmation: StructureAnalysis,
    confirmation_candles: Sequence[Candle],
    confirmation_atr: float | None = None,
    ema_fast_period: int = 20,
    ema_slow_period: int = 50,
    atr_period: int = 14,
    pullback_lookback_bars: int = 4,
    trigger_max_age_bars: int = 3,
    touch_atr_tolerance: float = 0.25,
    retest_atr_tolerance: float = 0.15,
    require_retest: bool = False,
) -> tuple[int | None, str]:
    """Require a 15m trend pullback followed by a fresh 5m structure break.

    When require_retest is false, the BOS/CHoCH must occur on the latest closed
    5m candle; the backtest enters on the next candle. When true, the existing
    retest-and-reclaim confirmation is used as a research control. The 4H/1H
    bias and 15m EMA20/EMA50 pullback rules are unchanged in both modes.
    """
    if context_direction not in (-1, 1):
        return None, "WAIT: higher-timeframe EMA trend and 4H swing structure are not aligned"
    if len(setup_candles) < max(ema_slow_period, atr_period) + 2:
        return None, "WAIT: insufficient 15m history for trend pullback"
    if len(confirmation_candles) < 3 or confirmation_atr is None or confirmation_atr <= 0:
        return None, "WAIT: insufficient 5m history or ATR for entry confirmation"

    closes = [row.close for row in setup_candles]
    highs = [row.high for row in setup_candles]
    lows = [row.low for row in setup_candles]
    fast_values = ema(closes, ema_fast_period)
    slow_values = ema(closes, ema_slow_period)
    atr_values = atr(highs, lows, closes, atr_period)

    pullback_index = None
    start = max(0, len(setup_candles) - pullback_lookback_bars)
    for index in range(start, len(setup_candles)):
        fast = fast_values[index]
        slow = slow_values[index]
        current_atr = atr_values[index]
        if fast is None or slow is None or current_atr is None or current_atr <= 0:
            continue
        candle = setup_candles[index]
        tolerance = touch_atr_tolerance * current_atr
        if context_direction == 1:
            touched_ema = fast - tolerance <= candle.low <= fast + tolerance
            rejected = (
                candle.close >= fast
                and candle.close > slow
                and candle.close > candle.open
            )
        else:
            touched_ema = fast - tolerance <= candle.high <= fast + tolerance
            rejected = (
                candle.close <= fast
                and candle.close < slow
                and candle.close < candle.open
            )
        if touched_ema and rejected:
            pullback_index = index

    if pullback_index is None:
        return None, "WAIT: no 15m EMA20 pullback and rejection"

    pullback_closed_at = (
        setup_candles[pullback_index].timestamp + timedelta(minutes=15)
    )
    expected_direction = "BULLISH" if context_direction == 1 else "BEARISH"
    latest_index = len(confirmation_candles) - 1
    triggers = [
        event for event in confirmation.events
        if event.kind in {"BOS", "CHOCH"}
        and event.direction == expected_direction
        and event.time >= pullback_closed_at
        and (
            1 <= latest_index - event.candle_index <= trigger_max_age_bars
            if require_retest
            else latest_index == event.candle_index
        )
    ]
    if not triggers:
        reason = (
            "WAIT: no fresh 5m BOS/CHoCH after the 15m pullback"
            if require_retest
            else "WAIT: no 5m BOS/CHoCH on the latest closed candle after the 15m pullback"
        )
        return None, reason

    trigger = max(triggers, key=lambda event: event.candle_index)
    if not require_retest:
        return context_direction, "TREND_PULLBACK_BREAK_CONFIRMED"

    latest = confirmation_candles[-1]
    intervening = confirmation_candles[trigger.candle_index + 1:-1]
    if context_direction == 1:
        invalidated = any(row.close < trigger.price for row in intervening)
        touched_level = (
            trigger.price - retest_atr_tolerance * confirmation_atr
            <= latest.low
            <= trigger.price + retest_atr_tolerance * confirmation_atr
        )
        reclaimed = latest.close > trigger.price and latest.close > latest.open
    else:
        invalidated = any(row.close > trigger.price for row in intervening)
        touched_level = (
            trigger.price - retest_atr_tolerance * confirmation_atr
            <= latest.high
            <= trigger.price + retest_atr_tolerance * confirmation_atr
        )
        reclaimed = latest.close < trigger.price and latest.close < latest.open

    if invalidated:
        return None, "WAIT: 5m structure break failed before its retest"
    if not touched_level or not reclaimed:
        return None, "WAIT: waiting for a 5m retest and directional reclaim of the broken level"

    return context_direction, "TREND_PULLBACK_RETEST_CONFIRMED"


def analyze_market(
    *,
    symbol: str,
    category: MarketCategory,
    candles_by_timeframe: Mapping[str, Sequence[Candle]],
    signal_config: SignalConfig | None = None,
    volume_available: bool = True,
) -> MarketAnalysis:
    """Analyze 4h/1h context and 15m/5m setup using closed candles only.

    Required roles: 4h context, 1h confirmation, 15m setup, 5m confirmation.
    All four series must be supplied in chronological order. Insufficient
    indicator history remains unavailable and forces WAIT through coverage
    and required-evidence checks.
    """
    if not symbol.strip():
        raise ValueError("symbol is required")
    missing = set(REQUIRED_TIMEFRAMES) - set(candles_by_timeframe)
    if missing:
        raise ValueError("Missing timeframes: " + ", ".join(sorted(missing)))
    for timeframe in REQUIRED_TIMEFRAMES:
        _validate_series(candles_by_timeframe[timeframe], timeframe)

    profile = get_indicator_profile(category)
    evidence = {
        timeframe: _timeframe_evidence(
            timeframe, candles_by_timeframe[timeframe], profile
        )
        for timeframe in REQUIRED_TIMEFRAMES
    }

    structures = {
        timeframe: analyze_market_structure(
            list(candles_by_timeframe[timeframe]),
            atr_period=profile.atr_period,
        )
        for timeframe in REQUIRED_TIMEFRAMES
    }
    structure_4h = structures["4h"]
    structure_1h = structures["1h"]
    structure_15m = structures["15m"]
    structure_5m = structures["5m"]
    four_hour_structure_direction = _confirmed_swing_direction(structure_4h)
    four_hour_direction = evidence["4h"].direction
    one_hour_direction = evidence["1h"].direction
    if four_hour_direction is None or four_hour_structure_direction is None:
        trend_vote = None
    elif four_hour_direction in (-1, 1) and four_hour_structure_direction == four_hour_direction:
        trend_vote = four_hour_direction
    else:
        trend_vote = 0

    if trend_vote is None or one_hour_direction is None:
        mtf_vote = None
    elif trend_vote in (-1, 1) and one_hour_direction == trend_vote:
        mtf_vote = one_hour_direction
    else:
        mtf_vote = 0

    context_direction = (
        trend_vote
        if trend_vote in (-1, 1) and mtf_vote == trend_vote
        else 0 if trend_vote is not None and mtf_vote is not None else None
    )

    # Keep the higher-timeframe contributions distinct: TREND represents 4H
    # EMA position/slope confirmed by 4H swing structure; MULTI_TIMEFRAME is
    # the independent 1H EMA position/slope alignment with that 4H direction.
    # The 15M pullback and 5M break/retest define the entry sequence.

    momentum_vote = _momentum_vote(evidence["15m"])
    five_minute = evidence["5m"]
    latest_5m_candle = candles_by_timeframe["5m"][-1]
    body_size = abs(latest_5m_candle.close - latest_5m_candle.open)
    if five_minute.atr is None or five_minute.average_range is None or five_minute.bollinger_width is None:
        volatility_vote = None
    else:
        volatility_vote = (
            1 if latest_5m_candle.close > latest_5m_candle.open and body_size >= 1.2 * five_minute.atr
            else -1 if latest_5m_candle.close < latest_5m_candle.open and body_size >= 1.2 * five_minute.atr
            else 0
        )
    if (
        not volume_available
        or five_minute.relative_volume is None
        or five_minute.session_vwap is None
    ):
        volume_vote = None
    elif five_minute.relative_volume >= 1.0 and five_minute.latest_close > five_minute.session_vwap:
        volume_vote = 1
    elif five_minute.relative_volume >= 1.0 and five_minute.latest_close < five_minute.session_vwap:
        volume_vote = -1
    else:
        volume_vote = 0

    structure_vote, setup_sequence_status = _trend_pullback_setup_vote(
        context_direction=context_direction,
        setup_candles=candles_by_timeframe["15m"],
        confirmation=structure_5m,
        confirmation_candles=candles_by_timeframe["5m"],
        confirmation_atr=evidence["5m"].atr,
        ema_fast_period=profile.ema_periods[0],
        ema_slow_period=profile.ema_periods[1],
        atr_period=profile.atr_period,
    )

    five_minute_candles = list(candles_by_timeframe["5m"])
    session_rows = session_context(
        [c.timestamp + timedelta(minutes=5) for c in five_minute_candles],
        [c.high for c in five_minute_candles],
        [c.low for c in five_minute_candles],
    )
    latest_session = session_rows[-1]
    candlestick_patterns_by_timeframe = {
        timeframe: tuple(
            pattern.name for pattern in detect_candlestick_patterns(
                list(candles_by_timeframe[timeframe])
            )
            if pattern.index == len(candles_by_timeframe[timeframe]) - 1
        )
        for timeframe in REQUIRED_TIMEFRAMES
    }
    detected_patterns = detect_candlestick_patterns(five_minute_candles)
    recent_patterns = [
        pattern for pattern in detected_patterns
        if pattern.index == len(five_minute_candles) - 1
    ]
    pattern_directions = [pattern.direction for pattern in recent_patterns]
    chart_patterns_by_timeframe = {
        timeframe: detect_chart_patterns(list(candles_by_timeframe[timeframe]))
        for timeframe in REQUIRED_TIMEFRAMES
    }
    chart_patterns = chart_patterns_by_timeframe["5m"]
    chart_directions = [pattern.direction for pattern in chart_patterns]
    candlestick_vote = (
        1 if pattern_directions and all(value == 1 for value in pattern_directions)
        else -1 if pattern_directions and all(value == -1 for value in pattern_directions)
        else 0 if pattern_directions else None
    )
    chart_vote = (
        1 if chart_directions and all(value == 1 for value in chart_directions)
        else -1 if chart_directions and all(value == -1 for value in chart_directions)
        else 0 if chart_directions else None
    )
    liquidity_metrics = analyze_liquidity_intelligence(
        candles=five_minute_candles,
        structure=structure_15m,
        session=latest_session,
        relative_volume=(
            five_minute.relative_volume if volume_available else None
        ),
        atr_value=five_minute.atr,
        rsi_value=five_minute.rsi,
        timeframe_directions=[evidence[key].direction for key in REQUIRED_TIMEFRAMES],
        confirmation_structure=structure_5m,
    )
    if (
        (category == MarketCategory.FOREX and latest_session.market_status != "OPEN")
        or latest_session.asian_range_high is None
        or latest_session.asian_range_low is None
    ):
        session_vote = None
    elif five_minute.latest_close > latest_session.asian_range_high:
        session_vote = 1
    elif five_minute.latest_close < latest_session.asian_range_low:
        session_vote = -1
    else:
        session_vote = 0

    fvg_votes = {
        timeframe: _fvg_vote(candles_by_timeframe[timeframe], structures[timeframe])
        for timeframe in REQUIRED_TIMEFRAMES
    }
    available_fvg_votes = [value for value in fvg_votes.values() if value is not None]
    fvg_vote = (
        available_fvg_votes[0]
        if available_fvg_votes and all(value == available_fvg_votes[0] for value in available_fvg_votes)
        else 0 if available_fvg_votes else None
    )

    votes = {
        EvidenceGroup.TREND: trend_vote,
        EvidenceGroup.MOMENTUM: momentum_vote,
        EvidenceGroup.VOLATILITY: volatility_vote,
        EvidenceGroup.VOLUME_LIQUIDITY: volume_vote,
        EvidenceGroup.MARKET_STRUCTURE: structure_vote,
        EvidenceGroup.MULTI_TIMEFRAME: mtf_vote,
        EvidenceGroup.SESSION: session_vote,
        EvidenceGroup.CANDLESTICK: candlestick_vote,
        EvidenceGroup.CHART_PATTERN: chart_vote,
        EvidenceGroup.SMART_MONEY: liquidity_metrics.directional_vote,
        EvidenceGroup.FAIR_VALUE_GAP: fvg_vote,
    }

    entry = five_minute.latest_close
    atr_value = five_minute.atr
    structure_stop = _structural_stop(structure_5m, structure_vote, entry)
    proposed_stop_price = None
    if setup_sequence_status in {
        "TREND_PULLBACK_RETEST_CONFIRMED",
        "TREND_PULLBACK_BREAK_CONFIRMED",
    } and atr_value is not None:
        # Anchor risk to the latest closed 5m confirmation candle: the retest
        # candle in retest mode, or the BOS/CHoCH candle in breakout mode.
        # The ATR buffer avoids placing the stop exactly on its wick.
        confirmation_candle = candles_by_timeframe["5m"][-1]
        buffer = atr_value * 0.10
        proposed_stop_price = (
            confirmation_candle.low - buffer
            if structure_vote == 1 else confirmation_candle.high + buffer
        )
        structure_stop = proposed_stop_price

    signal = generate_signal(
        symbol=symbol,
        category=category,
        votes=votes,
        entry_price=entry,
        atr=atr_value,
        structure_stop=structure_stop,
        config=signal_config,
    )
    if setup_sequence_status not in {
        "TREND_PULLBACK_RETEST_CONFIRMED",
        "TREND_PULLBACK_BREAK_CONFIRMED",
    }:
        signal = replace(
            signal,
            action=SignalAction.WAIT,
            strength=SignalStrength.NONE,
            entry=None,
            stop_loss=None,
            take_profit_1=None,
            take_profit_2=None,
            risk_reward_1=None,
            risk_reward_2=None,
            reasons=signal.reasons + (setup_sequence_status,),
        )
    market_status = (
        "OPEN_24_7" if category == MarketCategory.CRYPTO
        else latest_session.market_status if category == MarketCategory.FOREX
        else "PROVIDER_HOURS_UNVERIFIED"
    )
    market_status_reason = (
        "Crypto markets trade continuously" if category == MarketCategory.CRYPTO
        else latest_session.market_status_reason if category == MarketCategory.FOREX
        else "Metals hours vary by provider and instrument; schedule not verified"
    )
    if category == MarketCategory.FOREX and market_status == "CLOSED":
        signal = replace(
            signal,
            action=SignalAction.WAIT,
            strength=SignalStrength.NONE,
            entry=None,
            stop_loss=None,
            take_profit_1=None,
            take_profit_2=None,
            risk_reward_1=None,
            risk_reward_2=None,
            reasons=signal.reasons + ("WAIT: market calendar reports the FX market is closed",),
        )
    return MarketAnalysis(
        symbol=symbol,
        category=category,
        timeframes=evidence,
        votes=votes,
        structure_4h=structure_4h,
        structure_1h=structure_1h,
        structure_15m=structure_15m,
        structure_5m=structure_5m,
        signal=signal,
        active_sessions=latest_session.active_sessions,
        market_status=market_status,
        market_status_reason=market_status_reason,
        latest_candlestick_patterns=tuple(pattern.name for pattern in recent_patterns),
        candlestick_patterns_by_timeframe=candlestick_patterns_by_timeframe,
        latest_chart_patterns=tuple(pattern.name for pattern in chart_patterns),
        chart_patterns_by_timeframe={
            timeframe: tuple(pattern.name for pattern in patterns)
            for timeframe, patterns in chart_patterns_by_timeframe.items()
        },
        liquidity_intelligence=liquidity_metrics,
        setup_sequence_status=setup_sequence_status,
        proposed_stop_price=proposed_stop_price,
        four_hour_ema_direction=four_hour_direction,
        four_hour_swing_direction=four_hour_structure_direction,
        four_hour_combined_direction=trend_vote,
        one_hour_ema_direction=one_hour_direction,
        final_context_direction=context_direction,
    )



def rescore_market_analysis(
    analysis: MarketAnalysis,
    signal_config: SignalConfig | None = None,
) -> MarketAnalysis:
    """Apply a policy to already-computed market evidence without recalculating indicators."""
    five_minute = analysis.timeframes["5m"]
    entry = five_minute.latest_close
    structure_vote = analysis.votes[EvidenceGroup.MARKET_STRUCTURE]
    structure_stop = (
        analysis.proposed_stop_price
        if analysis.proposed_stop_price is not None
        else _structural_stop(analysis.structure_5m, structure_vote, entry)
    )
    signal = generate_signal(
        symbol=analysis.symbol,
        category=analysis.category,
        votes=analysis.votes,
        entry_price=entry,
        atr=five_minute.atr,
        structure_stop=structure_stop,
        config=signal_config,
    )
    if analysis.setup_sequence_status not in {
        "TREND_PULLBACK_RETEST_CONFIRMED",
        "TREND_PULLBACK_BREAK_CONFIRMED",
    }:
        signal = replace(
            signal,
            action=SignalAction.WAIT,
            strength=SignalStrength.NONE,
            entry=None,
            stop_loss=None,
            take_profit_1=None,
            take_profit_2=None,
            risk_reward_1=None,
            risk_reward_2=None,
            reasons=signal.reasons + (analysis.setup_sequence_status,),
        )
    if analysis.category == MarketCategory.FOREX and analysis.market_status == "CLOSED":
        signal = replace(
            signal,
            action=SignalAction.WAIT,
            strength=SignalStrength.NONE,
            entry=None,
            stop_loss=None,
            take_profit_1=None,
            take_profit_2=None,
            risk_reward_1=None,
            risk_reward_2=None,
            reasons=signal.reasons + ("WAIT: market calendar reports the FX market is closed",),
        )
    return replace(analysis, signal=signal)
