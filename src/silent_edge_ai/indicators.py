"""Small, deterministic technical-indicator functions.

All functions preserve input order and return None during warm-up. They do
not sort data, fetch prices, or inspect future candles.
"""

from collections.abc import Sequence
from math import isfinite, sqrt


def _validate_period(period: int) -> None:
    if not isinstance(period, int) or isinstance(period, bool) or period < 1:
        raise ValueError("period must be a positive integer")


def _validate_values(values: Sequence[float], name: str = "values") -> None:
    if any(not isfinite(value) for value in values):
        raise ValueError(f"{name} must contain only finite numbers")


def _validate_ohlc(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]
) -> None:
    if not (len(highs) == len(lows) == len(closes)):
        raise ValueError("highs, lows, and closes must have equal lengths")
    _validate_values(highs, "highs")
    _validate_values(lows, "lows")
    _validate_values(closes, "closes")
    for high, low, close in zip(highs, lows, closes):
        if low < 0 or high < low or not low <= close <= high:
            raise ValueError("each candle must satisfy 0 <= low <= close <= high")


def _sma(values: Sequence[float | None], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    for end in range(period, len(values) + 1):
        window = values[end - period:end]
        if all(value is not None for value in window):
            result[end - 1] = sum(value for value in window if value is not None) / period
    return result


def ema(values: Sequence[float], period: int) -> list[float | None]:
    """Return an EMA series seeded by the first-period simple average."""
    _validate_period(period)
    _validate_values(values)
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
    _validate_values(values)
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
        return 100 - (100 / (1 + gain / loss))

    result.append(calculate(avg_gain, avg_loss))
    for index in range(period, len(gains)):
        avg_gain = ((avg_gain * (period - 1)) + gains[index]) / period
        avg_loss = ((avg_loss * (period - 1)) + losses[index]) / period
        result.append(calculate(avg_gain, avg_loss))
    return result


def bollinger_bands(
    values: Sequence[float], period: int = 20, deviations: float = 2.0
) -> list[tuple[float, float, float] | None]:
    """Return (lower, middle, upper) using population standard deviation."""
    _validate_period(period)
    _validate_values(values)
    if not isfinite(deviations) or deviations < 0:
        raise ValueError("deviations must be finite and non-negative")
    result: list[tuple[float, float, float] | None] = [None] * len(values)
    for end in range(period, len(values) + 1):
        window = values[end - period:end]
        mean = sum(window) / period
        variance = sum((value - mean) ** 2 for value in window) / period
        width = deviations * sqrt(variance)
        result[end - 1] = (mean - width, mean, mean + width)
    return result


def macd(
    values: Sequence[float], fast_period: int = 12,
    slow_period: int = 26, signal_period: int = 9,
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Return MACD line, signal line, and histogram."""
    _validate_period(fast_period)
    _validate_period(slow_period)
    _validate_period(signal_period)
    if fast_period >= slow_period:
        raise ValueError("fast_period must be less than slow_period")
    _validate_values(values)
    fast = ema(values, fast_period)
    slow = ema(values, slow_period)
    line = [
        (a - b) if a is not None and b is not None else None
        for a, b in zip(fast, slow)
    ]
    valid_line = [value for value in line if value is not None]
    signal_valid = ema(valid_line, signal_period)
    signal: list[float | None] = [None] * len(line)
    offset = len(line) - len(valid_line)
    signal[offset:] = signal_valid
    histogram = [
        (a - b) if a is not None and b is not None else None
        for a, b in zip(line, signal)
    ]
    return line, signal, histogram


def stochastic_rsi(
    values: Sequence[float], period: int = 14,
    k_period: int = 3, d_period: int = 3,
) -> tuple[list[float | None], list[float | None]]:
    """Return smoothed %K and %D, scaled from 0 to 100."""
    _validate_period(period)
    _validate_period(k_period)
    _validate_period(d_period)
    rsi_values = rsi(values, period)
    raw: list[float | None] = [None] * len(values)
    for end in range(period, len(values) + 1):
        window = rsi_values[end - period:end]
        if all(value is not None for value in window):
            numeric = [value for value in window if value is not None]
            low, high = min(numeric), max(numeric)
            raw[end - 1] = 50.0 if high == low else (
                (numeric[-1] - low) / (high - low) * 100
            )
    k = _sma(raw, k_period)
    d = _sma(k, d_period)
    return k, d


def rate_of_change(values: Sequence[float], period: int = 12) -> list[float | None]:
    """Return percentage rate of change; zero base values are unavailable."""
    _validate_period(period)
    _validate_values(values)
    result: list[float | None] = [None] * len(values)
    for index in range(period, len(values)):
        base = values[index - period]
        if base != 0:
            result[index] = (values[index] - base) / abs(base) * 100
    return result


def true_range(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]
) -> list[float]:
    """Return true range, using high-low for the first candle."""
    _validate_ohlc(highs, lows, closes)
    result: list[float] = []
    for index, (high, low) in enumerate(zip(highs, lows)):
        if index == 0:
            result.append(high - low)
        else:
            previous_close = closes[index - 1]
            result.append(max(
                high - low, abs(high - previous_close), abs(low - previous_close)
            ))
    return result


def atr(
    highs: Sequence[float], lows: Sequence[float],
    closes: Sequence[float], period: int = 14,
) -> list[float | None]:
    """Return Wilder ATR, seeded by the first period true ranges."""
    _validate_period(period)
    ranges = true_range(highs, lows, closes)
    if len(ranges) < period:
        return [None] * len(ranges)
    result: list[float | None] = [None] * (period - 1)
    current = sum(ranges[:period]) / period
    result.append(current)
    for value in ranges[period:]:
        current = ((current * (period - 1)) + value) / period
        result.append(current)
    return result


def average_range(
    highs: Sequence[float], lows: Sequence[float], period: int = 14
) -> list[float | None]:
    """Return the simple moving average of candle high-low ranges."""
    _validate_period(period)
    if len(highs) != len(lows):
        raise ValueError("highs and lows must have equal lengths")
    _validate_values(highs, "highs")
    _validate_values(lows, "lows")
    if any(low < 0 or high < low for high, low in zip(highs, lows)):
        raise ValueError("each range must satisfy 0 <= low <= high")
    return _sma([high - low for high, low in zip(highs, lows)], period)


def relative_volume(
    volumes: Sequence[float], period: int = 20,
) -> list[float | None]:
    """Return current volume divided by the preceding-period average volume.

    The current candle is excluded from its baseline to avoid self-influence.
    A zero baseline produces None rather than an infinite ratio.
    """
    _validate_period(period)
    _validate_values(volumes, "volumes")
    if any(value < 0 for value in volumes):
        raise ValueError("volumes cannot be negative")
    result: list[float | None] = [None] * len(volumes)
    for index in range(period, len(volumes)):
        baseline = sum(volumes[index - period:index]) / period
        if baseline > 0:
            result[index] = volumes[index] / baseline
    return result


def volume_spikes(
    volumes: Sequence[float], period: int = 20, multiplier: float = 2.0,
) -> list[bool | None]:
    """Flag volume above multiplier times the preceding-period average."""
    if not isfinite(multiplier) or multiplier <= 0:
        raise ValueError("multiplier must be finite and positive")
    ratios = relative_volume(volumes, period)
    return [None if ratio is None else ratio >= multiplier for ratio in ratios]


def session_vwap(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
    volumes: Sequence[float], session_keys: Sequence[object],
) -> list[float | None]:
    """Return cumulative typical-price VWAP, resetting when session key changes.

    Callers must supply explicit session keys (for example, UTC date or a
    provider-defined exchange session). No market session is assumed here.
    """
    _validate_ohlc(highs, lows, closes)
    if not (len(highs) == len(volumes) == len(session_keys)):
        raise ValueError("OHLC, volumes, and session_keys must have equal lengths")
    _validate_values(volumes, "volumes")
    if any(volume < 0 for volume in volumes):
        raise ValueError("volumes cannot be negative")
    result: list[float | None] = []
    key = object()
    total_pv = total_volume = 0.0
    for high, low, close, volume, current_key in zip(
        highs, lows, closes, volumes, session_keys
    ):
        if current_key != key:
            key = current_key
            total_pv = total_volume = 0.0
        if volume > 0:
            typical = (high + low + close) / 3
            total_pv += typical * volume
            total_volume += volume
        result.append(total_pv / total_volume if total_volume > 0 else None)
    return result
