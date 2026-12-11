"""Tests for BiQuote public quote and OHLC normalization."""
from datetime import UTC, datetime

import pytest

from silent_edge_ai.biquote_market_data import BiQuoteMarketDataError, BiQuotePublicClient


class StubClient(BiQuotePublicClient):
    def __init__(self, payload):
        super().__init__(base_url="https://example.test")
        self.payload = payload
        self.last_request = None
    def _get_json(self, path, params=None):
        self.last_request = (path, params)
        return self.payload

def test_latest_tick_preserves_bid_ask_freshness_and_source():
    client = StubClient({"timestamp": "2026-12-11T10:00:00Z", "bid": 1.1, "ask": 1.2,
        "mid": 1.15, "spread": 0.1, "source": "Broker feed", "marketState": "open",
        "stale": False, "quoteAgeSeconds": 1})
    tick = client.latest_tick("EUR/USD")
    assert tick.symbol == "EUR/USD" and tick.mid == 1.15
    assert tick.timestamp == datetime(2026, 12, 11, 10, tzinfo=UTC)
    assert tick.stale is False and client.last_request[0] == "/api/EURUSD"

def test_latest_tick_rejects_invalid_or_crossed_quote():
    client = StubClient({"timestamp": "2026-12-11T10:00:00Z", "bid": 1.2, "ask": 1.1,
        "mid": 1.15, "quoteAgeSeconds": 0})
    with pytest.raises(BiQuoteMarketDataError, match="Invalid"):
        client.latest_tick("EUR/USD")

def test_ohlc_maps_closed_bar_without_fabricating_volume():
    client = StubClient({"symbol": "XAUUSD", "interval": "5m", "bars": [{
        "openTime": "2026-12-11T10:00:00Z", "open": 4200, "high": 4210, "low": 4190,
        "close": 4205, "volume": 0, "tickVolume": 37, "isOpen": False}]})
    bars = client.candles("XAU/USD", "5m", 10)
    assert len(bars) == 1 and bars[0].candle.close == 4205
    assert bars[0].candle.volume == 0 and bars[0].tick_volume == 37
    assert bars[0].is_open is False

def test_symbol_interval_and_limit_validation():
    client = StubClient({})
    with pytest.raises(ValueError, match="Unsupported"):
        client.latest_tick("EUR/GBP")
    with pytest.raises(ValueError, match="Unsupported"):
        client.candles("EUR/USD", "2m")
    with pytest.raises(ValueError, match="between"):
        client.candles("EUR/USD", "5m", 1001)

def test_ohlc_rejects_mismatched_symbol_response():
    client = StubClient({"symbol": "GBPUSD", "interval": "5m", "bars": []})
    with pytest.raises(BiQuoteMarketDataError, match="Invalid"):
        client.candles("EUR/USD", "5m")
