"""Tests for bounded Kraken history orchestration."""
from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.history import (
    KRAKEN_TIMEFRAME_INTERVALS,
    fetch_kraken_multi_timeframe_history,
    run_kraken_research_backtest,
)
from silent_edge_ai.models import Candle


class FakeKrakenClient:
    def __init__(self, candles_by_interval):
        self.candles_by_interval = candles_by_interval
        self.calls = []

    def get_ohlc(self, *, pair, interval):
        self.calls.append((pair, interval))
        return list(self.candles_by_interval[interval])


def history_for(as_of, count=220):
    result = {}
    for timeframe, minutes in KRAKEN_TIMEFRAME_INTERVALS.items():
        duration = timedelta(minutes=minutes)
        end = as_of.replace(second=0, microsecond=0)
        end -= timedelta(
            minutes=(end.minute % minutes),
            hours=(end.hour % (minutes // 60) if minutes >= 60 else 0),
        )
        # Align all interval opens to UTC boundaries and keep every candle closed.
        latest_open = end - duration
        candles = []
        for index in range(count):
            timestamp = latest_open - duration * (count - index - 1)
            base = 100.0 + index * 0.1
            candles.append(Candle(
                timestamp=timestamp,
                open=base,
                high=base + 1,
                low=base - 1,
                close=base + 0.5,
                volume=10.0,
            ))
        result[minutes] = candles
    return result


def test_fetches_four_timeframes_sequentially_for_supported_pair():
    as_of = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    client = FakeKrakenClient(history_for(as_of))
    snapshot = fetch_kraken_multi_timeframe_history(
        "BTC/USD", client=client, as_of=as_of
    )

    assert snapshot.provider_pair == "XBTUSD"
    assert set(snapshot.candles_by_timeframe) == {"4h", "1h", "15m", "5m"}
    assert client.calls == [
        ("XBTUSD", 240), ("XBTUSD", 60), ("XBTUSD", 15), ("XBTUSD", 5)
    ]
    assert all(len(rows) == 220 for rows in snapshot.candles_by_timeframe.values())


def test_rejects_unsupported_market_symbol():
    with pytest.raises(ValueError, match="currently supports"):
        fetch_kraken_multi_timeframe_history("EUR/USD")


def test_rejects_naive_as_of_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        fetch_kraken_multi_timeframe_history(
            "BTC/USD", as_of=datetime(2026, 12, 11, 12, 0)
        )


def test_rejects_unclosed_candle():
    as_of = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    data = history_for(as_of)
    data[5][-1] = Candle(
        timestamp=as_of - timedelta(minutes=2),
        open=100, high=101, low=99, close=100.5, volume=10,
    )
    with pytest.raises(ValueError, match="not yet closed"):
        fetch_kraken_multi_timeframe_history(
            "BTC/USD", client=FakeKrakenClient(data), as_of=as_of
        )


def test_research_backtest_requires_explicit_config_and_returns_snapshot():
    as_of = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    client = FakeKrakenClient(history_for(as_of))
    config = BacktestConfig(
        initial_equity=10_000,
        risk_fraction=0.01,
        spread_price=1.0,
        slippage_fraction=0.0001,
        commission_fraction_per_side=0.0002,
    )
    result = run_kraken_research_backtest(
        "BTC/USD", client=client, as_of=as_of, config=config
    )

    assert result.market_data.symbol == "BTC/USD"
    assert result.setups_count >= 0
    assert result.result.initial_equity == 10_000
