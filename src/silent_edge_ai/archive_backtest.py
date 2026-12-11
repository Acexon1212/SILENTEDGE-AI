"""Run causal research backtests from assembled offline archive datasets."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.backtest import BacktestConfig, BacktestResult, run_backtest
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.pipeline_adapter import build_pipeline_setups
from silent_edge_ai.pipeline import REQUIRED_TIMEFRAMES


@dataclass(frozen=True)
class ArchiveResearchBacktest:
    """Archive provenance, generated setups and simulation result."""

    symbol: str
    datasets: Mapping[str, HistoricalDataset]
    setups_count: int
    result: BacktestResult


def run_archive_research_backtest(
    datasets_by_timeframe: Mapping[str, HistoricalDataset],
    *,
    category: MarketCategory,
    config: BacktestConfig,
) -> ArchiveResearchBacktest:
    """Generate causal pipeline setups from imported data and simulate them.

    Exactly the required 4H/1H/15M/5M datasets must be supplied. Each dataset
    must identify the matching timeframe and the same symbol. Execution costs
    are never inferred: the caller must provide a complete BacktestConfig.
    """
    missing = set(REQUIRED_TIMEFRAMES) - set(datasets_by_timeframe)
    extra = set(datasets_by_timeframe) - set(REQUIRED_TIMEFRAMES)
    if missing:
        raise ValueError("Missing archive timeframes: " + ", ".join(sorted(missing)))
    if extra:
        raise ValueError("Unexpected archive timeframes: " + ", ".join(sorted(extra)))

    symbol = next(iter(datasets_by_timeframe.values())).symbol
    for timeframe, dataset in datasets_by_timeframe.items():
        if dataset.timeframe != timeframe:
            raise ValueError(f"Dataset key {timeframe} does not match its timeframe")
        if dataset.symbol != symbol:
            raise ValueError("All archive datasets must use the same symbol")
        if not dataset.candles:
            raise ValueError(f"Archive dataset {timeframe} is empty")

    candles_by_timeframe = {
        timeframe: dataset.candles
        for timeframe, dataset in datasets_by_timeframe.items()
    }
    setups = build_pipeline_setups(
        symbol=symbol,
        category=category,
        candles_by_timeframe=candles_by_timeframe,
    )
    result = run_backtest(
        candles=candles_by_timeframe["5m"],
        setups=setups,
        config=config,
    )
    return ArchiveResearchBacktest(
        symbol=symbol,
        datasets=dict(datasets_by_timeframe),
        setups_count=len(setups),
        result=result,
    )
