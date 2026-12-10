"""Configuration defaults and safety limits for SILENT EDGE AI."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class RiskConfig:
    max_risk_fraction: float = 0.01
    max_daily_drawdown_fraction: float = 0.02
    max_open_positions: int = 2

    def __post_init__(self) -> None:
        if not 0 < self.max_risk_fraction <= 0.01:
            raise ValueError("max_risk_fraction must be greater than 0 and at most 0.01")
        if not 0 < self.max_daily_drawdown_fraction <= 1:
            raise ValueError("max_daily_drawdown_fraction must be between 0 and 1")
        if self.max_open_positions < 1:
            raise ValueError("max_open_positions must be at least 1")


@dataclass(frozen=True)
class AppConfig:
    mode: Literal["paper"] = "paper"
    timeframes: tuple[str, ...] = ("4h", "1h", "15m", "5m")
    risk: RiskConfig = RiskConfig()

    def __post_init__(self) -> None:
        if self.mode != "paper":
            raise ValueError("Only paper mode is supported by this foundation")
