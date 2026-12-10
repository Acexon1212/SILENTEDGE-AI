"""Position-sizing and paper-account risk guardrails."""

from dataclasses import dataclass


@dataclass(frozen=True)
class RiskDecision:
    allowed: bool
    quantity: float
    risk_amount: float
    reason: str


def calculate_position_size(
    equity: float,
    entry_price: float,
    stop_price: float,
    risk_fraction: float = 0.01,
) -> RiskDecision:
    """Calculate quantity from equity risk and entry-to-stop distance."""
    if equity <= 0 or entry_price <= 0 or stop_price <= 0:
        return RiskDecision(False, 0.0, 0.0, "Equity and prices must be positive")
    if entry_price == stop_price:
        return RiskDecision(False, 0.0, 0.0, "Stop distance cannot be zero")
    if not 0 < risk_fraction <= 0.01:
        return RiskDecision(False, 0.0, 0.0, "Risk fraction must be in (0, 0.01]")
    risk_amount = equity * risk_fraction
    quantity = risk_amount / abs(entry_price - stop_price)
    return RiskDecision(True, quantity, risk_amount, "Within configured risk limit")


def daily_drawdown_exceeded(
    start_of_day_equity: float, current_equity: float, limit_fraction: float = 0.02
) -> bool:
    if start_of_day_equity <= 0:
        raise ValueError("start_of_day_equity must be positive")
    if not 0 < limit_fraction <= 1:
        raise ValueError("limit_fraction must be in (0, 1]")
    return (start_of_day_equity - current_equity) / start_of_day_equity >= limit_fraction
