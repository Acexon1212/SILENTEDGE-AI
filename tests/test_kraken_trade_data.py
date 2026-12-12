import json
from datetime import UTC, datetime

import pytest

from silent_edge_ai.kraken_trade_data import (
    KrakenTradeDataError,
    kraken_trade_subscription,
    parse_kraken_trade_message,
    KrakenPublicTradesClient,
)


def test_subscription_is_public_trade_channel_for_supported_symbols():
    result = kraken_trade_subscription(("BTC/USD", "ETH/USD"))
    assert result == {
        "method": "subscribe",
        "params": {"channel": "trade", "symbol": ["BTC/USD", "ETH/USD"], "snapshot": True},
    }


def test_subscription_rejects_empty_duplicate_and_unsupported_symbols():
    with pytest.raises(ValueError, match="Unique symbols"):
        kraken_trade_subscription(())
    with pytest.raises(ValueError, match="Unique symbols"):
        kraken_trade_subscription(("BTC/USD", "BTC/USD"))
    with pytest.raises(ValueError, match="Unsupported"):
        kraken_trade_subscription(("BTC/USDT",))


def test_parser_normalizes_trade_price_quantity_side_and_utc_timestamp():
    payload = {
        "channel": "trade",
        "type": "update",
        "data": [{
            "symbol": "BTC/USD",
            "side": "sell",
            "price": 90000.5,
            "qty": 0.012,
            "trade_id": 123456,
            "timestamp": "2026-12-12T10:15:30.123456Z",
        }],
    }
    tick = parse_kraken_trade_message(json.dumps(payload))[0]
    assert tick.symbol == "BTC/USD"
    assert tick.price == 90000.5
    assert tick.quantity == 0.012
    assert tick.aggressor_side == "sell"
    assert tick.trade_id == "123456"
    assert tick.timestamp == datetime(2026, 12, 12, 10, 15, 30, 123456, tzinfo=UTC)


def test_parser_handles_snapshot_batches_and_ignores_other_channels():
    payload = {
        "channel": "trade",
        "type": "snapshot",
        "data": [{
            "symbol": "ETH/USD", "side": "buy", "price": 3000,
            "qty": 0.5, "trade_id": 77, "timestamp": "2026-12-12T10:00:00Z",
        }],
    }
    assert len(parse_kraken_trade_message(json.dumps(payload))) == 1
    assert parse_kraken_trade_message('{"channel":"heartbeat","data":[]}') == []


def test_parser_rejects_invalid_trade_and_subscription_error():
    with pytest.raises(KrakenTradeDataError, match="Invalid Kraken trade row"):
        parse_kraken_trade_message(
            '{"channel":"trade","data":[{"symbol":"BTC/USD","price":"bad"}]}'
        )
    with pytest.raises(KrakenTradeDataError, match="subscription failed"):
        parse_kraken_trade_message(
            '{"success":false,"error":"Invalid subscription"}'
        )


def test_kraken_profile_reports_kraken_trade_provenance():
    client = KrakenPublicTradesClient()
    tick = parse_kraken_trade_message(json.dumps({
        "channel": "trade", "type": "update", "data": [{
            "symbol": "BTC/USD", "side": "buy", "price": 90000,
            "qty": 0.01, "trade_id": 123,
            "timestamp": "2026-12-12T10:15:30Z",
        }],
    }))[0]
    assert client.volume_profile.add(tick)
    profile = client.volume_profile.snapshot("BTC/USD")
    assert profile["source"] == "KRAKEN_PUBLIC_TRADES"
