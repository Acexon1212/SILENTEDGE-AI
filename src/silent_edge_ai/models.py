"""Core market data models with input validation."""

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite


@dataclass(frozen=True)
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        if self.timestamp.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        if not all(isfinite(value) for value in (
            self.open, self.high, self.low, self.close, self.volume
        )):
            raise ValueError("OHLCV values must be finite")
        if min(self.open, self.high, self.low, self.close, self.volume) < 0:
            raise ValueError("OHLCV values cannot be negative")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be the greatest candle price")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("low must be the smallest candle price")

    @classmethod
    def from_epoch(cls, timestamp: float, **ohlcv: float) -> "Candle":
        dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        return cls(timestamp=dt, **ohlcv)
