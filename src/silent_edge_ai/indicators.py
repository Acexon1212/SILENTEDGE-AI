"""Small, deterministic technical-indicator functions."""

from collections.abc import Sequence
from math import sqrt


def _validate_period(period: int) -> None:
    if not isinstance(period, int) or period < 1:
        raise ValueError("period must be a positive integer")


def ema(values: Sequence[float], period: int) -> list[float | None]:
    """Return an EMA series; values before the seed window are None."""
    _validate_period(period)
    if len(values) < period:
        return [None] * len(values)
    result: list[float | None] = [None] * (period - 1)
    seed = sum(values[:period]) / period
    result.append(seed)
    alpha = 2 / (period + 1)
    current = seed
    for value in values[period:]:
        current = alpha * value + (1 - alpha) * current
        result.append(current)
    return result


def rsi(values: Sequence[float], period: int = 14) -> list[float | None]:
    """Wilder RSI. The first value appears after period price changes."""
    _validate_period(period)
    if len(values) <= period:
        return [None] * len(values)
    gains = [max(values[i] - values[i - 1], 0.0) for i in range(1, len(values))]
    losses = [max(values[i - 1] - values[i], 0.0) for i in range(1, len(values))]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    result: list[float | None] = [None] * period

    def calculate(gain: float, loss: float) -> float:
        if loss == 0:
            return 100.0 if gain > 0 else 50.0
        if gain == 0:
            return 0.0
        rs = gain / loss
        return 100 - (100 / (1 + rs))

    result.append(calculate(avg_gain, avg_loss))
    for index in range(period, len(gains)):
        avg_gain = ((avg_gain * (period - 1)) + gains[index]) / period
        avg_loss = ((avg_loss * (period - 1)) + losses[index]) / period
        result.append(calculate(avg_gain, avg_loss))
    return result


def bollinger_bands(
    values: Sequence[float], period: int = 20, deviations: float = 2.0
) -> list[tuple[float, float, float] | None]:
    """Return (lower, middle, upper) population-standard-deviation bands."""
    _validate_period(period)
    if deviations < 0:
        raise ValueError("deviations cannot be negative")
    result: list[tuple[float, float, float] | None] = [None] * len(values)
    for end in range(period, len(values) + 1):
        window = values[end - period:end]
        mean = sum(window) / period
        variance = sum((value - mean) ** 2 for value in window) / period
        width = deviations * sqrt(variance)
        result[end - 1] = (mean - width, mean, mean + width)
    return result
