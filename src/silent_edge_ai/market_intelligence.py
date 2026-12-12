"""Deterministic market-context diagnostics that separate conflict from missing data.

This layer describes evidence quality and timeframe agreement. It does not
create signals, infer win probability, or alter the production signal policy.
"""
from __future__ import annotations

from collections.abc import Mapping

from silent_edge_ai.signals import REQUIRED_GROUPS, EvidenceGroup

TIMEFRAMES = ("4h", "1h", "15m", "5m")
VOTE_NAMES = {
    EvidenceGroup.TREND: "trend",
    EvidenceGroup.MOMENTUM: "momentum",
    EvidenceGroup.VOLATILITY: "volatility",
    EvidenceGroup.VOLUME_LIQUIDITY: "volume_liquidity",
    EvidenceGroup.MARKET_STRUCTURE: "market_structure",
    EvidenceGroup.MULTI_TIMEFRAME: "multi_timeframe",
    EvidenceGroup.SESSION: "session",
    EvidenceGroup.CANDLESTICK: "candlestick",
    EvidenceGroup.CHART_PATTERN: "chart_pattern",
    EvidenceGroup.SMART_MONEY: "smart_money",
    EvidenceGroup.FAIR_VALUE_GAP: "fair_value_gap",
}


def _direction_name(value: int | None) -> str:
    return {1: "BULLISH", -1: "BEARISH", 0: "MIXED", None: "UNAVAILABLE"}[value]


def _pair_state(left: int | None, right: int | None) -> str:
    if left is None or right is None:
        return "INCOMPLETE"
    if left == 0 or right == 0:
        return "MIXED"
    if left != right:
        return "CONFLICT"
    return "BULLISH" if left == 1 else "BEARISH"


def summarize_market_intelligence(
    *,
    timeframes: Mapping[str, object],
    votes: Mapping[EvidenceGroup, int | None],
) -> dict[str, object]:
    """Summarize timeframe alignment, evidence availability and conflicts."""
    directions = {
        timeframe: getattr(timeframes.get(timeframe), "direction", None)
        for timeframe in TIMEFRAMES
    }
    direction_labels = {
        timeframe: _direction_name(value)
        for timeframe, value in directions.items()
    }
    higher = _pair_state(directions["4h"], directions["1h"])
    lower = _pair_state(directions["15m"], directions["5m"])

    if higher == "INCOMPLETE" or lower == "INCOMPLETE":
        cross = "INCOMPLETE"
    elif higher == "CONFLICT" or lower == "CONFLICT":
        cross = "CONFLICT"
    elif higher in {"BULLISH", "BEARISH"} and lower in {"BULLISH", "BEARISH"}:
        cross = "ALIGNED_" + higher if higher == lower else "HIGHER_LOWER_CONFLICT"
    else:
        cross = "MIXED"

    evidence: dict[str, str] = {}
    for group, name in VOTE_NAMES.items():
        value = votes.get(group)
        evidence[name] = {
            1: "BULLISH", -1: "BEARISH", 0: "NEUTRAL", None: "UNAVAILABLE"
        }[value]

    missing_required = sorted(
        VOTE_NAMES[group] for group in REQUIRED_GROUPS if votes.get(group) is None
    )
    bullish = sum(value == "BULLISH" for value in evidence.values())
    bearish = sum(value == "BEARISH" for value in evidence.values())
    neutral = sum(value == "NEUTRAL" for value in evidence.values())
    unavailable = sum(value == "UNAVAILABLE" for value in evidence.values())

    conflicts: list[str] = []
    if higher == "CONFLICT":
        conflicts.append("4H and 1H directions disagree")
    if lower == "CONFLICT":
        conflicts.append("15M and 5M directions disagree")
    if cross == "HIGHER_LOWER_CONFLICT":
        conflicts.append("Lower-timeframe direction opposes higher-timeframe context")
    if bullish and bearish:
        conflicts.append("Directional evidence groups contain both bullish and bearish votes")

    if missing_required or cross == "INCOMPLETE":
        state = "INCOMPLETE"
    elif conflicts:
        state = "CONFLICTED"
    elif cross.startswith("ALIGNED_"):
        state = "ALIGNED"
    else:
        state = "MIXED"

    return {
        "state": state,
        "higher_timeframe": higher,
        "lower_timeframe": lower,
        "cross_timeframe": cross,
        "directions": direction_labels,
        "evidence": evidence,
        "counts": {
            "bullish": bullish,
            "bearish": bearish,
            "neutral": neutral,
            "unavailable": unavailable,
            "total": len(evidence),
        },
        "missing_required": missing_required,
        "conflicts": conflicts,
    }
