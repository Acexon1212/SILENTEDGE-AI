"""Tests for OKX public market-data normalization and subscriptions."""

import json
from datetime import UTC, datetime

import pytest

from silent_edge_ai.okx_market_data import (
    OKXMarketDataError,
    okx_subscription,
    parse_okx_trade_message,
)


def test_subscription_uses_exact_spot_instrument_ids():
    request = okx_subscription(("BTC/USDT", "ETH/USDT", "SOL/USDT"))
    assert request["op"] == "subscribe"
    assert request["args"] == [
        {"channel": "trades", "instId": "BTC-USDT"},
        {"channel": "trades", "instId": "ETH-USDT"},
        {"channel": "trades", "instId": "SOL-USDT"},
    ]


def test_subscription_rejects_unknown_or_duplicate_symbols():
    with pytest.raises(ValueError, match="Unsupported OKX"):
        okx_subscription(("BTC/USD",))
    with pytest.raises(ValueError, match="Duplicate"):
        okx_subscription(("BTC/USDT", "BTC/USDT"))


def test_parser_normalizes_trade_to_canonical_symbol_and_utc():
    payload = {
        "arg": {"channel": "trades", "instId": "BTC-USDT"},
        "data": [{"tradeId": "12345", "px": "90123.5", "sz": "0.002", "side": "buy", "ts": "1796983200123"}],
    }
    tick = parse_okx_trade_message(json.dumps(payload))[0]
    assert tick.symbol == "BTC/USDT"
    assert tick.trade_id == "12345"
    assert tick.aggressor_side == "buy"
    assert tick.price == 90123.5
    assert tick.quantity == 0.002
    assert tick.timestamp.tzinfo == UTC
    assert tick.timestamp == datetime.fromtimestamp(1796983200.123, UTC)


def test_parser_handles_multiple_trade_rows():
    payload = {
        "arg": {"channel": "trades", "instId": "ETH-USDT"},
        "data": [
            {"tradeId": "1", "px": "3000", "sz": "0.1", "ts": "1796983200000"},
            {"tradeId": "2", "px": "3001", "sz": "0.2", "ts": "1796983201000"},
        ],
    }
    ticks = parse_okx_trade_message(json.dumps(payload))
    assert [tick.symbol for tick in ticks] == ["ETH/USDT", "ETH/USDT"]
    assert [tick.price for tick in ticks] == [3000, 3001]


def test_parser_ignores_subscription_ack_and_other_channels():
    ack = '{"event":"subscribe","arg":{"channel":"trades","instId":"BTC-USDT"},"connId":"abc"}'
    assert parse_okx_trade_message(ack) == []
    assert parse_okx_trade_message(
        '{"arg":{"channel":"tickers","instId":"BTC-USDT"},"data":[]}'
    ) == []


def test_parser_rejects_provider_error_and_malformed_trade():
    with pytest.raises(OKXMarketDataError, match="subscription error"):
        parse_okx_trade_message('{"event":"error","code":"60012","msg":"bad request"}')
    with pytest.raises(OKXMarketDataError, match="Invalid OKX trade row"):
        parse_okx_trade_message(
            '{"arg":{"channel":"trades","instId":"BTC-USDT"},"data":[{"px":"bad"}]}'
        )


def test_parser_rejects_unknown_instrument_and_bad_json():
    with pytest.raises(OKXMarketDataError, match="Unexpected OKX instrument"):
        parse_okx_trade_message(
            '{"arg":{"channel":"trades","instId":"BTC-USD"},"data":[]}'
        )
    with pytest.raises(OKXMarketDataError, match="not valid JSON"):
        parse_okx_trade_message("{not-json")
