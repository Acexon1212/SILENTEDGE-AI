"""Timezone-aware FX market and global-session context.

FX hours use the conventional Sunday 17:00 to Friday 17:00 America/New_York
schedule. Broker-specific holidays and maintenance breaks are not inferred.
Session labels use IANA time zones so DST transitions are respected.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

SYDNEY = ZoneInfo("Australia/Sydney")
TOKYO = ZoneInfo("Asia/Tokyo")
LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class SessionConfig:
    asian_range_start: int = 0
    asian_range_end: int = 7

    def __post_init__(self) -> None:
        if not 0 <= self.asian_range_start <= 23 or not 0 <= self.asian_range_end <= 23:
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
    market_status: str = "OPEN"
    market_status_reason: str = "FX weekday trading window"
    market_timezone: str = "America/New_York"


def _in_local_session(ts: datetime, zone: ZoneInfo, start: time, end: time) -> bool:
    local = ts.astimezone(zone)
    current = local.timetz().replace(tzinfo=None)
    return start <= current < end


def _fx_market_status(ts: datetime) -> tuple[str, str]:
    local = ts.astimezone(NEW_YORK)
    weekday = local.weekday()  # Monday=0, Sunday=6
    clock = local.timetz().replace(tzinfo=None)
    close_time = time(17, 0)
    if weekday == 5 or weekday == 6 and clock < close_time:
        return "CLOSED", "Weekend closure; conventional FX reopen is Sunday 17:00 New York"
    if weekday == 4 and clock >= close_time:
        return "CLOSED", "Weekend closure; conventional FX reopen is Sunday 17:00 New York"
    if weekday == 6 and clock >= close_time:
        return "OPEN", "Conventional FX weekly reopen has passed"
    return "OPEN", "Conventional Sunday-to-Friday FX trading window"


def session_context(
    timestamps: list[datetime],
    highs: list[float],
    lows: list[float],
    *,
    config: SessionConfig | None = None,
) -> list[SessionContext]:
    """Return point-in-time session context using timezone-aware timestamps."""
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
        active = tuple(name for name, zone, start, end in (
            ("SYDNEY", SYDNEY, time(7), time(16)),
            ("TOKYO", TOKYO, time(9), time(18)),
            ("LONDON", LONDON, time(8), time(17)),
            ("NEW_YORK", NEW_YORK, time(8), time(17)),
        ) if _in_local_session(utc_ts, zone, start, end))
        hour = utc_ts.hour
        in_asia = (
            policy.asian_range_start <= hour < policy.asian_range_end
            if policy.asian_range_start < policy.asian_range_end
            else hour >= policy.asian_range_start or hour < policy.asian_range_end
        )
        day = utc_ts.date()
        if in_asia:
            previous = daily_asian.get(day)
            daily_asian[day] = (
                max(high, previous[0]) if previous else high,
                min(low, previous[1]) if previous else low,
            )
        range_value = daily_asian.get(day)
        status, reason = _fx_market_status(utc_ts)
        result.append(SessionContext(
            active_sessions=active,
            london_new_york_overlap="LONDON" in active and "NEW_YORK" in active,
            asian_range_high=range_value[0] if range_value else None,
            asian_range_low=range_value[1] if range_value else None,
            in_asian_range=in_asia,
            market_status=status,
            market_status_reason=reason,
        ))
    return result
