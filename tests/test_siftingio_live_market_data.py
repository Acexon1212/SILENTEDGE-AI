import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.live_market import TradeTick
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


def test_stream_candles_emits_closed_hourly_and_complete_four_hour_bars():
    from silent_edge_ai.siftingio_live_market_data import SiftingIOLiveClient

    start = datetime(2026, 1, 1, 0, tzinfo=UTC)

    class FixtureClient(SiftingIOLiveClient):
        async def stream_ticks(self):
            for hour in range(9):
                yield TradeTick(
                    "EUR/USD", start + timedelta(hours=hour), 1.0 + hour, 0.0
                )

    async def collect():
        client = FixtureClient(api_key="test")
        return [item async for item in client.stream_candles()]

    updates = asyncio.run(collect())
    closed_hours = [
        item for item in updates if item.interval_minutes == 60 and item.closed
    ]
    closed_four_hours = [
        item for item in updates if item.interval_minutes == 240 and item.closed
    ]
    # First hourly bar is conservatively discarded because it may predate connect.
    assert [item.candle.timestamp for item in closed_hours] == [
        start + timedelta(hours=i) for i in range(1, 8)
    ]
    assert len(closed_four_hours) == 1
    assert closed_four_hours[0].candle.timestamp == start + timedelta(hours=4)
    assert closed_four_hours[0].candle.open == 5.0
    assert closed_four_hours[0].candle.close == 8.0



def test_commodity_spot_frame_uses_documented_symbol_subscription():
    tick = parse_siftingio_tick(
        '{"f":"tick","class":"spot","s":"XAGUSD","b":30.1,"a":30.3,"t":1797000000000}'
    )
    assert tick is not None
    assert tick.symbol == "XAG/USD"
    assert tick.price == pytest.approx(30.2)
