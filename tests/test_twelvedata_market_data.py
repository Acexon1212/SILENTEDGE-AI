"""Tests for the read-only Twelve Data FX/metals adapter."""

import json
from datetime import UTC, datetime

import pytest

from silent_edge_ai.twelvedata_market_data import (
    TwelveDataMarketDataError,
    TwelveDataPublicPriceClient,
    parse_twelvedata_price_message,
    twelvedata_subscription,
)


def test_subscription_contains_fx_and_metals_symbols():
    symbols = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")
    payload = twelvedata_subscription(symbols)
    assert payload == {
        "action": "subscribe",
        "params": {"symbols": "EUR/USD,GBP/USD,USD/JPY,XAU/USD,XAG/USD"},
    }


def test_subscription_rejects_index_symbols_until_direct_feed_is_mapped():
    with pytest.raises(ValueError, match="Unsupported"):
        twelvedata_subscription(("US100",))


def test_subscription_rejects_duplicates_and_empty_symbols():
    with pytest.raises(ValueError, match="At least one"):
        twelvedata_subscription(())
    with pytest.raises(ValueError, match="Duplicate"):
        twelvedata_subscription(("EUR/USD", "EUR/USD"))


def test_parse_price_event_as_zero_volume_quote_tick():
    payload = {
        "event": "price",
        "symbol": "EUR/USD",
        "timestamp": 1797000000,
        "price": 1.1725,
        "bid": 1.1724,
        "ask": 1.1726,
    }
    tick = parse_twelvedata_price_message(json.dumps(payload), ("EUR/USD",))[0]
    assert tick.symbol == "EUR/USD"
    assert tick.price == 1.1725
    assert tick.quantity == 0
    assert tick.timestamp == datetime.fromtimestamp(1797000000, tz=UTC)


def test_subscription_acknowledgement_is_not_a_market_tick():
    payload = {
        "event": "subscribe-status",
        "status": "ok",
        "success": [{"symbol": "EUR/USD"}],
        "fails": [],
    }
    assert parse_twelvedata_price_message(json.dumps(payload), ("EUR/USD",)) == []


def test_provider_rejected_subscription_is_reported():
    payload = {
        "event": "subscribe-status",
        "status": "error",
        "fails": ["XAG/USD"],
    }
    with pytest.raises(TwelveDataMarketDataError, match="rejected"):
        parse_twelvedata_price_message(json.dumps(payload), ("XAG/USD",))


def test_unrequested_symbol_is_rejected():
    payload = {
        "event": "price",
        "symbol": "XAU/USD",
        "timestamp": 1797000000,
        "price": 4200,
    }
    with pytest.raises(TwelveDataMarketDataError, match="Unexpected"):
        parse_twelvedata_price_message(json.dumps(payload), ("EUR/USD",))


def test_invalid_prices_are_rejected():
    payload = {
        "event": "price",
        "symbol": "EUR/USD",
        "timestamp": 1797000000,
        "price": 0,
    }
    with pytest.raises(TwelveDataMarketDataError, match="Invalid"):
        parse_twelvedata_price_message(json.dumps(payload), ("EUR/USD",))


def test_api_key_is_required():
    with pytest.raises(ValueError, match="API key"):
        TwelveDataPublicPriceClient("")
