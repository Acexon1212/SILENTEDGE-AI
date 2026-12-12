"""Tests for the complete offline archive experiment workflow."""
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.research_workflow import run_archive_experiment_workflow


def config():
    from silent_edge_ai.backtest import BacktestConfig

    return BacktestConfig(1000, 0.01, 0.1, 0.0001, 0.0002)


def test_workflow_imports_runs_persists_and_exports(tmp_path):
    paths = {
        timeframe: (tmp_path / f"{timeframe}.csv",)
        for timeframe in ("4h", "1h", "15m", "5m")
    }
    registry = MagicMock()
    stored = object()
    registry.save.return_value = stored
    imported = object()
    datasets = {
        timeframe: MagicMock(timeframe=timeframe, symbol="BTC/USD")
        for timeframe in paths
    }
    report = object()
    dashboard = tmp_path / "dashboard.html"

    with (
        patch(
            "silent_edge_ai.research_workflow.import_ohlcvt_csv",
            return_value=imported,
        ) as importer,
        patch(
            "silent_edge_ai.research_workflow.combine_archive_reports",
            side_effect=[datasets[tf] for tf in ("4h", "1h", "15m", "5m")],
        ) as combiner,
        patch(
            "silent_edge_ai.research_workflow.partition_final_holdout",
            return_value=(datasets, {"status": "SEALED_NOT_EVALUATED"}),
        ) as partitioner,
        patch(
            "silent_edge_ai.research_workflow.run_strategy_experiments",
            return_value=report,
        ) as runner,
        patch(
            "silent_edge_ai.research_workflow.export_experiment_dashboard",
            return_value=dashboard,
        ) as exporter,
    ):
        result = run_archive_experiment_workflow(
            paths,
            symbol=" btc/usd ",
            category=MarketCategory.CRYPTO,
            backtest_config=config(),
            variants={"baseline": None},
            initial_train_size=100,
            test_size=20,
            registry=registry,
            final_holdout_start=datetime(2026, 12, 1, 8, tzinfo=UTC),
            dashboard_path=dashboard,
        )

    assert importer.call_count == 4
    assert all(call.kwargs["symbol"] == "BTC/USD" for call in importer.call_args_list)
    assert combiner.call_count == 4
    partitioner.assert_called_once()
    runner.assert_called_once()
    assert runner.call_args.args[0] == datasets
    registry.save.assert_called_once_with(
        report,
        datasets_by_timeframe=datasets,
        category=MarketCategory.CRYPTO,
        backtest_config=config(),
        holdout_manifest={"status": "SEALED_NOT_EVALUATED"},
    )
    exporter.assert_called_once_with(registry, dashboard, limit=50)
    assert result.report is report
    assert result.stored_experiment is stored
    assert result.dashboard_path == dashboard
    assert result.holdout_manifest["status"] == "SEALED_NOT_EVALUATED"
    assert set(result.datasets_by_timeframe) == {"4h", "1h", "15m", "5m"}


def test_workflow_rejects_missing_timeframe_before_import(tmp_path):
    with (
        patch("silent_edge_ai.research_workflow.import_ohlcvt_csv") as importer,
        pytest.raises(ValueError, match="exactly 4h, 1h, 15m, and 5m"),
    ):
            run_archive_experiment_workflow(
                {"5m": (tmp_path / "5m.csv",)},
                symbol="BTC/USD",
                category=MarketCategory.CRYPTO,
                backtest_config=config(),
                variants={"baseline": None},
                initial_train_size=100,
                test_size=20,
                registry=MagicMock(),
                final_holdout_start=datetime(2026, 12, 1, 8, tzinfo=UTC),
            )
    importer.assert_not_called()


def test_workflow_rejects_empty_archive_list(tmp_path):
    paths = {tf: (tmp_path / f"{tf}.csv",) for tf in ("4h", "1h", "15m", "5m")}
    paths["1h"] = ()
    with (
        patch("silent_edge_ai.research_workflow.import_ohlcvt_csv") as importer,
        pytest.raises(ValueError, match="at least one CSV archive"),
    ):
            run_archive_experiment_workflow(
                paths,
                symbol="BTC/USD",
                category=MarketCategory.CRYPTO,
                backtest_config=config(),
                variants={"baseline": None},
                initial_train_size=100,
                test_size=20,
                registry=MagicMock(),
                final_holdout_start=datetime(2026, 12, 1, 8, tzinfo=UTC),
            )
    importer.assert_not_called()
