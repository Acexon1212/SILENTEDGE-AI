"""Adapter connecting causal historical candles to the production signal pipeline.

This module generates research setups only. It does not fetch data, submit
orders, or estimate execution costs.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime

from silent_edge_ai.backtest import BacktestSetup
from silent_edge_ai.causal import build_causal_setups
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import (
    REQUIRED_TIMEFRAMES,
    MarketAnalysis,
    analyze_market,
    rescore_market_analysis,
)
from silent_edge_ai.signals import SignalAction, SignalConfig


def build_pipeline_setups(
    *,
    symbol: str,
    category: MarketCategory,
    candles_by_timeframe: Mapping[str, Sequence[Candle]],
    signal_config: SignalConfig | None = None,
    decision_timeframe: str = "5m",
    decision_start_time: datetime | None = None,
    max_history_candles: int | None = None,
    analysis_cache: dict[datetime, MarketAnalysis] | None = None,
) -> tuple[BacktestSetup, ...]:
    """Generate research setups from fully closed candles.

    The callback receives only fully closed candles. An incomplete timeframe
    history produces no setup for that decision. Optional decision_start_time
    skips training-period decisions, while max_history_candles bounds the
    rolling indicator/structure context for practical out-of-sample runs.
    BUY/SELL signals become BacktestSetup records using the signal's stop and
    TP2; WAIT or missing levels are discarded. Entries still occur next bar.
    """
    missing = set(REQUIRED_TIMEFRAMES) - set(candles_by_timeframe)
    if missing:
        raise ValueError("Missing timeframes: " + ", ".join(sorted(missing)))
    if not symbol.strip():
        raise ValueError("symbol is required")

    def build_setup(decision_time, visible_history):
        if any(not visible_history[timeframe] for timeframe in REQUIRED_TIMEFRAMES):
            return None
        analysis = analysis_cache.get(decision_time) if analysis_cache is not None else None
        if analysis is None:
            analysis = analyze_market(
                symbol=symbol,
                category=category,
                candles_by_timeframe=visible_history,
            )
            if analysis_cache is not None:
                analysis_cache[decision_time] = analysis
        if signal_config is not None:
            analysis = rescore_market_analysis(analysis, signal_config)
        signal = analysis.signal
        if signal.action not in (SignalAction.BUY, SignalAction.SELL):
            return None
        if signal.stop_loss is None or signal.take_profit_2 is None:
            return None
        direction = 1 if signal.action is SignalAction.BUY else -1
        return BacktestSetup(
            signal_time=decision_time,
            direction=direction,
            stop_price=signal.stop_loss,
            target_price=signal.take_profit_2,
        )

    return build_causal_setups(
        candles_by_timeframe,
        build_setup,
        decision_timeframe=decision_timeframe,
        decision_start_time=decision_start_time,
        max_history_candles=max_history_candles,
    )
