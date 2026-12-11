from datetime import UTC, datetime

from scripts.fetch_bitfinex_btcusd_history import aggregate_4h, to_epoch_ms


def test_aggregate_4h_uses_complete_utc_groups_only():
    start = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp())
    rows = [
        [start, 100, 105, 99, 103, 2],
        [start + 3600, 103, 108, 102, 107, 3],
        [start + 7200, 107, 109, 104, 105, 4],
        [start + 10800, 105, 110, 104, 109, 5],
        [start + 14400, 109, 111, 108, 110, 6],
        [start + 21600, 110, 112, 109, 111, 7],
        [start + 25200, 111, 113, 110, 112, 8],
    ]

    result = aggregate_4h(rows)

    assert result == [[start, 100, 110, 99, 109, 14]]


def test_to_epoch_ms_uses_utc_midnight():
    assert to_epoch_ms("2026-01-01") == 1767225600000
