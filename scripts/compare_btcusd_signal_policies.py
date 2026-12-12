"""Compare BTC/USD signal policies on identical causal out-of-sample folds.

This is a frictionless diagnostic because no verified Bitfinex execution-cost
schedule has been selected. It never places orders and must not be treated as
tradable performance.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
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
    max_drawdown_usd = 0.0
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


def summarize_variant(result, initial_equity: float) -> dict:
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
            "max_drawdown_usd": fold.result.max_drawdown * fold.result.initial_equity,
            "max_drawdown_percent": fold.result.max_drawdown * 100,
            "max_drawdown_fraction_from_backtest": fold.result.max_drawdown,
            "daily_drawdown_halts": fold.result.daily_drawdown_halts,
        })
    wins = sum(t.net_pnl > 0 for t in trades)
    metrics = _financial_metrics(trades, initial_equity)
    # Each daily fold starts from the same reference equity; take the worst
    # fold drawdown rather than stitching independent fold curves together.
    metrics["max_drawdown_usd"] = max(
        (fold.result.max_drawdown * fold.result.initial_equity for fold in result.report.folds),
        default=0.0,
    )
    metrics["max_drawdown_percent"] = metrics["max_drawdown_usd"] / initial_equity * 100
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
        "sm_optional_score_70_tp2_2r": optional_sm,
        "sm_optional_score_65_tp2_2r": replace(optional_sm, minimum_signal_score=65),
        "sm_optional_score_75_tp2_2r": replace(optional_sm, minimum_signal_score=75),
        "sm_optional_score_70_tp2_1_5r": replace(optional_sm, tp2_r_multiple=1.5),
        "sm_optional_score_70_tp2_3r": replace(optional_sm, tp2_r_multiple=3.0),
        "structure_optional_score_70": replace(
            optional_sm,
            required_groups=optional_sm.required_groups - {EvidenceGroup.MARKET_STRUCTURE},
        ),
    }
    # Illustrative sensitivity assumptions, not asserted exchange quotes.
    # Fixed quoted spread is in USD; commission is per side; slippage is a
    # fraction of execution price. Every scenario uses identical OOS folds.
    cost_scenarios = {
        "frictionless_reference": (0.0, 0.0, 0.0),
        "low_cost_stress": (10.0, 0.0002, 0.0005),
        "medium_cost_stress": (20.0, 0.0005, 0.0010),
        "high_cost_stress": (40.0, 0.0010, 0.0010),
    }
    scenario_results = []
    shared_analysis_cache = {}
    capital_scenarios = (10.0, 50.0)
    for initial_equity in capital_scenarios:
        for scenario_name, (spread, slippage, commission) in cost_scenarios.items():
            backtest_config = BacktestConfig(
                initial_equity=initial_equity,
                risk_fraction=0.01,
                spread_price=spread,
                slippage_fraction=slippage,
                commission_fraction_per_side=commission,
                daily_drawdown_limit=0.02,
                spot_only_cash=True,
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
                analysis_cache=shared_analysis_cache,
            )
            scenario_results.append({
                "starting_balance_usd": initial_equity,
                "risk_budget_per_trade_usd": initial_equity * backtest_config.risk_fraction,
                "scenario": scenario_name,
                "assumptions": {
                    "quoted_spread_usd": spread,
                    "slippage_fraction": slippage,
                    "slippage_basis_points": slippage * 10_000,
                    "commission_fraction_per_side": commission,
                    "commission_basis_points_per_side": commission * 10_000,
                    "assumption_note": "Illustrative stress input, not a verified Bitfinex fee or live spread.",
                },
                "variants": [summarize_variant(item, initial_equity) for item in report.variants],
            })
    analyses = tuple(shared_analysis_cache.values())
    sequence_diagnostics = Counter(
        analysis.setup_sequence_status for analysis in analyses
    )
    signal_action_diagnostics = Counter(
        analysis.signal.action.value for analysis in analyses
    )
    smart_money_status_diagnostics = Counter(
        analysis.liquidity_intelligence.status for analysis in analyses
    )
    smart_money_reason_diagnostics = Counter(
        reason for analysis in analyses
        for reason in analysis.liquidity_intelligence.reasons
    )
    signal_wait_reason_diagnostics = Counter(
        reason for analysis in analyses
        for reason in analysis.signal.reasons
        if reason.startswith("WAIT:")
    )
    evidence_vote_diagnostics = {
        group.value: dict(sorted(Counter(
            "UNAVAILABLE" if analysis.votes.get(group) is None
            else str(analysis.votes.get(group))
            for analysis in analyses
        ).items()))
        for group in EvidenceGroup
    }
    payload = {
        "status": "COMPLETED",
        "setup_sequence_diagnostics": dict(sorted(sequence_diagnostics.items())),
        "signal_action_diagnostics": dict(sorted(signal_action_diagnostics.items())),
        "smart_money_status_diagnostics": dict(sorted(smart_money_status_diagnostics.items())),
        "smart_money_reason_diagnostics": dict(sorted(smart_money_reason_diagnostics.items())),
        "signal_wait_reason_diagnostics": dict(sorted(signal_wait_reason_diagnostics.items())),
        "evidence_vote_diagnostics": evidence_vote_diagnostics,
        "market": "BTC/USD spot (tBTCUSD)",
        "provider": "Bitfinex public REST API",
        "test_days": args.test_days,
        "test_candles": test_candles,
        "rolling_history_candles_per_timeframe": args.history_candles,
        "archive_manifest": manifest,
        "execution_cost_model": {
            "label": "ILLUSTRATIVE_COST_STRESS_SCENARIOS",
            "reason": "No verified venue execution-cost schedule selected; scenarios are sensitivities, not exchange quotes.",
            "scenarios": list(cost_scenarios),
        },
        "risk_model": {
            "starting_balances_usd": list(capital_scenarios),
            "risk_fraction": 0.01,
            "daily_drawdown_limit": 0.02,
            "single_position_backtest": True,
            "execution_mode": "LONG_ONLY_CASH_CAPPED_SPOT",
            "short_setups": "SKIPPED",
        },
        "method": "Same causal closed-candle pipeline and identical chronological OOS folds. Long-only spot mode skips SELL setups and caps each BUY quantity at available cash; it never borrows or rounds up to venue minimums. Next-candle entries and conservative stop-first same-candle handling are held constant. Rolling history is bounded to the configured candle count per timeframe. No production rules changed and no orders submitted.",
        "cost_scenarios": scenario_results,
        "limitations": [
            "All cost scenarios are illustrative; none is a verified venue execution-cost schedule.",
            "A 30-trade threshold is only a minimum review label, not statistical proof.",
            "Variants were specified before this comparison and are not automatically selected.",
            "The FVG counterfactual from the gate diagnostic is not yet integrated into this trade-outcome comparison.",
            "Each out-of-sample fold resets to the selected $10 or $50 starting balance; aggregate dollar P&L sums independent fold results and is not a compounded live equity curve.",
            "Minimum order size, minimum notional, venue-specific quantity steps, and account-level fee tiers are not modeled because verified Bitfinex execution constraints have not been supplied.",
            "The $10 and $50 tests use 1% maximum fractional risk ($0.10 and $0.50 respectively); cash caps may reduce actual risk. Venue minimum order sizes and quantity increments remain unmodeled, so executable order status is not established.",
            "Entry timing is held at the existing next-candle rule in this experiment; this run isolates evidence thresholds, structure requirement, and TP2 reward-to-risk. Entry timing requires a separate causal retest-entry experiment.",
            "Historical results do not predict future performance.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
