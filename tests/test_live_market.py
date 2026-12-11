"""Deterministic tests for provider-neutral live candle aggregation."""

from datetime import UTC, datetime

import pytest

from silent_edge_ai.live_market import LiveCandleAggregator, TradeTick


def tick(minute, price, quantity=1.0, trade_id=None, symbol="BTC/USDT"):
    return TradeTick(
        symbol=symbol,
        timestamp=datetime(2026, 12, 11, 10, minute, tzinfo=UTC),
        price=price,
        quantity=quantity,
        trade_id=trade_id,
    )


def test_trade_updates_provisional_candle_without_closing_it():
    engine = LiveCandleAggregator((5,))
    first = engine.ingest(tick(1, 100, 2, "a"))
    second = engine.ingest(tick(2, 105, 3, "b"))

    assert len(first) == 1 and first[0].closed is False
    candle = second[0].candle
    assert candle.open == 100
    assert candle.high == 105
    assert candle.low == 100
    assert candle.close == 105
    assert candle.volume == 5


def test_bucket_rollover_closes_previous_candle_once():
    engine = LiveCandleAggregator((5,))
    engine.ingest(tick(1, 100, 2, "a"))
    updates = engine.ingest(tick(5, 110, 1, "b"))

    closed = [item for item in updates if item.closed]
    provisional = [item for item in updates if not item.closed]
    assert len(closed) == 1
    assert closed[0].candle.close == 100
    assert len(provisional) == 1
    assert provisional[0].candle.open == 110


def test_missing_intervals_are_reported_not_fabricated():
    engine = LiveCandleAggregator((5,))
    engine.ingest(tick(1, 100, 1, "a"))
    updates = engine.ingest(tick(16, 120, 1, "b"))

    closed = next(item for item in updates if item.closed)
    assert closed.missing_intervals_before == 2


def test_duplicate_trade_id_is_ignored():
    engine = LiveCandleAggregator((5,))
    engine.ingest(tick(1, 100, 2, "same"))
    assert engine.ingest(tick(2, 110, 3, "same")) == []
    assert engine.current_candle("BTC/USDT", 5).volume == 2


def test_out_of_order_tick_is_ignored():
    engine = LiveCandleAggregator((5,))
    engine.ingest(tick(2, 100, 1, "newer"))
    assert engine.ingest(tick(1, 120, 5, "older")) == []
    assert engine.current_candle("BTC/USDT", 5).close == 100


def test_multiple_timeframes_are_aggregated():
    engine = LiveCandleAggregator((5, 15, 60, 240))
    updates = engine.ingest(tick(1, 100))
    assert {item.interval_minutes for item in updates} == {5, 15, 60, 240}


def test_multiple_symbols_keep_independent_candle_state():
    engine = LiveCandleAggregator((5, 15))
    engine.ingest(tick(1, 100, 2, "btc-1", "BTC/USDT"))
    engine.ingest(tick(2, 3000, 4, "eth-1", "ETH/USDT"))

    btc = engine.current_candle("BTC/USDT", 5)
    eth = engine.current_candle("ETH/USDT", 5)
    assert (btc.open, btc.close, btc.volume) == (100, 100, 2)
    assert (eth.open, eth.close, eth.volume) == (3000, 3000, 4)
    assert engine.current_candle("SOL/USDT", 5) is None


def test_invalid_ticks_and_intervals_are_rejected():
    with pytest.raises(ValueError, match="positive"):
        TradeTick("BTC/USDT", datetime.now(UTC), 0, 1)
    with pytest.raises(ValueError, match="timezone-aware"):
        TradeTick("BTC/USDT", datetime(2026, 12, 11), 100, 1)
    with pytest.raises(ValueError, match="positive integers"):
        LiveCandleAggregator((5, 0))


def test_current_candle_rejects_unconfigured_interval():
    engine = LiveCandleAggregator((5,))
    with pytest.raises(ValueError, match="Unsupported aggregation interval"):
        engine.current_candle("BTC/USDT", 15)
