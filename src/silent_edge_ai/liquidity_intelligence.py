"""Lightweight liquidity and execution-context research metrics.

These calculations describe observable OHLCV behaviour. They do not identify
actual institutions, prove stop-loss liquidations, or estimate win probability.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from silent_edge_ai.models import Candle
from silent_edge_ai.sessions import SessionContext
from silent_edge_ai.structure import StructureAnalysis


@dataclass(frozen=True)
class LiquidityIntelligence:
    crowd_panic_index: int | None
    absorption_index: int | None
    liquidity_magnet: float | None
    liquidity_magnet_direction: int | None
    inducement_level: float | None
    inducement_direction: int | None
    session_trap_direction: int | None
    displacement_velocity_atr: float | None
    mtf_confluence: int | None
    reward_risk_to_liquidity: float | None
    reward_risk_qualified: bool | None
    directional_vote: int | None
    status: str = "INSUFFICIENT_EVIDENCE"
    reasons: tuple[str, ...] = ()


def _clamp_score(value: float) -> int:
    return max(0, min(100, round(value)))


def analyze_liquidity_intelligence(
    *,
    candles: Sequence[Candle],
    structure: StructureAnalysis,
    session: SessionContext,
    relative_volume: float | None,
    atr_value: float | None,
    rsi_value: float | None,
    timeframe_directions: Sequence[int | None],
    confirmation_structure: StructureAnalysis | None = None,
    tolerance: float = 0.0015,
) -> LiquidityIntelligence:
    if not 0 < tolerance < 0.05:
        raise ValueError("tolerance must be between 0 and 0.05")
    if not candles:
        return LiquidityIntelligence(None, None, None, None, None, None,
                                     None, None, None, None, None, None,
                                     "INSUFFICIENT_EVIDENCE", ("No closed candles available",))

    latest = candles[-1]
    candle_range = latest.high - latest.low
    body = abs(latest.close - latest.open)
    upper_wick = latest.high - max(latest.open, latest.close)
    lower_wick = min(latest.open, latest.close) - latest.low
    latest_close_time = latest.timestamp + timedelta(minutes=5)
    latest_sweep = next(
        (event for event in reversed(structure.events)
         if event.kind == "LIQUIDITY_SWEEP"
         # StructureEvent.time is the 15m candle OPEN. A sweep is known only
         # after that candle closes and before the 5m confirmation sequence.
         and event.time + timedelta(minutes=15) <= latest.timestamp
         and latest.timestamp - (event.time + timedelta(minutes=15)) <= timedelta(minutes=60)),
        None,
    )
    panic = None
    if latest_sweep is not None and candle_range > 0:
        rejection = (
            upper_wick if latest_sweep.direction == "BEARISH" else lower_wick
        )
        volume_factor = min(relative_volume or 0.0, 3.0) / 3.0
        panic = _clamp_score(
            60 * rejection / candle_range + 40 * volume_factor
        )

    absorption = None
    if relative_volume is not None and candle_range > 0:
        volume_component = min(max(relative_volume - 1.0, 0.0) / 2.0, 1.0)
        small_body_component = max(0.0, 1.0 - body / candle_range)
        near_level = any(
            abs(latest.close - swing.price) <= max(
                atr_value or candle_range, latest.close * tolerance
            )
            for swing in structure.swings
        )
        absorption = _clamp_score(
            100 * volume_component * small_body_component
            if near_level else 50 * volume_component * small_body_component
        )

    swept_or_broken = {
        event.reference_time for event in structure.events
        if event.kind in {"BOS", "CHOCH", "LIQUIDITY_SWEEP"}
    }
    available_levels = [
        swing for swing in structure.swings
        if swing.pivot_time not in swept_or_broken
    ]
    above = [s.price for s in available_levels if s.kind == "HIGH" and s.price > latest.close]
    below = [s.price for s in available_levels if s.kind == "LOW" and s.price < latest.close]
    candidates = [(price, 1) for price in above] + [(price, -1) for price in below]
    magnet, magnet_direction = (
        min(candidates, key=lambda item: abs(item[0] - latest.close))
        if candidates else (None, None)
    )

    highs = [s for s in structure.swings if s.kind == "HIGH"]
    lows = [s for s in structure.swings if s.kind == "LOW"]
    inducement_level = None
    inducement_direction = None
    for group, direction in ((highs, -1), (lows, 1)):
        if len(group) >= 2:
            first, second = group[-2:]
            denominator = max(abs(first.price), abs(second.price), 1e-12)
            if abs(first.price - second.price) / denominator <= tolerance:
                inducement_level = (first.price + second.price) / 2
                inducement_direction = direction
                break

    session_trap = None
    if session.london_new_york_overlap and session.asian_range_high is not None:
        if latest.high > session.asian_range_high and latest.close < session.asian_range_high:
            session_trap = -1
        elif (
            session.asian_range_low is not None
            and latest.low < session.asian_range_low
            and latest.close > session.asian_range_low
        ):
            session_trap = 1

    # Use the actual 5m displacement event from the sequential pipeline.
    # The latest candle may instead be the later BOS/CHoCH confirmation; it
    # must not be required to repeat the displacement body itself.
    displacement_event = None
    if latest_sweep is not None and confirmation_structure is not None:
        sweep_confirmed_at = latest_sweep.time + timedelta(minutes=15)
        displacement_event = next(
            (event for event in reversed(confirmation_structure.events)
             if event.kind == "DISPLACEMENT"
             and event.time + timedelta(minutes=5) > sweep_confirmed_at
             and event.time + timedelta(minutes=5) <= latest_close_time
             and latest_close_time - (event.time + timedelta(minutes=5)) <= timedelta(minutes=15)),
            None,
        )
        if displacement_event is not None:
            displacement = (
                displacement_event.price / atr_value
                if atr_value is not None and atr_value > 0 else None
            )
            displacement_direction = (
                1 if displacement_event.direction == "BULLISH"
                else -1 if displacement_event.direction == "BEARISH" else None
            )
        else:
            displacement = None
            displacement_direction = None
    else:
        # Backwards-compatible fallback for direct callers without a separate
        # confirmation structure. Production pipeline supplies that structure.
        displacement = (
            body / atr_value if atr_value is not None and atr_value > 0 else None
        )
        displacement_direction = (
            1 if latest.close > latest.open
            else -1 if latest.close < latest.open else None
        )

    # Neutral (0) means the timeframe was analysed but is directionless;
    # only None means its context is unavailable. Include neutral values in
    # the denominator so a 3-of-4 directional alignment correctly equals 75%.
    directions = [value for value in timeframe_directions if value in (-1, 1)]
    mtf_data_complete = bool(timeframe_directions) and all(
        value in (-1, 0, 1) for value in timeframe_directions
    )
    mtf = (
        round(100 * max(directions.count(1), directions.count(-1)) / len(timeframe_directions))
        if mtf_data_complete and directions
        else None
    )

    rr = None
    dominant_direction = (
        1 if directions.count(1) > directions.count(-1)
        else -1 if directions.count(-1) > directions.count(1)
        else None
    )
    directional_target = (
        min(above) if dominant_direction == 1 and above
        else max(below) if dominant_direction == -1 and below
        else None
    )
    if directional_target is not None and atr_value is not None and atr_value > 0:
        stop_distance = 1.5 * atr_value
        reward = abs(directional_target - latest.close)
        rr = reward / stop_distance if stop_distance > 0 else None
    rr_qualified = rr >= 4.0 if rr is not None else None

    sweep_direction = (
        1 if latest_sweep is not None and latest_sweep.direction == "BULLISH"
        else -1 if latest_sweep is not None and latest_sweep.direction == "BEARISH"
        else None
    )
    mtf_direction = (
        1 if directions.count(1) > directions.count(-1)
        else -1 if directions.count(-1) > directions.count(1)
        else None
    ) if mtf is not None and mtf >= 75 else None

    # A recent sweep, a later confirmed 5m displacement, and aligned MTF
    # context are required. A later BOS/CHoCH candle need not itself be a
    # second displacement candle. The 4R liquidity-target filter is unchanged.
    displacement_confirmed = (
        displacement_event is not None
        if confirmation_structure is not None
        else displacement is not None and displacement >= 1.5
    )
    sequence_valid = (
        latest_sweep is not None
        and displacement_confirmed
        and sweep_direction is not None
        and sweep_direction == displacement_direction == mtf_direction
    )
    raw_vote = sweep_direction if sequence_valid else None
    if sequence_valid and session_trap is not None and session_trap != raw_vote:
        raw_vote = 0
    vote = raw_vote if rr_qualified is True else None

    diagnostics: list[str] = []
    if latest_sweep is None:
        diagnostics.append("NO_RECENT_LIQUIDITY_SWEEP")
    if not displacement_confirmed:
        diagnostics.append("DISPLACEMENT_NOT_CONFIRMED_AFTER_SWEEP")
    if (
        sweep_direction is not None
        and displacement_direction is not None
        and displacement_direction != sweep_direction
    ):
        diagnostics.append("SWEEP_DISPLACEMENT_DIRECTION_CONFLICT")
    if mtf is None:
        diagnostics.append("MULTI_TIMEFRAME_CONTEXT_INCOMPLETE")
    elif mtf < 75:
        diagnostics.append("MULTI_TIMEFRAME_CONFLUENCE_BELOW_75")
    if rr_qualified is not True:
        diagnostics.append("LIQUIDITY_TARGET_RR_BELOW_4R_OR_UNAVAILABLE")
    if vote is None:
        smart_status = "WAITING_FOR_CONFIRMATION"
    elif vote == 1:
        smart_status = "CONFIRMED_BULLISH"
    elif vote == -1:
        smart_status = "CONFIRMED_BEARISH"
    else:
        smart_status = "CONFLICTING_EVIDENCE"

    # RSI is retained as context only; it cannot manufacture a panic event.
    _ = rsi_value
    return LiquidityIntelligence(
        panic, absorption, magnet, magnet_direction,
        inducement_level, inducement_direction, session_trap,
        displacement, mtf, rr, rr_qualified, vote, smart_status, tuple(diagnostics),
    )
