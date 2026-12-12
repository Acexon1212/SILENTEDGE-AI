"""Tests for archive-driven walk-forward evaluation."""
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.backtest import BacktestConfig, BacktestResult
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.walk_forward import run_archive_walk_forward


def make_dataset(timeframe, minutes, count=12, symbol="BTC/USD"):
    starts = {
        "4h": datetime(2025, 12, 29, tzinfo=UTC),
        "1h": datetime(2025, 12, 31, 12, tzinfo=UTC),
        "15m": datetime(2025, 12, 31, 21, tzinfo=UTC),
        "5m": datetime(2026, 1, 1, tzinfo=UTC),
        "1m": datetime(2026, 1, 1, tzinfo=UTC),
    }
    start = starts[timeframe]
    candles = tuple(
        Candle(
            timestamp=start + timedelta(minutes=minutes * i),
            open=100 + i,
            high=102 + i,
            low=99 + i,
            close=101 + i,
            volume=100,
        )
        for i in range(count)
    )
    return HistoricalDataset(
        symbol=symbol,
        timeframe=timeframe,
        candles=candles,
        source_files=(f"{timeframe}.csv",),
        source_sha256=("a" * 64,),
        combined_sha256="b" * 64,
        gap_count=0,
        missing_candle_count=0,
    )


def datasets():
    return {
        "4h": make_dataset("4h", 240),
        "1h": make_dataset("1h", 60),
        "15m": make_dataset("15m", 15),
        "5m": make_dataset("5m", 5),
    }


def config():
    return BacktestConfig(
        initial_equity=1000,
        risk_fraction=0.01,
        spread_price=0.1,
        slippage_fraction=0.0001,
        commission_fraction_per_side=0.0002,
    )


def test_runs_separate_out_of_sample_folds_only():
    data = datasets()
    fake = BacktestResult(1000, 1000, (), 0, 0, None, 0, 0)
    with (
        patch("silent_edge_ai.walk_forward.build_pipeline_setups") as builder,
        patch("silent_edge_ai.walk_forward.run_backtest", return_value=fake) as simulator,
    ):
        builder.return_value = ()
        report = run_archive_walk_forward(
            data,
            category=MarketCategory.CRYPTO,
            config=config(),
            initial_train_size=4,
            test_size=3,
        )
    assert len(report.folds) == 2
    assert report.total_test_candles == 6
    assert report.total_trades == 0
    assert report.total_net_pnl == 0
    assert builder.call_count == 2
    assert simulator.call_count == 2
    assert report.folds[0].testing_end < report.folds[1].testing_start


def test_filters_setups_to_each_test_window():
    data = datasets()
    first_test_open = data["5m"].candles[4].timestamp
    fake_setup = type(
        "Setup", (),
        {"signal_time": first_test_open + timedelta(minutes=5)},
    )()
    fake = BacktestResult(1000, 1000, (), 0, 0, None, 0, 0)
    with (
        patch(
            "silent_edge_ai.walk_forward.build_pipeline_setups",
            return_value=(fake_setup,),
        ),
        patch("silent_edge_ai.walk_forward.run_backtest", return_value=fake) as simulator,
    ):
        report = run_archive_walk_forward(
            data,
            category=MarketCategory.CRYPTO,
            config=config(),
            initial_train_size=4,
            test_size=3,
        )
    assert report.folds[0].setups_count == 1
    assert simulator.call_args_list[0].kwargs["setups"] == (fake_setup,)


def test_rejects_mismatched_symbols_and_missing_timeframes():
    data = datasets()
    data["1h"] = make_dataset("1h", 60, symbol="ETH/USD")
    with pytest.raises(ValueError, match="same symbol"):
        run_archive_walk_forward(
            data,
            category=MarketCategory.CRYPTO,
            config=config(),
            initial_train_size=4,
            test_size=3,
        )
    with pytest.raises(ValueError, match="Missing archive timeframes"):
        run_archive_walk_forward(
            {"5m": datasets()["5m"]},
            category=MarketCategory.CRYPTO,
            config=config(),
            initial_train_size=4,
            test_size=3,
        )


def test_optional_one_minute_execution_uses_only_fold_window():
    data = datasets()
    data["1m"] = make_dataset("1m", 1, count=60)
    fake = BacktestResult(1000, 1000, (), 0, 0, None, 0, 0)

    with (
        patch("silent_edge_ai.walk_forward.build_pipeline_setups", return_value=()),
        patch("silent_edge_ai.walk_forward.run_backtest", return_value=fake) as simulator,
    ):
        report = run_archive_walk_forward(
            data,
            category=MarketCategory.CRYPTO,
            config=config(),
            initial_train_size=4,
            test_size=3,
            execution_timeframe="1m",
        )

    assert len(report.folds) == 2
    first_execution = simulator.call_args_list[0].kwargs["candles"]
    assert first_execution[0].timestamp == datetime(2026, 1, 1, 0, 20, tzinfo=UTC)
    assert first_execution[-1].timestamp == datetime(2026, 1, 1, 0, 34, tzinfo=UTC)
    assert len(first_execution) == 15


def test_one_minute_execution_requires_one_minute_archive():
    with pytest.raises(ValueError, match="requires a 1m archive"):
        run_archive_walk_forward(
            datasets(),
            category=MarketCategory.CRYPTO,
            config=config(),
            initial_train_size=4,
            test_size=3,
            execution_timeframe="1m",
        )
