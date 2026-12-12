"""Weighted market-confluence signals. This module never executes orders."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType

from silent_edge_ai.instruments import MarketCategory


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    WAIT = "WAIT"


class SignalStrength(str, Enum):
    NONE = "NONE"
    WATCH = "WATCH"
    QUALIFIED = "QUALIFIED"
    STRONG = "STRONG"
    VERY_STRONG = "VERY_STRONG"
    FULL_ALIGNMENT = "FULL_ALIGNMENT"


class EvidenceGroup(str, Enum):
    TREND = "trend"
    MOMENTUM = "momentum"
    VOLATILITY = "volatility"
    VOLUME_LIQUIDITY = "volume_liquidity"
    MARKET_STRUCTURE = "market_structure"
    MULTI_TIMEFRAME = "multi_timeframe"
    SESSION = "session"
    CANDLESTICK = "candlestick"
    CHART_PATTERN = "chart_pattern"
    SMART_MONEY = "smart_money"
    FAIR_VALUE_GAP = "fair_value_gap"


DEFAULT_WEIGHTS = MappingProxyType({
    EvidenceGroup.TREND: 25,
    EvidenceGroup.MOMENTUM: 5,
    EvidenceGroup.VOLATILITY: 2,
    EvidenceGroup.VOLUME_LIQUIDITY: 3,
    EvidenceGroup.MARKET_STRUCTURE: 35,
    EvidenceGroup.MULTI_TIMEFRAME: 25,
    EvidenceGroup.SESSION: 1,
    EvidenceGroup.CANDLESTICK: 1,
    EvidenceGroup.CHART_PATTERN: 0,
    EvidenceGroup.SMART_MONEY: 1,
    EvidenceGroup.FAIR_VALUE_GAP: 2,
})

# The playbook is gated by higher-timeframe trend, the 15m pullback / 5m
# structure trigger, and higher-timeframe confluence. Other groups explain
# context; they cannot veto a valid primary setup simply by being unavailable.
REQUIRED_GROUPS = frozenset({
    EvidenceGroup.TREND,
    EvidenceGroup.MARKET_STRUCTURE,
    EvidenceGroup.MULTI_TIMEFRAME,
})


@dataclass(frozen=True)
class SignalConfig:
    """Independent category-owned signal policy; defaults are research settings."""

    weights: Mapping[EvidenceGroup, int] = field(default_factory=lambda: DEFAULT_WEIGHTS)
    minimum_signal_score: int = 70
    watch_score: int = 60
    minimum_data_coverage: int = 80
    required_groups: frozenset[EvidenceGroup] = REQUIRED_GROUPS
    stop_atr_multiple: float = 1.5
    max_stop_atr_multiple: float = 3.0
    tp1_r_multiple: float = 1.0
    tp2_r_multiple: float = 2.0

    def __post_init__(self) -> None:
        if sum(self.weights.values()) != 100:
            raise ValueError("Signal group weights must total 100")
        if any(weight < 0 for weight in self.weights.values()):
            raise ValueError("Signal group weights cannot be negative")
        if not 1 <= self.watch_score < self.minimum_signal_score <= 100:
            raise ValueError("Signal thresholds must satisfy 1 <= watch < signal <= 100")
        if not 1 <= self.minimum_data_coverage <= 100:
            raise ValueError("minimum_data_coverage must be between 1 and 100")
        if not self.required_groups.issubset(self.weights):
            raise ValueError("Every required group must have a configured weight")
        if self.stop_atr_multiple <= 0 or self.tp1_r_multiple <= 0:
            raise ValueError("Stop and TP1 multiples must be positive")
        if self.max_stop_atr_multiple < self.stop_atr_multiple:
            raise ValueError("Maximum stop distance must be at least the fallback stop multiple")
        if self.tp2_r_multiple <= self.tp1_r_multiple:
            raise ValueError("TP2 multiple must be greater than TP1")


# Separate policy objects: future category tuning cannot mutate another market.
SIGNAL_CONFIGS: dict[MarketCategory, SignalConfig] = {
    MarketCategory.CRYPTO: SignalConfig(),
    MarketCategory.FOREX: SignalConfig(),
    MarketCategory.METALS: SignalConfig(),
}


@dataclass(frozen=True)
class TradeSignal:
    symbol: str
    category: MarketCategory
    action: SignalAction
    strength: SignalStrength
    buy_score: int
    sell_score: int
    data_coverage: int
    entry: float | None
    stop_loss: float | None
    take_profit_1: float | None
    take_profit_2: float | None
    risk_reward_1: float | None
    risk_reward_2: float | None
    reasons: tuple[str, ...]
    note: str = "Research signal only. No order has been placed."

    @property
    def is_trade_signal(self) -> bool:
        return self.action in (SignalAction.BUY, SignalAction.SELL)


def _strength(score: int, config: SignalConfig) -> SignalStrength:
    if score < config.watch_score:
        return SignalStrength.NONE
    if score < config.minimum_signal_score:
        return SignalStrength.WATCH
    if score < 80:
        return SignalStrength.QUALIFIED
    if score < 90:
        return SignalStrength.STRONG
    if score < 100:
        return SignalStrength.VERY_STRONG
    return SignalStrength.FULL_ALIGNMENT


def generate_signal(
    *,
    symbol: str,
    category: MarketCategory,
    votes: Mapping[EvidenceGroup, int | None],
    entry_price: float | None,
    atr: float | None,
    structure_stop: float | None = None,
    config: SignalConfig | None = None,
) -> TradeSignal:
    """Score group-level evidence and return a proposed setup, never an order.

    Each vote must be +1 (bullish), -1 (bearish), 0 (neutral), or None
    (unavailable). Scores use fixed total weights, so missing groups do not
    inflate the score. Required groups and minimum coverage must be present.
    """
    if not symbol.strip():
        raise ValueError("symbol is required")
    policy = config or SIGNAL_CONFIGS[category]

    unknown = set(votes) - set(policy.weights)
    if unknown:
        raise ValueError(f"Unknown evidence groups: {unknown}")
    if any(value not in (-1, 0, 1, None) for value in votes.values()):
        raise ValueError("Evidence votes must be -1, 0, 1, or None")

    available = {group: votes.get(group) for group in policy.weights}
    coverage_weight = sum(
        policy.weights[group] for group, vote in available.items() if vote is not None
    )
    coverage = round(coverage_weight)
    buy_points = sum(
        policy.weights[group] for group, vote in available.items() if vote == 1
    )
    sell_points = sum(
        policy.weights[group] for group, vote in available.items() if vote == -1
    )
    buy_score = round(buy_points)
    sell_score = round(sell_points)

    missing_required = [
        group.value for group in policy.required_groups if available[group] is None
    ]
    reasons = [
        f"{group.value}: {'bullish' if vote == 1 else 'bearish' if vote == -1 else 'neutral' if vote == 0 else 'unavailable'}"
        for group, vote in available.items()
    ]

    def wait(
        reason: str, strength: SignalStrength = SignalStrength.NONE
    ) -> TradeSignal:
        return TradeSignal(
            symbol=symbol,
            category=category,
            action=SignalAction.WAIT,
            strength=strength,
            buy_score=buy_score,
            sell_score=sell_score,
            data_coverage=coverage,
            entry=None,
            stop_loss=None,
            take_profit_1=None,
            take_profit_2=None,
            risk_reward_1=None,
            risk_reward_2=None,
            reasons=tuple(reasons + [reason]),
        )

    if missing_required:
        return wait("WAIT: required evidence unavailable: " + ", ".join(missing_required))
    if coverage < policy.minimum_data_coverage:
        return wait("WAIT: insufficient evidence coverage")
    if buy_score == sell_score:
        return wait("WAIT: no directional advantage or evidence is tied")
    action = SignalAction.BUY if buy_score > sell_score else SignalAction.SELL
    score = buy_score if action == SignalAction.BUY else sell_score
    opposing_score = sell_score if action == SignalAction.BUY else buy_score
    if score < policy.minimum_signal_score:
        return wait(
            "WAIT: directional alignment is below the signal threshold",
            strength=_strength(score, policy),
        )
    if score <= opposing_score:
        return wait("WAIT: opposing evidence is not sufficiently separated")
    if entry_price is None or atr is None or entry_price <= 0 or atr <= 0:
        return wait("WAIT: valid entry price and ATR are required to calculate risk levels")

    fallback_distance = atr * policy.stop_atr_multiple
    if action == SignalAction.BUY:
        stop = structure_stop if structure_stop is not None else entry_price - fallback_distance
        if stop <= 0 or stop >= entry_price:
            return wait("WAIT: buy stop must be positive and below entry")
        risk_distance = entry_price - stop
        tp1 = entry_price + risk_distance * policy.tp1_r_multiple
        tp2 = entry_price + risk_distance * policy.tp2_r_multiple
    else:
        stop = structure_stop if structure_stop is not None else entry_price + fallback_distance
        if stop <= entry_price:
            return wait("WAIT: sell stop must be above entry")
        risk_distance = stop - entry_price
        tp1 = entry_price - risk_distance * policy.tp1_r_multiple
        tp2 = entry_price - risk_distance * policy.tp2_r_multiple
        if tp2 <= 0:
            return wait("WAIT: calculated sell target is not a valid positive price")

    if risk_distance > atr * policy.max_stop_atr_multiple:
        return wait(
            "WAIT: structural stop is too far from entry "
            f"({risk_distance / atr:.3f} ATR; maximum {policy.max_stop_atr_multiple:.3f} ATR)"
        )

    reasons.append(f"directional alignment score: {score}/100")
    reasons.append(f"opposing alignment score: {opposing_score}/100")
    return TradeSignal(
        symbol=symbol,
        category=category,
        action=action,
        strength=_strength(score, policy),
        buy_score=buy_score,
        sell_score=sell_score,
        data_coverage=coverage,
        entry=entry_price,
        stop_loss=stop,
        take_profit_1=tp1,
        take_profit_2=tp2,
        risk_reward_1=policy.tp1_r_multiple,
        risk_reward_2=policy.tp2_r_multiple,
        reasons=tuple(reasons),
    )
