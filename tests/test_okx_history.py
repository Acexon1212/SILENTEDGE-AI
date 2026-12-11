"""Tests for confirmed OKX public historical candle retrieval."""

import pytest

from silent_edge_ai.okx_history import (
    OKXHistoryError,
    OKXPublicHistoryClient,
    parse_okx_history,
)


def row(ts: str, *, confirm: str = "1", close: str = "101") -> list[str]:
    return [ts, "100", "103", "99", close, "12.5", "1250", "0", confirm]


def test_parser_sorts_and_excludes_unconfirmed_candles():
    candles = parse_okx_history({
        "code": "0",
        "data": [row("1796983500000"), row("1796983200000", confirm="0")],
    })
    assert len(candles) == 1
    assert candles[0].close == 101
    assert candles[0].volume == 12.5


def test_parser_rejects_bad_response_and_invalid_ohlc():
    with pytest.raises(OKXHistoryError, match="API error"):
        parse_okx_history({"code": "500", "msg": "failure", "data": []})
    with pytest.raises(OKXHistoryError, match="Invalid OKX history candle"):
        parse_okx_history({"code": "0", "data": [row("1796983500000", close="999")]})


def test_history_client_builds_correct_request_and_returns_chronological_rows():
    urls = []

    def fetch(url):
        urls.append(url)
        return {"code": "0", "data": [row("1796983500000"), row("1796983200000")]}

    client = OKXPublicHistoryClient(json_fetcher=fetch)
    candles = client.candles("BTC/USDT", "5m", limit=2)
    assert len(candles) == 2
    assert "instId=BTC-USDT" in urls[0]
    assert "bar=5m" in urls[0]
    assert [c.timestamp for c in candles] == sorted(c.timestamp for c in candles)


def test_history_client_rejects_unsupported_pair_timeframe_and_limit():
    client = OKXPublicHistoryClient(json_fetcher=lambda _: {"code": "0", "data": []})
    with pytest.raises(ValueError, match="Unsupported OKX history symbol"):
        client.candles("BTC/USD", "5m")
    with pytest.raises(ValueError, match="Unsupported OKX history timeframe"):
        client.candles("BTC/USDT", "1d")
    with pytest.raises(ValueError, match="limit"):
        client.candles("BTC/USDT", "5m", limit=301)


def test_timeframe_bootstrap_requires_200_confirmed_bars():
    client = OKXPublicHistoryClient(
        json_fetcher=lambda _: {"code": "0", "data": [row("1796983500000")]}
    )
    with pytest.raises(OKXHistoryError, match="insufficient confirmed history"):
        client.candles_by_timeframe("BTC/USDT")
