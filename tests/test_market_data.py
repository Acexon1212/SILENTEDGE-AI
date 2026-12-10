"""Tests for the read-only market-data adapter."""

import pytest

from silent_edge_ai.market_data import (
    KrakenPublicDataClient,
    MarketDataError,
    parse_kraken_ohlc,
)


def sample_payload():
    return {
        "error": [],
        "result": {
            "XXBTZUSD": [
                [1735689600, "90000", "91000", "89500", "90500", "90200", "12.5", 100],
                [1735693200, "90500", "91500", "90000", "91000", "90700", "8.2", 80],
                [1735696800, "91000", "92000", "90500", "91500", "91200", "4.1", 40],
            ],
            "last": 1735696800,
        },
    }


def test_parser_excludes_current_forming_candle():
    candles = parse_kraken_ohlc(sample_payload(), "XBTUSD")
    assert len(candles) == 2
    assert candles[0].close == 90500
    assert candles[1].volume == 8.2


def test_parser_rejects_api_errors():
    with pytest.raises(MarketDataError, match="Kraken API error"):
        parse_kraken_ohlc({"error": ["EAPI:Invalid key"], "result": {}}, "XBTUSD")


def test_parser_rejects_invalid_candle():
    payload = sample_payload()
    payload["result"]["XXBTZUSD"][0][2] = "80000"
    with pytest.raises(MarketDataError, match="Invalid OHLC candle"):
        parse_kraken_ohlc(payload, "XBTUSD")


def test_client_builds_request_and_returns_closed_candles():
    requested = []

    def fake_fetch(url):
        requested.append(url)
        return sample_payload()

    client = KrakenPublicDataClient(json_fetcher=fake_fetch)
    candles = client.get_ohlc(pair="XBTUSD", interval=60, since=1735680000)

    assert len(candles) == 2
    assert "pair=XBTUSD" in requested[0]
    assert "interval=60" in requested[0]
    assert "since=1735680000" in requested[0]


def test_client_rejects_unsupported_interval():
    client = KrakenPublicDataClient(json_fetcher=lambda _: sample_payload())
    with pytest.raises(ValueError, match="Unsupported Kraken interval"):
        client.get_ohlc(interval=2)
