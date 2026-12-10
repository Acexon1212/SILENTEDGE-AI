"""UTC-based market-session context helpers.

Windows are configurable research conventions, not exchange calendars. London
and New York daylight-saving changes must be supplied by a calendar-aware
provider before treating these fixed UTC windows as exact local opens.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time


@dataclass(frozen=True)
class SessionConfig:
    sydney_start: int = 21
    sydney_end: int = 6
    tokyo_start: int = 0
    tokyo_end: int = 9
    london_start: int = 7
    london_end: int = 16
    new_york_start: int = 12
    new_york_end: int = 21
    asian_range_start: int = 0
    asian_range_end: int = 7

    def __post_init__(self) -> None:
        values = (
            self.sydney_start, self.sydney_end, self.tokyo_start,
            self.tokyo_end, self.london_start, self.london_end,
            self.new_york_start, self.new_york_end,
            self.asian_range_start, self.asian_range_end,
        )
        if any(not 0 <= value <= 23 for value in values):
            raise ValueError("session hours must be between 0 and 23")
        if self.asian_range_start == self.asian_range_end:
            raise ValueError("Asian range must have a non-zero duration")


@dataclass(frozen=True)
class SessionContext:
    active_sessions: tuple[str, ...]
    london_new_york_overlap: bool
    asian_range_high: float | None
    asian_range_low: float | None
    in_asian_range: bool


def _in_window(hour: int, start: int, end: int) -> bool:
    return start <= hour < end if start < end else hour >= start or hour < end


def session_context(
    timestamps: list[datetime],
    highs: list[float],
    lows: list[float],
    *,
    config: SessionConfig | None = None,
) -> list[SessionContext]:
    """Return point-in-time session context without using future candles."""
    if not (len(timestamps) == len(highs) == len(lows)):
        raise ValueError("timestamps, highs, and lows must have equal lengths")
    if any(ts.tzinfo is None for ts in timestamps):
        raise ValueError("timestamps must be timezone-aware")
    if any(high < low for high, low in zip(highs, lows)):
        raise ValueError("each high must be greater than or equal to low")
    policy = config or SessionConfig()
    result: list[SessionContext] = []
    daily_asian: dict[date, tuple[float, float]] = {}
    for ts, high, low in zip(timestamps, highs, lows):
        utc_ts = ts.astimezone(UTC)
        hour = utc_ts.hour
        active = tuple(
            name for name, start, end in (
                ("SYDNEY", policy.sydney_start, policy.sydney_end),
                ("TOKYO", policy.tokyo_start, policy.tokyo_end),
                ("LONDON", policy.london_start, policy.london_end),
                ("NEW_YORK", policy.new_york_start, policy.new_york_end),
            ) if _in_window(hour, start, end)
        )
        in_asia = _in_window(hour, policy.asian_range_start, policy.asian_range_end)
        day = utc_ts.date()
        if in_asia:
            previous = daily_asian.get(day)
            daily_asian[day] = (
                max(high, previous[0]) if previous else high,
                min(low, previous[1]) if previous else low,
            )
        range_value = daily_asian.get(day)
        result.append(SessionContext(
            active_sessions=active,
            london_new_york_overlap=(
                "LONDON" in active and "NEW_YORK" in active
            ),
            asian_range_high=range_value[0] if range_value else None,
            asian_range_low=range_value[1] if range_value else None,
            in_asian_range=in_asia,
        ))
    return result
