"""Tests for the offline archive-to-backtest orchestration."""
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.archive_backtest import run_archive_research_backtest
from silent_edge_ai.backtest import BacktestConfig, BacktestResult
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle


def dataset(timeframe, symbol="BTC/USD"):
    candle = Candle(
        timestamp=datetime(2025, 1, 1, tzinfo=UTC),
        open=100,
        high=101,
        low=99,
        close=100,
        volume=10,
    )
    return HistoricalDataset(
        symbol=symbol,
        timeframe=timeframe,
        candles=(candle, candle) if False else (candle,),
        source_files=(f"{timeframe}.csv",),
        source_sha256=("a" * 64,),
        combined_sha256="b" * 64,
        gap_count=0,
        missing_candle_count=0,
    )


def config():
    return BacktestConfig(
        initial_equity=1000,
        risk_fraction=0.01,
        spread_price=0.1,
        slippage_fraction=0.0001,
        commission_fraction_per_side=0.0002,
    )


def test_archive_backtest_connects_datasets_causally():
    data = {tf: dataset(tf) for tf in ("4h", "1h", "15m", "5m")}
    fake_result = BacktestResult(1000, 1000, (), 0, 0, None, 0, 0)
    with (
        patch("silent_edge_ai.archive_backtest.build_pipeline_setups", return_value=()) as builder,
        patch("silent_edge_ai.archive_backtest.run_backtest", return_value=fake_result) as simulator,
    ):
        result = run_archive_research_backtest(
            data, category=MarketCategory.CRYPTO, config=config()
        )
    builder.assert_called_once()
    simulator.assert_called_once()
    assert result.symbol == "BTC/USD"
    assert result.setups_count == 0
    assert result.result is fake_result


def test_rejects_missing_timeframe():
    with pytest.raises(ValueError, match="Missing archive timeframes"):
        run_archive_research_backtest(
            {"5m": dataset("5m")},
            category=MarketCategory.CRYPTO,
            config=config(),
        )


def test_rejects_symbol_mismatch():
    data = {tf: dataset(tf) for tf in ("4h", "1h", "15m", "5m")}
    data["1h"] = dataset("1h", symbol="ETH/USD")
    with pytest.raises(ValueError, match="same symbol"):
        run_archive_research_backtest(
            data, category=MarketCategory.CRYPTO, config=config()
        )


def test_rejects_timeframe_key_mismatch():
    data = {tf: dataset(tf) for tf in ("4h", "1h", "15m", "5m")}
    data["1h"] = dataset("15m")
    with pytest.raises(ValueError, match="does not match"):
        run_archive_research_backtest(
            data, category=MarketCategory.CRYPTO, config=config()
        )
