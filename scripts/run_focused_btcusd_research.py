"""Run three focused BTC/USD strategy candidates against the existing baseline.

Indicator/structure analysis and strategy decisions are cached across capital and
cost scenarios. All candidates are research-only; production signal policy is
not changed and no orders are submitted.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.research_strategies import STRATEGIES, build_focused_setup_builder
from silent_edge_ai.walk_forward import run_archive_walk_forward

TIMEFRAMES = ("5m", "15m", "1h", "4h")
CANDLES_PER_DAY = 288


def _metrics(report, starting_balance: float) -> dict:
    folds = report.folds
    trades = [trade for fold in folds for trade in fold.result.trades]
    net = sum(trade.net_pnl for trade in trades)
    gross_profit = sum(trade.net_pnl for trade in trades if trade.net_pnl > 0)
    gross_loss = -sum(trade.net_pnl for trade in trades if trade.net_pnl < 0)
    return {
        "starting_balance_usd": starting_balance,
        "total_setups": sum(fold.setups_count for fold in folds),
        "buy_setups": sum(fold.buy_setups_count for fold in folds),
        "sell_setups": sum(fold.sell_setups_count for fold in folds),
        "executed_trades": len(trades),
        "wins": sum(trade.net_pnl > 0 for trade in trades),
        "losses": sum(trade.net_pnl <= 0 for trade in trades),
        "win_rate_percent": 100 * sum(trade.net_pnl > 0 for trade in trades) / len(trades) if trades else None,
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "net_profit_loss_usd": net,
        "ending_balance_sum_of_independent_folds_usd": starting_balance + net,
        "positive_folds": sum(fold.result.final_equity > fold.result.initial_equity for fold in folds),
        "fold_count": len(folds),
        "worst_fold_drawdown_percent": 100 * max((fold.result.max_drawdown for fold in folds), default=0.0),
        "daily_drawdown_halts": sum(fold.result.daily_drawdown_halts for fold in folds),
        "folds": [
            {
                "fold": fold.fold_number,
                "setups": fold.setups_count,
                "buy_setups": fold.buy_setups_count,
                "sell_setups": fold.sell_setups_count,
                "trades": len(fold.result.trades),
                "net_pnl_usd": sum(trade.net_pnl for trade in fold.result.trades),
            }
            for fold in folds
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test-days", type=int, default=30)
    parser.add_argument("--history-candles", type=int, default=500)
    args = parser.parse_args()
    if not 1 <= args.test_days <= 90:
        raise SystemExit("--test-days must be between 1 and 90")
    if args.history_candles < 250:
        raise SystemExit("--history-candles must be at least 250")

    datasets = {
        timeframe: combine_archive_reports((import_ohlcvt_csv(
            args.archive_dir / f"BTCUSD_{timeframe}.csv",
            symbol="BTC/USD", timeframe=timeframe,
        ),))
        for timeframe in TIMEFRAMES
    }
    manifest = json.loads((args.archive_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("provider") != "Bitfinex public REST API" or manifest.get("market") != "BTC/USD spot (tBTCUSD)":
        raise ValueError("Expected the verified Bitfinex BTC/USD archive")

    count = datasets["5m"].candle_count
    test_candles = CANDLES_PER_DAY * args.test_days
    if count <= test_candles + 200:
        raise ValueError("Insufficient 5m history for requested out-of-sample window")

    analysis_cache = {}
    setup_cache = {}
    candidates = ("existing_pipeline_control", *STRATEGIES)
    cost_scenarios = {
        "frictionless_reference": (0.0, 0.0, 0.0),
        "conservative_stress": (20.0, 0.0005, 0.0010),
    }
    results = []
    for candidate in candidates:
        setup_builder = None if candidate == "existing_pipeline_control" else build_focused_setup_builder(
            candidate,
            symbol="BTC/USD",
            category=MarketCategory.CRYPTO,
            analysis_cache=analysis_cache,
            setup_cache=setup_cache,
        )
        for balance in (10.0, 50.0):
            for cost_name, (spread, slippage, commission) in cost_scenarios.items():
                config = BacktestConfig(
                    initial_equity=balance,
                    risk_fraction=0.01,
                    spread_price=spread,
                    slippage_fraction=slippage,
                    commission_fraction_per_side=commission,
                    daily_drawdown_limit=0.02,
                    spot_only_cash=True,
                )
                report = run_archive_walk_forward(
                    datasets,
                    category=MarketCategory.CRYPTO,
                    config=config,
                    initial_train_size=count - test_candles,
                    test_size=CANDLES_PER_DAY,
                    max_history_candles=args.history_candles,
                    analysis_cache=analysis_cache,
                    setup_builder=setup_builder,
                )
                results.append({
                    "candidate": candidate,
                    "cost_scenario": cost_name,
                    "cost_assumptions": {
                        "spread_usd": spread,
                        "slippage_bps": slippage * 10_000,
                        "commission_bps_per_side": commission * 10_000,
                        "note": "Illustrative stress assumptions, not verified Bitfinex quotes.",
                    },
                    **_metrics(report, balance),
                })

    payload = {
        "status": "COMPLETED",
        "market": "BTC/USD spot (tBTCUSD)",
        "provider": "Bitfinex public REST API",
        "test_days": args.test_days,
        "test_candles": test_candles,
        "candidate_strategies": list(candidates),
        "execution_mode": "LONG_ONLY_CASH_CAPPED_SPOT",
        "risk_fraction": 0.01,
        "daily_drawdown_limit": 0.02,
        "analysis_cache_decisions": len(analysis_cache),
        "strategy_decisions_cached": len(setup_cache),
        "method": (
            "Existing pipeline control plus three independent research-only "
            "candidate strategies. Causal closed candles, next-candle execution, "
            "one position at a time, conservative stop-first handling. Long and "
            "short candidate counts are both reported; short setups are skipped "
            "in spot execution. Evidence and strategy decisions are cached across "
            "capital/cost scenarios. No production policy changes or orders."
        ),
        "limitations": [
            "Each daily fold resets to the selected balance; aggregate P&L sums independent folds and is not a compounded account curve.",
            "Venue minimum order size, quantity increments, actual account fees and live spread are not modeled.",
            "The conservative cost scenario is illustrative, not a verified Bitfinex quote.",
            "Short candidates are counted but not executed in long-only spot mode.",
            "Strategy candidates are hypotheses; the 30-day window is not sufficient proof of profitability.",
            "The final historical period should remain untouched for a separate validation after research choices are frozen.",
        ],
        "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
