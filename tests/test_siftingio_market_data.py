import json
from datetime import UTC, datetime
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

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



def test_historical_request_uses_latest_first_order_and_returns_chronological(monkeypatch):
    import silent_edge_ai.siftingio_market_data as market_data

    captured = {}

    class Response:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return json.dumps({
                "data": [
                    {"t": 1797000300000, "o": 2, "h": 3, "l": 1, "c": 2.5, "v": 4},
                    {"t": 1797000000000, "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 3},
                ],
                "meta": {},
            }).encode()

    def fake_urlopen(request, timeout):
        captured["params"] = parse_qs(urlparse(request.full_url).query)
        return Response()

    monkeypatch.setattr(market_data, "urlopen", fake_urlopen)
    monkeypatch.setattr(market_data.time, "sleep", lambda _seconds: None)
    client = SiftingIOClient(api_key="test", request_interval=0)
    candles = client.historical_candles(
        "EUR/USD", "5m",
        start=datetime(2026, 1, 1, tzinfo=UTC),
        end=datetime(2026, 1, 2, tzinfo=UTC),
        limit=2,
        max_pages=1,
    )
    assert captured["params"]["order"] == ["desc"]
    assert candles[0].timestamp < candles[1].timestamp



def test_minute_aggregation_builds_only_complete_aligned_five_minute_bars():
    start = 1_798_000_000
    start -= start % 300
    minutes = [candle(start + i * 60, 10 + i) for i in range(10)]
    result = SiftingIOClient.aggregate_minutes(minutes, 300)
    assert len(result) == 2
    assert result[0].timestamp == datetime.fromtimestamp(start, UTC)
    assert result[0].open == 10
    assert result[0].close == 14.5
    assert result[0].high == 15
    assert result[0].low == 9
    assert result[0].volume == 10


def test_minute_aggregation_does_not_fill_missing_minute():
    start = 1_798_000_000
    start -= start % 300
    minutes = [candle(start + i * 60) for i in (0, 1, 3, 4)]
    assert SiftingIOClient.aggregate_minutes(minutes, 300) == []



def test_historical_request_retries_temporary_server_errors(monkeypatch):
    import silent_edge_ai.siftingio_market_data as market_data

    attempts = {"count": 0}

    class Response:
        def __init__(self):
            self.headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return json.dumps({"data": [], "meta": {}}).encode()

    def flaky_urlopen(_request, timeout):
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise HTTPError("https://api.sifting.io/test", 503, "Unavailable",
                            {"Retry-After": "0"}, None)
        return Response()

    monkeypatch.setattr(market_data, "urlopen", flaky_urlopen)
    monkeypatch.setattr(market_data.time, "sleep", lambda _seconds: None)
    client = SiftingIOClient(api_key="test", request_interval=0, rate_limit_retries=2)
    assert client._get("/test", {}) == {"data": [], "meta": {}}
    assert attempts["count"] == 3
