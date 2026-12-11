"""Reproducible comparison of explicitly supplied signal-policy variants.

This module reports evidence; it does not auto-tune thresholds or declare a
profitable strategy from a ranking score.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.pipeline import MarketAnalysis
from silent_edge_ai.signals import SignalConfig
from silent_edge_ai.walk_forward import (
    WalkForwardBacktestReport,
    run_archive_walk_forward,
)


@dataclass(frozen=True)
class StrategyExperimentResult:
    """One variant's reproducible out-of-sample measurements."""

    name: str
    configuration_fingerprint: str
    report: WalkForwardBacktestReport
    profit_factor: float | None
    positive_folds: int
    fold_count: int
    sample_status: str


@dataclass(frozen=True)
class StrategyExperimentReport:
    """Side-by-side results for named policies on identical data and costs."""

    symbol: str
    variants: tuple[StrategyExperimentResult, ...]
    note: str = (
        "Comparison is descriptive, not an optimization or profitability claim. "
        "All variants use identical historical partitions and execution-cost assumptions."
    )


def _fingerprint(config: SignalConfig | None) -> str:
    if config is None:
        payload = {"policy": "category_default"}
    else:
        payload = {
            "weights": sorted((group.value, weight) for group, weight in config.weights.items()),
            "minimum_signal_score": config.minimum_signal_score,
            "watch_score": config.watch_score,
            "minimum_data_coverage": config.minimum_data_coverage,
            "required_groups": sorted(group.value for group in config.required_groups),
            "stop_atr_multiple": config.stop_atr_multiple,
            "tp1_r_multiple": config.tp1_r_multiple,
            "tp2_r_multiple": config.tp2_r_multiple,
        }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def run_strategy_experiments(
    datasets_by_timeframe: Mapping[str, HistoricalDataset],
    *,
    category: MarketCategory,
    backtest_config: BacktestConfig,
    variants: Mapping[str, SignalConfig | None],
    initial_train_size: int,
    test_size: int,
    minimum_trades_for_sample_review: int = 30,
    minimum_folds_for_sample_review: int = 3,
    max_history_candles: int = 2000,
    analysis_cache: dict[datetime, MarketAnalysis] | None = None,
) -> StrategyExperimentReport:
    """Compare policy variants using the same causal walk-forward partitions.

    A variant named 'baseline' may use None to select the category's default
    policy. Custom variants must provide a complete SignalConfig. The
    thresholds for sample review are labels only, not proof of validity.
    """
    if not variants:
        raise ValueError("At least one named strategy variant is required")
    if any(not name.strip() for name in variants):
        raise ValueError("Strategy variant names cannot be blank")
    if len(set(variants)) != len(variants):
        raise ValueError("Strategy variant names must be unique")
    if minimum_trades_for_sample_review < 1 or minimum_folds_for_sample_review < 1:
        raise ValueError("Sample review thresholds must be positive")

    results: list[StrategyExperimentResult] = []
    # Shared across policy variants: expensive candle analysis is policy-neutral.
    if analysis_cache is None:
        analysis_cache = {}
    symbol = datasets_by_timeframe.get("5m")
    if symbol is None:
        raise ValueError("A 5m archive dataset is required")
    for name, policy in variants.items():
        report = run_archive_walk_forward(
            datasets_by_timeframe,
            category=category,
            config=backtest_config,
            initial_train_size=initial_train_size,
            test_size=test_size,
            signal_config=policy,
            max_history_candles=max_history_candles,
            analysis_cache=analysis_cache,
        )
        trades = tuple(
            trade for fold in report.folds for trade in fold.result.trades
        )
        gross_profit = sum(trade.net_pnl for trade in trades if trade.net_pnl > 0)
        gross_loss = -sum(trade.net_pnl for trade in trades if trade.net_pnl < 0)
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else None
        positive_folds = sum(fold.result.final_equity > fold.result.initial_equity for fold in report.folds)
        enough_data = (
            len(trades) >= minimum_trades_for_sample_review
            and len(report.folds) >= minimum_folds_for_sample_review
        )
        if not enough_data:
            sample_status = "INSUFFICIENT_SAMPLE"
        elif positive_folds == len(report.folds):
            sample_status = "POSITIVE_ACROSS_ALL_FOLDS"
        elif positive_folds == 0:
            sample_status = "NEGATIVE_ACROSS_ALL_FOLDS"
        else:
            sample_status = "MIXED_FOLD_RESULTS"
        results.append(StrategyExperimentResult(
            name=name,
            configuration_fingerprint=_fingerprint(policy),
            report=report,
            profit_factor=profit_factor,
            positive_folds=positive_folds,
            fold_count=len(report.folds),
            sample_status=sample_status,
        ))

    return StrategyExperimentReport(
        symbol=symbol.symbol,
        variants=tuple(results),
    )
