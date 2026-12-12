from datetime import UTC, datetime

import pytest

from silent_edge_ai.live_market import TradeTick
from silent_edge_ai.volume_profile import TradeVolumeProfile


def trade(price, quantity, side, trade_id, minute=0):
    return TradeTick(
        "BTC/USDT",
        datetime(2026, 12, 12, 10, minute, tzinfo=UTC),
        price,
        quantity,
        trade_id,
        side,
    )


def test_profile_aggregates_observed_base_volume_and_taker_sides():
    profile = TradeVolumeProfile()
    for item in (
        trade(100, 1.0, "buy", "1"),
        trade(100.5, 3.0, "sell", "2"),
        trade(102, 2.0, "buy", "3"),
    ):
        assert profile.add(item)

    result = profile.snapshot("BTC/USDT", bins=2)

    assert result["status"] == "READY"
    assert result["source"] == "OKX_PUBLIC_TRADES"
    assert result["trade_count"] == 3
    assert result["total_volume"] == 6.0
    assert result["buy_volume"] == 3.0
    assert result["sell_volume"] == 3.0
    assert result["unclassified_volume"] == 0.0
    assert result["poc"] == 100.5
    assert result["poc_volume"] == 4.0
    assert result["val"] == 100.0
    assert result["vah"] == 102.0
    assert result["volume_unit"] == "base_asset"


def test_profile_keeps_unclassified_volume_separate():
    profile = TradeVolumeProfile()
    profile.add(trade(100, 0.25, None, "1"))
    result = profile.snapshot("BTC/USDT")

    assert result["buy_volume"] == 0
    assert result["sell_volume"] == 0
    assert result["unclassified_volume"] == 0.25


def test_profile_deduplicates_ids_and_rejects_late_ticks():
    profile = TradeVolumeProfile()
    assert profile.add(trade(100, 1, "buy", "one", 1))
    assert not profile.add(trade(100, 5, "buy", "one", 2))
    assert not profile.add(trade(99, 5, "sell", "late", 0))
    assert profile.snapshot("BTC/USDT")["total_volume"] == 1


def test_profile_bounds_memory_and_recent_trade_window():
    profile = TradeVolumeProfile(max_trades=3, deduplication_limit=6)
    for i in range(5):
        profile.add(trade(100 + i, 1, "buy", str(i), i))
    all_rows = profile.snapshot("BTC/USDT", bins=5)
    recent = profile.snapshot("BTC/USDT", bins=5, limit=2)

    assert all_rows["trade_count"] == 3
    assert all_rows["window_start"].endswith("10:02:00+00:00")
    assert recent["trade_count"] == 2
    assert recent["window_start"].endswith("10:03:00+00:00")


def test_profile_session_is_filtered_by_utc_date():
    profile = TradeVolumeProfile()
    profile.add(trade(100, 1, "buy", "one"))
    profile.add(TradeTick(
        "BTC/USDT", datetime(2026, 12, 13, 0, 1, tzinfo=UTC),
        101, 2, "two", "sell",
    ))
    result = profile.snapshot(
        "BTC/USDT", session_date=datetime(2026, 12, 12, tzinfo=UTC).date()
    )
    assert result["trade_count"] == 1
    assert result["total_volume"] == 1


def test_empty_profile_reports_collecting_not_zero_value_levels():
    result = TradeVolumeProfile().snapshot("BTC/USDT")
    assert result["status"] == "COLLECTING"
    assert result["poc"] is None
    assert result["rows"] == []


@pytest.mark.parametrize("kwargs", [
    {"bins": 0}, {"bins": 201}, {"limit": 0}, {"value_area_percent": 0},
])
def test_profile_rejects_invalid_configuration(kwargs):
    with pytest.raises(ValueError):
        TradeVolumeProfile().snapshot("BTC/USDT", **kwargs)
