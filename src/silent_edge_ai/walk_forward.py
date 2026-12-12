"""Expanding-window walk-forward evaluation for offline archive datasets."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.backtest import BacktestConfig, BacktestResult, BacktestSetup, run_backtest
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.pipeline import REQUIRED_TIMEFRAMES, MarketAnalysis
from silent_edge_ai.pipeline_adapter import build_pipeline_setups
from silent_edge_ai.signals import SignalConfig
from silent_edge_ai.validation import chronological_walk_forward_splits

_TIMEFRAME_DURATIONS = {
    "4h": timedelta(hours=4),
    "1h": timedelta(hours=1),
    "15m": timedelta(minutes=15),
    "5m": timedelta(minutes=5),
    "1m": timedelta(minutes=1),
}


@dataclass(frozen=True)
class WalkForwardBacktestFold:
    """One strictly future test block and its independent simulation."""

    fold_number: int
    training_start: datetime
    training_end: datetime
    testing_start: datetime
    testing_end: datetime
    setups_count: int
    result: BacktestResult
    buy_setups_count: int = 0
    sell_setups_count: int = 0


@dataclass(frozen=True)
class WalkForwardBacktestReport:
    """Out-of-sample fold results; no in-sample trades are included."""

    symbol: str
    folds: tuple[WalkForwardBacktestFold, ...]
    total_test_candles: int
    total_trades: int
    total_net_pnl: float
    aggregate_win_rate: float
    mean_fold_expectancy: float


def run_archive_walk_forward(
    datasets_by_timeframe: Mapping[str, HistoricalDataset],
    *,
    category: MarketCategory,
    config: BacktestConfig,
    initial_train_size: int,
    test_size: int,
    signal_config: SignalConfig | None = None,
    max_history_candles: int = 2000,
    analysis_cache: dict[datetime, MarketAnalysis] | None = None,
    setup_builder: Callable[[datetime, Mapping[str, tuple]], BacktestSetup | None] | None = None,
    execution_timeframe: str = "5m",
) -> WalkForwardBacktestReport:
    """Evaluate causal strategy signals on successive unseen 5-minute blocks.

    Training is expanding. Each fold evaluates decisions only inside its
    future test block; the pipeline retains a bounded rolling candle history
    for each timeframe. This avoids recomputing every training-period signal
    and keeps historical research practical without exposing future candles.
    Each fold starts with configured initial equity and is not compounded.
    """
    missing = set(REQUIRED_TIMEFRAMES) - set(datasets_by_timeframe)
    extra = set(datasets_by_timeframe) - (set(REQUIRED_TIMEFRAMES) | {"1m"})
    if missing:
        raise ValueError("Missing archive timeframes: " + ", ".join(sorted(missing)))
    if extra:
        raise ValueError("Unexpected archive timeframes: " + ", ".join(sorted(extra)))
    if max_history_candles < 1:
        raise ValueError("max_history_candles must be positive")
    if execution_timeframe not in ("5m", "1m"):
        raise ValueError("execution_timeframe must be 5m or 1m")
    if execution_timeframe == "1m" and "1m" not in datasets_by_timeframe:
        raise ValueError("1m execution requires a 1m archive dataset")

    symbol = datasets_by_timeframe["5m"].symbol
    for timeframe in REQUIRED_TIMEFRAMES:
        dataset = datasets_by_timeframe[timeframe]
        if dataset.timeframe != timeframe:
            raise ValueError(f"Dataset key {timeframe} does not match its timeframe")
        if dataset.symbol != symbol:
            raise ValueError("All archive datasets must use the same symbol")
        if not dataset.candles:
            raise ValueError(f"Archive dataset {timeframe} is empty")

    if "1m" in datasets_by_timeframe:
        one_minute = datasets_by_timeframe["1m"]
        if one_minute.timeframe != "1m":
            raise ValueError("Dataset key 1m does not match its timeframe")
        if one_minute.symbol != symbol:
            raise ValueError("All archive datasets must use the same symbol")
        if not one_minute.candles:
            raise ValueError("Archive dataset 1m is empty")

    execution_candles_all = datasets_by_timeframe[execution_timeframe].candles
    execution_timestamps = tuple(candle.timestamp for candle in execution_candles_all)
    decision_candles = datasets_by_timeframe["5m"].candles
    partitions = chronological_walk_forward_splits(
        decision_candles,
        initial_train_size=initial_train_size,
        test_size=test_size,
    )
    close_times = {
        timeframe: tuple(
            candle.timestamp + _TIMEFRAME_DURATIONS[timeframe]
            for candle in datasets_by_timeframe[timeframe].candles
        )
        for timeframe in REQUIRED_TIMEFRAMES
    }
    folds: list[WalkForwardBacktestFold] = []
    for partition in partitions:
        test_start = partition.testing[0].timestamp
        test_end = partition.testing[-1].timestamp + _TIMEFRAME_DURATIONS["5m"]
        histories = {}
        for timeframe in REQUIRED_TIMEFRAMES:
            dataset_candles = datasets_by_timeframe[timeframe].candles
            end_index = bisect_right(close_times[timeframe], test_end)
            # Keep only the rolling indicator history plus the complete 5m
            # test window. The former implementation rescanned every archive
            # candle for every fold, despite the bounded history requirement.
            retained = max_history_candles + (test_size if timeframe == "5m" else 0)
            start_index = max(0, end_index - retained)
            histories[timeframe] = dataset_candles[start_index:end_index]
        if any(not histories[timeframe] for timeframe in REQUIRED_TIMEFRAMES):
            continue

        if setup_builder is None:
            all_causal_setups = build_pipeline_setups(
                symbol=symbol,
                category=category,
                candles_by_timeframe=histories,
                signal_config=signal_config,
                decision_start_time=test_start,
                max_history_candles=max_history_candles,
                analysis_cache=analysis_cache,
            )
        else:
            from silent_edge_ai.causal import build_causal_setups
            all_causal_setups = build_causal_setups(
                histories,
                setup_builder,
                decision_start_time=test_start,
                max_history_candles=max_history_candles,
            )
        test_setups = tuple(
            setup for setup in all_causal_setups
            if test_start < setup.signal_time <= test_end
        )
        if execution_timeframe == "1m":
            execution_start = bisect_left(execution_timestamps, test_start)
            execution_end = bisect_left(execution_timestamps, test_end)
            execution_window = execution_candles_all[execution_start:execution_end]
            if len(execution_window) < 2:
                raise ValueError(
                    f"1m execution archive does not cover fold {partition.fold_number}"
                )
        else:
            execution_window = partition.testing

        simulation = run_backtest(
            candles=execution_window,
            setups=test_setups,
            config=config,
        )
        folds.append(WalkForwardBacktestFold(
            fold_number=partition.fold_number,
            training_start=partition.training[0].timestamp,
            training_end=partition.training[-1].timestamp,
            testing_start=test_start,
            testing_end=partition.testing[-1].timestamp,
            setups_count=len(test_setups),
            buy_setups_count=sum(getattr(setup, "direction", 0) == 1 for setup in test_setups),
            sell_setups_count=sum(getattr(setup, "direction", 0) == -1 for setup in test_setups),
            result=simulation,
        ))

    trades = tuple(trade for fold in folds for trade in fold.result.trades)
    total_wins = sum(trade.net_pnl > 0 for trade in trades)
    total_test_candles = sum(len(partition.testing) for partition in partitions)
    mean_expectancy = (
        sum(fold.result.expectancy for fold in folds) / len(folds)
        if folds else 0.0
    )
    return WalkForwardBacktestReport(
        symbol=symbol,
        folds=tuple(folds),
        total_test_candles=total_test_candles,
        total_trades=len(trades),
        total_net_pnl=sum(trade.net_pnl for trade in trades),
        aggregate_win_rate=total_wins / len(trades) if trades else 0.0,
        mean_fold_expectancy=mean_expectancy,
    )
