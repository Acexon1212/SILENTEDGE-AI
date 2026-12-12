"""Confirmed swing-based support and resistance candidates.

Levels are descriptive market structure references, not trade entries or
guaranteed reaction points. Only fully confirmed pivots are considered.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from silent_edge_ai.models import Candle
from silent_edge_ai.structure import StructureAnalysis

SUPPORTED_TIMEFRAMES = {"5m", "15m", "1h", "4h"}


@dataclass(frozen=True)
class PriceLevel:
    """One confirmed swing reference and its current structural status."""

    side: str
    price: float
    pivot_time: datetime
    confirmed_time: datetime
    age_bars: int
    distance_percent: float
    status: str


@dataclass(frozen=True)
class SupportResistanceAnalysis:
    """Nearest confirmed support/resistance candidates for one timeframe."""

    timeframe: str
    reference_close: float | None
    support: tuple[PriceLevel, ...]
    resistance: tuple[PriceLevel, ...]
    swept: tuple[PriceLevel, ...]
    broken: tuple[PriceLevel, ...]


def analyze_support_resistance(
    *,
    candles: Sequence[Candle],
    structure: StructureAnalysis,
    timeframe: str,
    max_levels: int = 8,
) -> SupportResistanceAnalysis:
    """Classify confirmed swing pivots around the latest closed-candle close.

    A high above the latest close is a resistance candidate; a low below it is
    a support candidate. Levels with a confirmed BOS/CHoCH reference, or now
    lying on the wrong side of the latest close, are not presented as active.
    Liquidity-swept pivots are reported separately, not silently treated as
    untouched support/resistance.

    The calculation intentionally does not invent touch counts, level
    strength, order-flow evidence, entries, stops or targets.
    """
    if timeframe not in SUPPORTED_TIMEFRAMES:
        raise ValueError(f"Unsupported timeframe: {timeframe}")
    if not isinstance(max_levels, int) or isinstance(max_levels, bool) or max_levels < 1:
        raise ValueError("max_levels must be a positive integer")

    if not candles:
        return SupportResistanceAnalysis(timeframe, None, (), (), (), ())

    for previous, current in zip(candles, candles[1:]):
        if current.timestamp <= previous.timestamp:
            raise ValueError("candles must be strictly chronological")

    latest_close = candles[-1].close
    if not isfinite(latest_close) or latest_close <= 0:
        raise ValueError("latest close must be a finite positive price")

    broken_references = {
        event.reference_time
        for event in structure.events
        if event.kind in {"BOS", "CHOCH"}
    }
    swept_references = {
        event.reference_time
        for event in structure.events
        if event.kind == "LIQUIDITY_SWEEP"
    }

    support: list[PriceLevel] = []
    resistance: list[PriceLevel] = []
    swept: list[PriceLevel] = []
    broken: list[PriceLevel] = []

    for swing in structure.swings:
        if swing.kind not in {"HIGH", "LOW"}:
            continue
        if not 0 <= swing.pivot_index < len(candles):
            raise ValueError("swing pivot index is outside the candle history")
        if not 0 <= swing.confirmation_index < len(candles):
            raise ValueError("swing confirmation index is outside the candle history")
        if swing.confirmation_index < swing.pivot_index:
            raise ValueError("swing cannot be confirmed before its pivot")
        if not isfinite(swing.price) or swing.price <= 0:
            continue

        side = "RESISTANCE" if swing.kind == "HIGH" else "SUPPORT"
        age_bars = len(candles) - 1 - swing.confirmation_index
        distance_percent = abs(swing.price - latest_close) / latest_close * 100
        status = "ACTIVE_CANDIDATE"

        level = PriceLevel(
            side=side,
            price=swing.price,
            pivot_time=swing.pivot_time,
            confirmed_time=swing.confirmed_time,
            age_bars=age_bars,
            distance_percent=distance_percent,
            status=status,
        )

        if swing.pivot_time in broken_references:
            broken.append(PriceLevel(**{**level.__dict__, "status": "BROKEN"}))
            continue
        if swing.pivot_time in swept_references:
            swept.append(PriceLevel(**{**level.__dict__, "status": "SWEPT"}))
            continue

        if swing.kind == "HIGH":
            if swing.price > latest_close:
                resistance.append(level)
            else:
                broken.append(PriceLevel(**{**level.__dict__, "status": "BROKEN"}))
        elif swing.price < latest_close:
            support.append(level)
        else:
            broken.append(PriceLevel(**{**level.__dict__, "status": "BROKEN"}))

    support.sort(key=lambda level: (level.distance_percent, -level.price))
    resistance.sort(key=lambda level: (level.distance_percent, level.price))
    swept.sort(key=lambda level: level.distance_percent)
    broken.sort(key=lambda level: level.distance_percent)

    return SupportResistanceAnalysis(
        timeframe=timeframe,
        reference_close=latest_close,
        support=tuple(support[:max_levels]),
        resistance=tuple(resistance[:max_levels]),
        swept=tuple(swept[:max_levels]),
        broken=tuple(broken[:max_levels]),
    )
