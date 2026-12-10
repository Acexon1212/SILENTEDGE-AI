"""Connect validated candles to deterministic indicator calculations.

This module describes market conditions only. It does not create trade signals
or submit orders.
"""

from __future__ import annotations

import itertools
from dataclasses import asdict, dataclass
from datetime import datetime

from silent_edge_ai.indicators import bollinger_bands, ema, rsi
from silent_edge_ai.models import Candle


@dataclass(frozen=True)
class IndicatorSnapshot:
    timestamp: datetime
    close: float
    ema_20: float | None
    ema_50: float | None
    ema_200: float | None
    rsi_14: float | None
    bollinger_lower: float | None
    bollinger_middle: float | None
    bollinger_upper: float | None
    trend: str
    ready: bool

    def to_dict(self) -> dict[str, object]:
        """Return a JSON-friendly representation."""
        result = asdict(self)
        result["timestamp"] = self.timestamp.isoformat()
        return result


def analyze_candles(candles: list[Candle]) -> IndicatorSnapshot:
    """Calculate the latest EMA/RSI/Bollinger values from closed candles.

    At least 200 candles are required for the full EMA trend context. When
    history is insufficient, missing values remain None and trend is
    explicitly marked as INSUFFICIENT_DATA.
    """
    if not candles:
        raise ValueError("At least one closed candle is required")

    timestamps = [candle.timestamp for candle in candles]
    if any(current <= previous for previous, current in itertools.pairwise(timestamps)):
        raise ValueError("Candles must be ordered by strictly increasing timestamps")

    closes = [candle.close for candle in candles]
    ema20 = ema(closes, 20)[-1]
    ema50 = ema(closes, 50)[-1]
    ema200 = ema(closes, 200)[-1]
    rsi14 = rsi(closes, 14)[-1]
    bands = bollinger_bands(closes, 20)[-1]

    ready = ema20 is not None and ema50 is not None and ema200 is not None
    if not ready:
        trend = "INSUFFICIENT_DATA"
    elif ema20 > ema50 > ema200:
        trend = "BULLISH_ALIGNMENT"
    elif ema20 < ema50 < ema200:
        trend = "BEARISH_ALIGNMENT"
    else:
        trend = "MIXED"

    lower, middle, upper = bands if bands is not None else (None, None, None)
    return IndicatorSnapshot(
        timestamp=candles[-1].timestamp,
        close=closes[-1],
        ema_20=ema20,
        ema_50=ema50,
        ema_200=ema200,
        rsi_14=rsi14,
        bollinger_lower=lower,
        bollinger_middle=middle,
        bollinger_upper=upper,
        trend=trend,
        ready=ready,
    )
