"""Adapter connecting causal historical candles to the production signal pipeline.

This module generates research setups only. It does not fetch data, submit
orders, or estimate execution costs.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from silent_edge_ai.backtest import BacktestSetup
from silent_edge_ai.causal import build_causal_setups
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import REQUIRED_TIMEFRAMES, analyze_market
from silent_edge_ai.signals import SignalAction, SignalConfig


def build_pipeline_setups(
    *,
    symbol: str,
    category: MarketCategory,
    candles_by_timeframe: Mapping[str, Sequence[Candle]],
    signal_config: SignalConfig | None = None,
    decision_timeframe: str = "5m",
) -> tuple[BacktestSetup, ...]:
    """Generate backtest setups by rerunning the actual signal pipeline causally.

    The callback receives only fully closed candles. An incomplete timeframe
    history produces no setup for that decision. BUY/SELL signals become
    BacktestSetup records using the signal's stop and TP2; WAIT or missing
    levels are discarded. Backtest entries still occur on the next candle.
    """
    missing = set(REQUIRED_TIMEFRAMES) - set(candles_by_timeframe)
    if missing:
        raise ValueError("Missing timeframes: " + ", ".join(sorted(missing)))
    if not symbol.strip():
        raise ValueError("symbol is required")

    def build_setup(decision_time, visible_history):
        if any(not visible_history[timeframe] for timeframe in REQUIRED_TIMEFRAMES):
            return None
        analysis = analyze_market(
            symbol=symbol,
            category=category,
            candles_by_timeframe=visible_history,
            signal_config=signal_config,
        )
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
    )
