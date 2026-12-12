import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.backtest import BacktestConfig, BacktestResult
from silent_edge_ai.dashboard_html import export_experiment_dashboard
from silent_edge_ai.experiment_registry import ExperimentRegistry
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.research_dashboard import build_experiment_dashboard
from silent_edge_ai.strategy_experiments import (
    StrategyExperimentReport,
    StrategyExperimentResult,
)
from silent_edge_ai.walk_forward import (
    WalkForwardBacktestFold,
    WalkForwardBacktestReport,
)


def sample_inputs():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candle = Candle(start, 100, 101, 99, 100, 10)
    dataset = HistoricalDataset(
        symbol="BTC/USD",
        timeframe="5m",
        candles=(candle,),
        source_files=("btc.csv",),
        source_sha256=("a" * 64,),
        combined_sha256="b" * 64,
        gap_count=0,
        missing_candle_count=0,
    )
    result = BacktestResult(
        initial_equity=1000,
        final_equity=1000,
        trades=(),
        win_rate=0,
        expectancy=0,
        profit_factor=None,
        max_drawdown=0,
        daily_drawdown_halts=0,
    )
    fold = WalkForwardBacktestFold(
        fold_number=1,
        training_start=start - timedelta(days=1),
        training_end=start - timedelta(hours=1),
        testing_start=start,
        testing_end=start + timedelta(minutes=5),
        setups_count=0,
        result=result,
    )
    walk = WalkForwardBacktestReport(
        symbol="BTC/USD",
        folds=(fold,),
        total_test_candles=1,
        total_trades=0,
        total_net_pnl=0,
        aggregate_win_rate=0,
        mean_fold_expectancy=0,
    )
    variant = StrategyExperimentResult(
        name="baseline",
        configuration_fingerprint="c" * 64,
        report=walk,
        profit_factor=None,
        positive_folds=0,
        fold_count=1,
        sample_status="INSUFFICIENT_SAMPLE",
    )
    report = StrategyExperimentReport("BTC/USD", (variant,))
    config = BacktestConfig(1000, 0.01, 0.0, 0.0, 0.0)
    return dataset, report, config


def test_registry_round_trip_and_dashboard(tmp_path):
    dataset, report, config = sample_inputs()
    registry = ExperimentRegistry(tmp_path / "research" / "experiments.sqlite3")
    saved = registry.save(
        report,
        datasets_by_timeframe={"5m": dataset},
        category=MarketCategory.CRYPTO,
        backtest_config=config,
        holdout_manifest={"status": "SEALED_NOT_EVALUATED", "cutoff_utc": "2026-12-01T08:00:00+00:00"},
    )

    loaded = registry.get(saved.experiment_id)
    assert loaded.payload_sha256 == saved.payload_sha256
    assert loaded.payload["dataset_provenance"]["5m"]["combined_sha256"] == "b" * 64
    assert loaded.payload["schema_version"] == 2
    assert loaded.payload["final_holdout"]["status"] == "SEALED_NOT_EVALUATED"
    assert loaded.payload["backtest_config"]["spread_price"] == 0.0
    assert loaded.payload["report"]["variants"][0]["sample_status"] == "INSUFFICIENT_SAMPLE"

    rows = build_experiment_dashboard(registry)
    assert len(rows) == 1
    assert rows[0].variant == "baseline"
    assert rows[0].trades == 0
    assert rows[0].sample_status == "INSUFFICIENT_SAMPLE"


def test_registry_rejects_duplicate_ids(tmp_path):
    dataset, report, config = sample_inputs()
    registry = ExperimentRegistry(tmp_path / "experiments.sqlite3")
    identifier = "8c2c2ec9-ae72-4e13-b66b-1d82b5e26f11"
    kwargs = {
        "datasets_by_timeframe": {"5m": dataset},
        "category": MarketCategory.CRYPTO,
        "backtest_config": config,
        "experiment_id": identifier,
    }
    registry.save(report, **kwargs)
    with pytest.raises(sqlite3.IntegrityError):
        registry.save(report, **kwargs)


def test_registry_validates_report_symbol_and_limit(tmp_path):
    dataset, report, config = sample_inputs()
    registry = ExperimentRegistry(tmp_path / "experiments.sqlite3")
    wrong_report = StrategyExperimentReport("ETH/USD", report.variants)
    with pytest.raises(ValueError, match="same symbol"):
        registry.save(
            wrong_report,
            datasets_by_timeframe={"5m": dataset},
            category=MarketCategory.CRYPTO,
            backtest_config=config,
        )
    with pytest.raises(ValueError, match="limit"):
        registry.list_recent(0)


def test_empty_dashboard_is_empty(tmp_path):
    registry = ExperimentRegistry(tmp_path / "empty.sqlite3")
    assert build_experiment_dashboard(registry) == ()



def test_html_dashboard_exports_saved_data_without_external_assets(tmp_path):
    dataset, report, config = sample_inputs()
    registry = ExperimentRegistry(tmp_path / "experiments.sqlite3")
    registry.save(
        report,
        datasets_by_timeframe={"5m": dataset},
        category=MarketCategory.CRYPTO,
        backtest_config=config,
    )

    output = export_experiment_dashboard(registry, tmp_path / "site" / "index.html")
    html = output.read_text(encoding="utf-8")
    assert output.exists()
    assert "SILENT EDGE AI" in html
    assert "Out-of-sample equity paths" in html
    assert "Trade R-multiple distribution" in html
    assert "Maximum fold drawdown" in html
    assert "BTC/USD" in html
    assert "INSUFFICIENT_SAMPLE" in html
    assert "__DATA__" not in html
    assert "https://" not in html
