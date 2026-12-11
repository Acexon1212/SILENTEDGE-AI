from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.sessions import SessionConfig, session_context


def test_session_overlap_and_asian_range_are_point_in_time():
    start = datetime(2026, 12, 11, 0, tzinfo=UTC)
    times = [start + timedelta(hours=h) for h in (1, 6, 8, 13)]
    result = session_context(times, [10, 12, 13, 15], [5, 4, 7, 9])
    assert result[0].in_asian_range
    assert result[0].asian_range_high == 10
    assert result[1].asian_range_high == 12
    assert result[1].asian_range_low == 4
    assert not result[2].in_asian_range
    assert result[2].asian_range_high == 12
    assert result[3].london_new_york_overlap


def test_session_uses_timezone_aware_timestamps():
    with pytest.raises(ValueError, match="timezone-aware"):
        session_context([datetime(2026, 1, 1)], [1], [0])


def test_session_rejects_mismatched_data():
    with pytest.raises(ValueError, match="equal lengths"):
        session_context([], [1], [])


def test_session_config_validates_hours():
    with pytest.raises(ValueError, match="between 0 and 23"):
        SessionConfig(asian_range_start=24)


def test_fx_weekend_closure_uses_new_york_clock():
    times = [
        datetime(2026, 12, 12, 15, tzinfo=UTC),
        datetime(2026, 12, 13, 20, tzinfo=UTC),
        datetime(2026, 12, 13, 23, tzinfo=UTC),
        datetime(2026, 12, 11, 23, tzinfo=UTC),
    ]
    result = session_context(times, [1, 1, 1, 1], [0, 0, 0, 0])
    assert [item.market_status for item in result] == ["CLOSED", "CLOSED", "OPEN", "CLOSED"]


def test_london_session_respects_daylight_saving_timezone():
    winter = datetime(2026, 1, 15, 8, 30, tzinfo=UTC)
    summer = datetime(2026, 7, 15, 7, 30, tzinfo=UTC)
    result = session_context([winter, summer], [1, 1], [0, 0])
    assert "LONDON" in result[0].active_sessions
    assert "LONDON" in result[1].active_sessions


def test_fx_weekend_closure_uses_new_york_clock():
    times = [
        datetime(2026, 12, 12, 15, tzinfo=UTC),
        datetime(2026, 12, 13, 20, tzinfo=UTC),
        datetime(2026, 12, 13, 23, tzinfo=UTC),
        datetime(2026, 12, 11, 23, tzinfo=UTC),
    ]
    result = session_context(times, [1, 1, 1, 1], [0, 0, 0, 0])
    assert [item.market_status for item in result] == ["CLOSED", "CLOSED", "OPEN", "CLOSED"]


def test_london_session_respects_daylight_saving_timezone():
    winter = datetime(2026, 1, 15, 8, 30, tzinfo=UTC)
    summer = datetime(2026, 7, 15, 7, 30, tzinfo=UTC)
    result = session_context([winter, summer], [1, 1], [0, 0])
    assert "LONDON" in result[0].active_sessions
    assert "LONDON" in result[1].active_sessions
