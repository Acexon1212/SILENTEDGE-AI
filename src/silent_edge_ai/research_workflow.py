"""One-call orchestration for archive-based strategy research experiments.

This workflow is offline and paper-research only. It imports caller-supplied
CSV archives, compares explicitly supplied policies, persists provenance,
and optionally exports a local HTML dashboard. It never downloads data or
submits orders.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import HistoricalDataset, combine_archive_reports
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.dashboard_html import export_experiment_dashboard
from silent_edge_ai.experiment_registry import ExperimentRegistry, StoredExperiment
from silent_edge_ai.holdout import partition_final_holdout
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.signals import SignalConfig
from silent_edge_ai.strategy_experiments import (
    StrategyExperimentReport,
    run_strategy_experiments,
)

REQUIRED_TIMEFRAMES = ("4h", "1h", "15m", "5m")


@dataclass(frozen=True)
class ResearchWorkflowResult:
    """Artifacts produced by one complete, reproducible research run."""

    datasets_by_timeframe: Mapping[str, HistoricalDataset]
    report: StrategyExperimentReport
    stored_experiment: StoredExperiment
    dashboard_path: Path | None
    holdout_manifest: Mapping[str, object]


def run_archive_experiment_workflow(
    archive_files_by_timeframe: Mapping[str, Iterable[str | Path]],
    *,
    symbol: str,
    category: MarketCategory,
    backtest_config: BacktestConfig,
    variants: Mapping[str, SignalConfig | None],
    initial_train_size: int,
    test_size: int,
    registry: ExperimentRegistry,
    final_holdout_start: datetime,
    dashboard_path: str | Path | None = None,
    dashboard_limit: int = 50,
    minimum_trades_for_sample_review: int = 30,
    minimum_folds_for_sample_review: int = 3,
) -> ResearchWorkflowResult:
    """Import archives, run identical walk-forward experiments, and save them.

    Supply one or more CSV paths for each required timeframe. Every CSV is
    validated independently; reports are then assembled chronologically.
    BacktestConfig is mandatory so execution costs are explicit. The required
    final_holdout_start partitions a sealed final block out before experiments;
    only development candles reach walk-forward evaluation and the registry.
    A dashboard is exported only when dashboard_path is supplied.
    """
    if set(archive_files_by_timeframe) != set(REQUIRED_TIMEFRAMES):
        raise ValueError(
            "archive_files_by_timeframe must contain exactly 4h, 1h, 15m, and 5m"
        )
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("symbol must be non-empty")

    paths_by_timeframe = {
        timeframe: tuple(archive_files_by_timeframe[timeframe])
        for timeframe in REQUIRED_TIMEFRAMES
    }
    for timeframe, paths in paths_by_timeframe.items():
        if not paths:
            raise ValueError(f"at least one CSV archive is required for {timeframe}")

    datasets: dict[str, HistoricalDataset] = {}
    for timeframe in REQUIRED_TIMEFRAMES:
        paths = paths_by_timeframe[timeframe]
        reports = tuple(
            import_ohlcvt_csv(path, symbol=normalized_symbol, timeframe=timeframe)
            for path in paths
        )
        datasets[timeframe] = combine_archive_reports(reports)

    development_datasets, holdout_manifest = partition_final_holdout(
        datasets,
        holdout_start=final_holdout_start,
    )
    report = run_strategy_experiments(
        development_datasets,
        category=category,
        backtest_config=backtest_config,
        variants=variants,
        initial_train_size=initial_train_size,
        test_size=test_size,
        minimum_trades_for_sample_review=minimum_trades_for_sample_review,
        minimum_folds_for_sample_review=minimum_folds_for_sample_review,
    )
    stored = registry.save(
        report,
        datasets_by_timeframe=development_datasets,
        category=category,
        backtest_config=backtest_config,
        holdout_manifest=holdout_manifest,
    )
    exported_path = None
    if dashboard_path is not None:
        exported_path = export_experiment_dashboard(
            registry,
            dashboard_path,
            limit=dashboard_limit,
        )

    return ResearchWorkflowResult(
        datasets_by_timeframe=dict(development_datasets),
        report=report,
        stored_experiment=stored,
        dashboard_path=exported_path,
        holdout_manifest=holdout_manifest,
    )
