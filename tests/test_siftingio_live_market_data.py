from datetime import UTC, datetime

import pytest

from silent_edge_ai.siftingio_live_market_data import (
    SiftingIOLiveClient,
    SiftingIOLiveError,
    parse_siftingio_tick,
    siftingio_subscriptions,
)


def test_subscriptions_cover_five_symbols_in_two_products():
    subscriptions = siftingio_subscriptions()
    assert subscriptions == (
        {"op": "subscribe", "product": "fx", "symbols": ["EURUSD", "GBPUSD", "USDJPY"]},
        {"op": "subscribe", "product": "com", "symbols": ["XAUUSD", "XAGUSD"]},
    )
    assert sum(len(item["symbols"]) for item in subscriptions) == 5


def test_quote_frame_becomes_midpoint_tick_with_zero_volume():
    tick = parse_siftingio_tick(
        '{"f":"tick","class":"fx","s":"EURUSD","b":1.1,"a":1.2,"t":1797000000000}'
    )
    assert tick is not None
    assert tick.symbol == "EUR/USD"
    assert tick.price == pytest.approx(1.15)
    assert tick.quantity == 0
    assert tick.timestamp == datetime.fromtimestamp(1797000000, UTC)


def test_commodity_frame_maps_correctly():
    tick = parse_siftingio_tick(
        b'{"f":"tick","class":"com","s":"XAUUSD","b":2000,"a":2002,"t":1797000000000}'
    )
    assert tick is not None
    assert tick.symbol == "XAU/USD"
    assert tick.price == 2001


def test_non_tick_control_frames_are_ignored():
    assert parse_siftingio_tick('{"f":"ack","op":"subscribe"}') is None
    assert parse_siftingio_tick('{"f":"pong"}') is None


def test_bad_product_symbol_and_invalid_quotes_are_rejected():
    with pytest.raises(SiftingIOLiveError, match="Unexpected"):
        parse_siftingio_tick(
            '{"f":"tick","class":"fx","s":"XAUUSD","b":1,"a":2,"t":1797000000000}'
        )
    with pytest.raises(SiftingIOLiveError, match="Invalid"):
        parse_siftingio_tick(
            '{"f":"tick","class":"fx","s":"EURUSD","b":1.2,"a":1.1,"t":1797000000000}'
        )


def test_api_key_is_required(monkeypatch):
    monkeypatch.delenv("SIFTINGIO_API_KEY", raising=False)
    with pytest.raises(SiftingIOLiveError, match="not configured"):
        SiftingIOLiveClient()
