"""Causal multi-timeframe setup generation for historical research.

Only fully closed candles are exposed to the strategy callback at each
decision point. Candle timestamps are treated as interval-open timestamps.
"""
from __future__ import annotations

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
) -> tuple[BacktestSetup, ...]:
    """Call a strategy only with data fully closed at each decision time.

    Candle timestamps represent interval opens. A candle is visible only
    when its open timestamp plus the timeframe duration is <= the decision
    candle's close time. The callback must timestamp any setup at that
    decision close. This prevents using the final OHLC of a still-forming
    higher-timeframe candle.
    """
    if decision_timeframe not in TIMEFRAME_DURATIONS:
        raise ValueError(f"Unsupported decision timeframe: {decision_timeframe}")
    if decision_timeframe not in candles_by_timeframe:
        raise ValueError("Decision timeframe candles are required")
    if not callable(setup_builder):
        raise TypeError("setup_builder must be callable")

    for timeframe, candles in candles_by_timeframe.items():
        if timeframe not in TIMEFRAME_DURATIONS:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        if any(
            candles[index].timestamp >= candles[index + 1].timestamp
            for index in range(len(candles) - 1)
        ):
            raise ValueError(f"{timeframe} candles must be strictly chronological")

    decision_duration = TIMEFRAME_DURATIONS[decision_timeframe]
    setups: list[BacktestSetup] = []
    for decision_candle in candles_by_timeframe[decision_timeframe]:
        decision_time = decision_candle.timestamp + decision_duration
        visible: dict[str, tuple[Candle, ...]] = {}
        for timeframe, candles in candles_by_timeframe.items():
            duration = TIMEFRAME_DURATIONS[timeframe]
            visible[timeframe] = tuple(
                candle for candle in candles
                if candle.timestamp + duration <= decision_time
            )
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
