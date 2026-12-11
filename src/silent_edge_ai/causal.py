"""Causal multi-timeframe setup generation for historical research.

Only fully closed candles are exposed to the strategy callback at each
decision point. Candle timestamps are treated as interval-open timestamps.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from types import MappingProxyType

from silent_edge_ai.backtest import BacktestSetup
from silent_edge_ai.models import Candle

TIMEFRAME_DURATIONS = {
    "1m": timedelta(minutes=1),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
    "1d": timedelta(days=1),
    "1w": timedelta(weeks=1),
}


def build_causal_setups(
    candles_by_timeframe: Mapping[str, Sequence[Candle]],
    setup_builder: Callable[[datetime, Mapping[str, tuple[Candle, ...]]], BacktestSetup | None],
    *,
    decision_timeframe: str = "5m",
    decision_start_time: datetime | None = None,
    decision_end_time: datetime | None = None,
    max_history_candles: int | None = None,
) -> tuple[BacktestSetup, ...]:
    """Call a strategy only with data fully closed at each decision time.

    Candle timestamps represent interval opens. A candle is visible only
    when its open timestamp plus the timeframe duration is <= the decision
    candle's close time. Optional start and history limits allow efficient
    out-of-sample evaluation without replaying every training decision.
    """
    if decision_timeframe not in TIMEFRAME_DURATIONS:
        raise ValueError(f"Unsupported decision timeframe: {decision_timeframe}")
    if decision_timeframe not in candles_by_timeframe:
        raise ValueError("Decision timeframe candles are required")
    if not callable(setup_builder):
        raise TypeError("setup_builder must be callable")
    if max_history_candles is not None and max_history_candles < 1:
        raise ValueError("max_history_candles must be positive")
    if decision_start_time is not None and decision_start_time.tzinfo is None:
        raise ValueError("decision_start_time must be timezone-aware")
    if decision_end_time is not None and decision_end_time.tzinfo is None:
        raise ValueError("decision_end_time must be timezone-aware")
    if decision_start_time is not None and decision_end_time is not None and decision_end_time <= decision_start_time:
        raise ValueError("decision_end_time must be after decision_start_time")

    close_times_by_timeframe: dict[str, tuple[datetime, ...]] = {}
    for timeframe, candles in candles_by_timeframe.items():
        if timeframe not in TIMEFRAME_DURATIONS:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        if any(
            candles[index].timestamp >= candles[index + 1].timestamp
            for index in range(len(candles) - 1)
        ):
            raise ValueError(f"{timeframe} candles must be strictly chronological")
        duration = TIMEFRAME_DURATIONS[timeframe]
        close_times_by_timeframe[timeframe] = tuple(
            candle.timestamp + duration for candle in candles
        )

    setups: list[BacktestSetup] = []
    decision_candles = candles_by_timeframe[decision_timeframe]
    for decision_candle in decision_candles:
        decision_time = (
            decision_candle.timestamp + TIMEFRAME_DURATIONS[decision_timeframe]
        )
        if decision_start_time is not None and decision_time < decision_start_time:
            continue
        if decision_end_time is not None and decision_time >= decision_end_time:
            continue

        visible: dict[str, tuple[Candle, ...]] = {}
        for timeframe, candles in candles_by_timeframe.items():
            end = bisect_right(
                close_times_by_timeframe[timeframe], decision_time
            )
            start = (
                max(0, end - max_history_candles)
                if max_history_candles is not None else 0
            )
            visible[timeframe] = tuple(candles[start:end])

        readonly_history = MappingProxyType(visible)
        setup = setup_builder(decision_time, readonly_history)
        if setup is None:
            continue
        if setup.signal_time != decision_time:
            raise ValueError("A generated setup must use the current decision close timestamp")
        if setup.direction not in (-1, 1):
            raise ValueError("Generated setup direction must be +1 or -1")
        setups.append(setup)
    return tuple(setups)



def build_causal_setup_groups(
    candles_by_timeframe: Mapping[str, Sequence[Candle]],
    setup_builder: Callable[
        [datetime, Mapping[str, tuple[Candle, ...]]],
        Mapping[str, BacktestSetup | None],
    ],
    *,
    decision_timeframe: str = "5m",
    decision_start_time: datetime | None = None,
    decision_end_time: datetime | None = None,
    max_history_candles: int | None = None,
) -> dict[str, tuple[BacktestSetup, ...]]:
    """Generate multiple named strategy streams in one causal candle pass.

    The callback is invoked once per decision candle and may return one
    candidate per strategy. This shares history slicing and expensive analysis
    across strategies rather than replaying the same candle stream repeatedly.
    """
    if decision_timeframe not in TIMEFRAME_DURATIONS:
        raise ValueError(f"Unsupported decision timeframe: {decision_timeframe}")
    if decision_timeframe not in candles_by_timeframe:
        raise ValueError("Decision timeframe candles are required")
    if not callable(setup_builder):
        raise TypeError("setup_builder must be callable")
    if max_history_candles is not None and max_history_candles < 1:
        raise ValueError("max_history_candles must be positive")
    if decision_start_time is not None and decision_start_time.tzinfo is None:
        raise ValueError("decision_start_time must be timezone-aware")
    if decision_end_time is not None and decision_end_time.tzinfo is None:
        raise ValueError("decision_end_time must be timezone-aware")
    if decision_start_time is not None and decision_end_time is not None and decision_end_time <= decision_start_time:
        raise ValueError("decision_end_time must be after decision_start_time")

    close_times_by_timeframe: dict[str, tuple[datetime, ...]] = {}
    for timeframe, candles in candles_by_timeframe.items():
        if timeframe not in TIMEFRAME_DURATIONS:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        if any(
            candles[index].timestamp >= candles[index + 1].timestamp
            for index in range(len(candles) - 1)
        ):
            raise ValueError(f"{timeframe} candles must be strictly chronological")
        duration = TIMEFRAME_DURATIONS[timeframe]
        close_times_by_timeframe[timeframe] = tuple(
            candle.timestamp + duration for candle in candles
        )

    results: dict[str, list[BacktestSetup]] = {}
    decision_candles = candles_by_timeframe[decision_timeframe]
    duration = TIMEFRAME_DURATIONS[decision_timeframe]
    decision_opens = [candle.timestamp for candle in decision_candles]
    start_index = (
        bisect_left(decision_opens, decision_start_time - duration)
        if decision_start_time is not None else 0
    )
    for decision_candle in decision_candles[start_index:]:
        decision_time = decision_candle.timestamp + duration
        if decision_start_time is not None and decision_time < decision_start_time:
            continue
        if decision_end_time is not None and decision_time >= decision_end_time:
            continue
        visible: dict[str, tuple[Candle, ...]] = {}
        for timeframe, candles in candles_by_timeframe.items():
            end = bisect_right(close_times_by_timeframe[timeframe], decision_time)
            start = (
                max(0, end - max_history_candles)
                if max_history_candles is not None else 0
            )
            visible[timeframe] = tuple(candles[start:end])
        candidates = setup_builder(decision_time, MappingProxyType(visible))
        for name, setup in candidates.items():
            if not name.strip():
                raise ValueError("Strategy names cannot be blank")
            results.setdefault(name, [])
            if setup is None:
                continue
            if setup.signal_time != decision_time:
                raise ValueError("A generated setup must use the current decision close timestamp")
            if setup.direction not in (-1, 1):
                raise ValueError("Generated setup direction must be +1 or -1")
            results[name].append(setup)
    return {name: tuple(items) for name, items in results.items()}
