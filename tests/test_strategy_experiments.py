"""Tests for reproducible strategy policy comparisons."""
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.signals import SignalConfig
from silent_edge_ai.strategy_experiments import run_strategy_experiments
from silent_edge_ai.walk_forward import WalkForwardBacktestReport


def make_data():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = tuple(
        Candle(start + timedelta(minutes=5 * i), 100, 102, 99, 101, 100)
        for i in range(12)
    )
    return {
        timeframe: HistoricalDataset(
            symbol="BTC/USD",
            timeframe=timeframe,
            candles=candles,
            source_files=(f"{timeframe}.csv",),
            source_sha256=("a" * 64,),
            combined_sha256="b" * 64,
            gap_count=0,
            missing_candle_count=0,
        )
        for timeframe in ("4h", "1h", "15m", "5m")
    }


def backtest_config():
    return BacktestConfig(1000, 0.01, 0.1, 0.0001, 0.0002)


def empty_report():
    return WalkForwardBacktestReport("BTC/USD", (), 0, 0, 0.0, 0.0, 0.0)


def test_runs_each_named_variant_with_same_walk_forward_inputs():
    data = make_data()
    policies = {"baseline": None, "alternate": SignalConfig()}
    with patch(
        "silent_edge_ai.strategy_experiments.run_archive_walk_forward",
        return_value=empty_report(),
    ) as runner:
        report = run_strategy_experiments(
            data,
            category=MarketCategory.CRYPTO,
            backtest_config=backtest_config(),
            variants=policies,
            initial_train_size=4,
            test_size=3,
        )
    assert [item.name for item in report.variants] == ["baseline", "alternate"]
    assert report.variants[0].sample_status == "INSUFFICIENT_SAMPLE"
    assert report.variants[0].configuration_fingerprint != report.variants[1].configuration_fingerprint
    assert runner.call_count == 2
    assert runner.call_args_list[0].kwargs["signal_config"] is None
    assert runner.call_args_list[1].kwargs["signal_config"] is policies["alternate"]
    shared_cache = runner.call_args_list[0].kwargs["analysis_cache"]
    assert shared_cache is runner.call_args_list[1].kwargs["analysis_cache"]


def test_accepts_external_cache_for_reuse_across_cost_scenarios():
    data = make_data()
    shared_cache = {}
    with patch(
        "silent_edge_ai.strategy_experiments.run_archive_walk_forward",
        return_value=empty_report(),
    ) as runner:
        for _ in range(2):
            run_strategy_experiments(
                data,
                category=MarketCategory.CRYPTO,
                backtest_config=backtest_config(),
                variants={"baseline": None},
                initial_train_size=4,
                test_size=3,
                analysis_cache=shared_cache,
            )
    assert runner.call_count == 2
    assert runner.call_args_list[0].kwargs["analysis_cache"] is shared_cache
    assert runner.call_args_list[1].kwargs["analysis_cache"] is shared_cache


def test_rejects_empty_or_invalid_variant_configuration():
    data = make_data()
    with pytest.raises(ValueError, match="At least one"):
        run_strategy_experiments(
            data, category=MarketCategory.CRYPTO,
            backtest_config=backtest_config(), variants={},
            initial_train_size=4, test_size=3,
        )
    with pytest.raises(ValueError, match="cannot be blank"):
        run_strategy_experiments(
            data, category=MarketCategory.CRYPTO,
            backtest_config=backtest_config(), variants={" ": None},
            initial_train_size=4, test_size=3,
        )
    with pytest.raises(ValueError, match="thresholds"):
        run_strategy_experiments(
            data, category=MarketCategory.CRYPTO,
            backtest_config=backtest_config(), variants={"baseline": None},
            initial_train_size=4, test_size=3,
            minimum_trades_for_sample_review=0,
        )
