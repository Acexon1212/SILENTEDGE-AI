from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.models import Candle
from silent_edge_ai.siftingio_market_data import SiftingIOClient, SiftingIOMarketDataError


def candle(stamp, price=1.0):
    return Candle(timestamp=datetime.fromtimestamp(stamp, UTC), open=price,
                  high=price + 1, low=price - 1, close=price + .5, volume=2)


def test_symbol_mapping_and_unknown_rejection():
    assert SiftingIOClient.provider_symbol("EUR/USD") == ("forex", "EURUSD")
    assert SiftingIOClient.provider_symbol("XAU/USD") == ("commodities", "XAUUSD")
    with pytest.raises(ValueError):
        SiftingIOClient.provider_symbol("SPX")


def test_key_required(monkeypatch):
    monkeypatch.delenv("SIFTINGIO_API_KEY", raising=False)
    with pytest.raises(SiftingIOMarketDataError, match="not configured"):
        SiftingIOClient()


def test_four_hour_aggregation_requires_four_consecutive_aligned_hours():
    start = 1_798_000_000
    start -= start % 14400
    hourly = [candle(start + i * 3600, 10 + i) for i in range(4)]
    result = SiftingIOClient.derive_four_hour(hourly)
    assert len(result) == 1
    assert result[0].open == 10
    assert result[0].close == 13.5
    assert result[0].high == 14
    assert result[0].low == 9
    assert result[0].volume == 8
    assert SiftingIOClient.derive_four_hour(hourly[:3]) == []


def test_four_hour_aggregation_rejects_missing_middle_hour():
    start = 1_798_000_000
    start -= start % 14400
    hourly = [candle(start + i * 3600) for i in (0, 1, 3)]
    assert SiftingIOClient.derive_four_hour(hourly) == []
