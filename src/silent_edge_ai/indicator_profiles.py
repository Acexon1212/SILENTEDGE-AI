"""Independent indicator research profiles for each market category.

These are feature-calculation settings, not complete trading strategies or
entry rules. Each category owns a separate profile so future tuning cannot
silently leak from one market into another.
"""

from __future__ import annotations

from dataclasses import dataclass

from silent_edge_ai.instruments import MarketCategory


@dataclass(frozen=True)
class IndicatorConfig:
    ema_periods: tuple[int, int, int] = (20, 50, 200)
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    rsi_period: int = 14
    stoch_rsi_period: int = 14
    stoch_rsi_k: int = 3
    stoch_rsi_d: int = 3
    roc_period: int = 12
    bollinger_period: int = 20
    bollinger_deviations: float = 2.0
    atr_period: int = 14
    average_range_period: int = 14
    relative_volume_period: int = 20
    volume_spike_multiplier: float = 2.0
    vwap_enabled: bool = True
    liquidity_sweeps_enabled: bool = True
    structure_lookback: int = 20

    def __post_init__(self) -> None:
        if tuple(sorted(self.ema_periods)) != self.ema_periods:
            raise ValueError("ema_periods must be in ascending order")
        numeric_periods = (
            *self.ema_periods,
            self.macd_fast,
            self.macd_slow,
            self.macd_signal,
            self.rsi_period,
            self.stoch_rsi_period,
            self.stoch_rsi_k,
            self.stoch_rsi_d,
            self.roc_period,
            self.bollinger_period,
            self.atr_period,
            self.average_range_period,
            self.relative_volume_period,
            self.structure_lookback,
        )
        if any(period < 1 for period in numeric_periods):
            raise ValueError("indicator periods must be positive")
        if self.macd_fast >= self.macd_slow:
            raise ValueError("MACD fast period must be less than slow period")
        if self.bollinger_deviations <= 0 or self.volume_spike_multiplier <= 0:
            raise ValueError("deviation and volume multipliers must be positive")


# Separate immutable objects by category. Their starting research parameters
# are intentionally equal; independent tuning and validation come later.
INDICATOR_PROFILES: dict[MarketCategory, IndicatorConfig] = {
    MarketCategory.CRYPTO: IndicatorConfig(),
    MarketCategory.FOREX: IndicatorConfig(),
    MarketCategory.METALS: IndicatorConfig(),
    MarketCategory.INDICES: IndicatorConfig(),
}


def get_indicator_profile(category: MarketCategory) -> IndicatorConfig:
    """Return the dedicated profile for a market category."""
    return INDICATOR_PROFILES[category]
