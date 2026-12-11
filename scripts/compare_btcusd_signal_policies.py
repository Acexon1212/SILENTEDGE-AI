"""Compare BTC/USD signal policies on identical causal out-of-sample folds.

This is a frictionless diagnostic because no verified Bitfinex execution-cost
schedule has been selected. It never places orders and must not be treated as
tradable performance.
"""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.signals import SIGNAL_CONFIGS, EvidenceGroup
from silent_edge_ai.strategy_experiments import run_strategy_experiments

TIMEFRAMES = ("5m", "15m", "1h", "4h")
CANDLES_PER_DAY = 288


def _financial_metrics(trades, initial_equity: float) -> dict:
    gross_profit = sum(t.gross_pnl for t in trades if t.gross_pnl > 0)
    gross_loss = -sum(t.gross_pnl for t in trades if t.gross_pnl < 0)
    costs = sum(t.costs for t in trades)
    net_pnl = sum(t.net_pnl for t in trades)
    equity = initial_equity
    peak = equity
    max_drawdown_usd = 0.0
    for trade in trades:
        equity += trade.net_pnl
        peak = max(peak, equity)
        max_drawdown_usd = max(max_drawdown_usd, peak - equity)
    return {
        "starting_balance_usd": initial_equity,
        "ending_balance_usd": initial_equity + net_pnl,
        "gross_profit_usd": gross_profit,
        "gross_loss_usd": gross_loss,
        "total_execution_costs_usd": costs,
        "net_profit_loss_usd": net_pnl,
        "return_percent": net_pnl / initial_equity * 100,
        "max_drawdown_usd": max_drawdown_usd,
        "max_drawdown_percent": max_drawdown_usd / initial_equity * 100,
    }


def summarize_variant(result) -> dict:
    folds = []
    trades = []
    for fold in result.report.folds:
        fold_trades = fold.result.trades
        trades.extend(fold_trades)
        folds.append({
            "fold": fold.fold_number,
            "test_start_utc": fold.testing_start.isoformat(),
            "test_end_utc": fold.testing_end.isoformat(),
            "setups": fold.setups_count,
            "trades": len(fold_trades),
            "win_rate": fold.result.win_rate,
            "expectancy_r": fold.result.expectancy,
            "profit_factor": fold.result.profit_factor,
            **_financial_metrics(fold_trades, fold.result.initial_equity),
            "max_drawdown_fraction_from_backtest": fold.result.max_drawdown,
            "daily_drawdown_halts": fold.result.daily_drawdown_halts,
        })
    wins = sum(t.net_pnl > 0 for t in trades)
    metrics = _financial_metrics(trades, 10_000.0)
    return {
        "name": result.name,
        "configuration_fingerprint": result.configuration_fingerprint,
        "sample_status": result.sample_status,
        "fold_count": result.fold_count,
        "positive_folds": result.positive_folds,
        "total_setups": sum(f["setups"] for f in folds),
        "total_trades": len(trades),
        "aggregate_win_rate": wins / len(trades) if trades else 0.0,
        "aggregate_profit_factor": result.profit_factor,
        **metrics,
        "mean_fold_expectancy_r": result.report.mean_fold_expectancy,
        "maximum_fold_drawdown_fraction": max((f["max_drawdown_fraction_from_backtest"] for f in folds), default=0.0),
        "folds": folds,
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
        tf: combine_archive_reports((import_ohlcvt_csv(
            args.archive_dir / f"BTCUSD_{tf}.csv",
            symbol="BTC/USD", timeframe=tf,
        ),))
        for tf in TIMEFRAMES
    }
    manifest = json.loads((args.archive_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("provider") != "Bitfinex public REST API" or manifest.get("market") != "BTC/USD spot (tBTCUSD)":
        raise ValueError("Expected the verified Bitfinex BTC/USD archive")
    count = datasets["5m"].candle_count
    test_candles = CANDLES_PER_DAY * args.test_days
    if count <= test_candles + 200:
        raise ValueError("Insufficient 5m history for requested out-of-sample window")

    baseline = SIGNAL_CONFIGS[MarketCategory.CRYPTO]
    optional_sm = replace(
        baseline,
        required_groups=baseline.required_groups - {EvidenceGroup.SMART_MONEY},
    )
    variants = {
        "baseline_all_required_evidence": None,
        "optional_smart_money_score_70": optional_sm,
        "optional_smart_money_score_65": replace(optional_sm, minimum_signal_score=65),
        "optional_smart_money_score_75": replace(optional_sm, minimum_signal_score=75),
    }
    # Reference capital and 1% risk are research parameters, not user funds.
    # Costs are zero only because a verified venue cost schedule is unavailable.
    backtest_config = BacktestConfig(
        initial_equity=10_000.0,
        risk_fraction=0.01,
        spread_price=0.0,
        slippage_fraction=0.0,
        commission_fraction_per_side=0.0,
        daily_drawdown_limit=0.02,
    )
    report = run_strategy_experiments(
        datasets,
        category=MarketCategory.CRYPTO,
        backtest_config=backtest_config,
        variants=variants,
        initial_train_size=count - test_candles,
        test_size=CANDLES_PER_DAY,
        minimum_trades_for_sample_review=30,
        minimum_folds_for_sample_review=3,
        max_history_candles=args.history_candles,
    )
    payload = {
        "status": "COMPLETED",
        "market": "BTC/USD spot (tBTCUSD)",
        "provider": "Bitfinex public REST API",
        "test_days": args.test_days,
        "test_candles": test_candles,
        "rolling_history_candles_per_timeframe": args.history_candles,
        "archive_manifest": manifest,
        "execution_cost_model": {
            "spread_price": 0.0,
            "slippage_fraction": 0.0,
            "commission_fraction_per_side": 0.0,
            "label": "FRICTIONLESS_DIAGNOSTIC_ONLY",
            "reason": "No verified venue execution-cost schedule selected.",
        },
        "risk_model": {
            "reference_equity_usd": 10000.0,
            "risk_fraction": 0.01,
            "daily_drawdown_limit": 0.02,
            "single_position_backtest": True,
        },
        "method": "Same causal closed-candle pipeline, identical chronological OOS folds, next-candle entries, conservative stop-first same-candle handling. Rolling history is bounded to the configured candle count per timeframe. No production rules changed and no orders submitted.",
        "variants": [summarize_variant(item) for item in report.variants],
        "limitations": [
            "Frictionless results are not tradable performance.",
            "A 30-trade threshold is only a minimum review label, not statistical proof.",
            "Variants were specified before this comparison and are not automatically selected.",
            "The FVG counterfactual from the gate diagnostic is not yet integrated into this trade-outcome comparison.",
            "Historical results do not predict future performance.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
