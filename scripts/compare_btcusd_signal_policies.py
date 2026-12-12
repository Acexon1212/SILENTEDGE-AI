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
from datetime import timedelta
from pathlib import Path
from statistics import median

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.signals import SIGNAL_CONFIGS, EvidenceGroup
from silent_edge_ai.strategy_experiments import run_strategy_experiments
from silent_edge_ai.validation import (
    chronological_holdout_split,
    probability_of_backtest_overfitting,
)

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


def _reserve_final_holdout(dataset, *, holdout_size: int, embargo_size: int):
    """Return a development-only dataset plus excluded embargo and holdout."""
    development, embargo, holdout = chronological_holdout_split(
        dataset.candles,
        holdout_size=holdout_size,
        embargo_size=embargo_size,
    )
    return replace(dataset, candles=development), embargo, holdout


def _cscv_pbo_summary(variants, *, breakeven_variants=()) -> dict:
    """Apply CSCV to aligned per-fold returns for every tested policy variant."""
    returns_by_strategy = {}
    expected_windows = None
    for item, suffix in (
        [(item, "") for item in variants]
        + [(item, "_breakeven_after_1r") for item in breakeven_variants]
    ):
        folds = item.report.folds
        windows = tuple((fold.testing_start, fold.testing_end) for fold in folds)
        if expected_windows is None:
            expected_windows = windows
        elif windows != expected_windows:
            raise ValueError("CSCV variants must share identical chronological test folds")
        returns_by_strategy[f"{item.name}{suffix}"] = tuple(
            (fold.result.final_equity / fold.result.initial_equity) - 1.0
            for fold in folds
        )
    if len(returns_by_strategy) < 2:
        return {"status": "NOT_ENOUGH_VARIANTS"}
    observation_count = len(next(iter(returns_by_strategy.values())))
    slice_count = min(8, observation_count if observation_count % 2 == 0 else observation_count - 1)
    if slice_count < 2:
        return {"status": "NOT_ENOUGH_FOLDS"}
    return {
        "status": "COMPUTED",
        "return_observation": "Independent daily-fold net return; each fold resets to the same initial equity.",
        **probability_of_backtest_overfitting(
            returns_by_strategy,
            number_of_slices=slice_count,
        ),
    }


def _setup_reconciliation(folds, trades) -> dict:
    """Reconcile proposed setups, executed trades, R units and dollar PnL."""
    audits = [
        audit
        for fold in folds
        for audit in fold.result.setup_audit
    ]
    reported_setups = sum(fold.setups_count for fold in folds)
    executed_audits = sum(audit.outcome == "EXECUTED" for audit in audits)
    ledger_net_pnl = sum(trade.net_pnl for trade in trades)
    fold_net_pnl = sum(
        fold.result.final_equity - fold.result.initial_equity
        for fold in folds
    )
    mean_fold_expectancy = (
        sum(fold.result.expectancy for fold in folds) / len(folds)
        if folds else None
    )
    mean_trade_r = (
        sum(trade.r_multiple for trade in trades) / len(trades)
        if trades else None
    )
    return {
        "reported_setups": reported_setups,
        "setup_audit_rows": len(audits),
        "setup_audit_matches_reported_setups": len(audits) == reported_setups,
        "setup_outcome_counts": dict(sorted(
            Counter(audit.reason for audit in audits).items()
        )),
        "unexecuted_setup_audit": [
            {
                "signal_time_utc": audit.signal_time.isoformat(),
                "direction": audit.direction,
                "reason": audit.reason,
                "entry_time_utc": (
                    audit.entry_time.isoformat() if audit.entry_time else None
                ),
            }
            for audit in audits if audit.outcome == "SKIPPED"
        ],
        "executed_setup_audits": executed_audits,
        "recorded_trades": len(trades),
        "executed_audit_matches_recorded_trades": executed_audits == len(trades),
        "trade_ledger": [
            {
                "signal_time_utc": trade.signal_time.isoformat(),
                "entry_time_utc": trade.entry_time.isoformat(),
                "exit_time_utc": trade.exit_time.isoformat(),
                "direction": trade.direction,
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "stop_price": trade.stop_price,
                "target_price": trade.target_price,
                "quantity": trade.quantity,
                "risk_budget_usd": trade.risk_budget_usd,
                "modeled_stop_risk_usd": trade.modeled_stop_risk_usd,
                "cash_capped": trade.cash_capped,
                "gross_pnl_usd": trade.gross_pnl,
                "costs_usd": trade.costs,
                "net_pnl_usd": trade.net_pnl,
                "nominal_r_multiple": trade.r_multiple,
                "effective_r_multiple": trade.effective_r_multiple,
                "exit_reason": trade.exit_reason,
            }
            for trade in trades
        ],
        "net_pnl_usd_from_trade_ledger": ledger_net_pnl,
        "net_pnl_usd_from_fold_equity_changes": fold_net_pnl,
        "trade_pnl_reconciliation_delta_usd": ledger_net_pnl - fold_net_pnl,
        "nominal_r_sum_from_trade_ledger": sum(
            trade.r_multiple for trade in trades
        ),
        "mean_trade_nominal_r": mean_trade_r,
        "mean_fold_expectancy_r_including_zero_trade_folds": mean_fold_expectancy,
        "mean_trade_vs_mean_fold_expectancy_delta_r": (
            mean_trade_r - mean_fold_expectancy
            if mean_trade_r is not None and mean_fold_expectancy is not None
            else None
        ),
        "effective_r_sum_from_trade_ledger": sum(
            trade.effective_r_multiple for trade in trades
        ),
        "nominal_risk_budget_sum_usd": sum(
            trade.risk_budget_usd for trade in trades
        ),
        "modeled_stop_risk_sum_usd": sum(
            trade.modeled_stop_risk_usd for trade in trades
        ),
        "cash_capped_trade_count": sum(trade.cash_capped for trade in trades),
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
        "setup_reconciliation": _setup_reconciliation(result.report.folds, trades),
        "folds": folds,
    }


def _directional_side_metrics(trades) -> dict:
    """Return independently grouped BUY/SELL outcome diagnostics."""
    output = {}
    for direction, label in ((1, "BUY"), (-1, "SELL")):
        side_trades = [trade for trade in trades if trade.direction == direction]
        winners_r = sum(trade.r_multiple for trade in side_trades if trade.r_multiple > 0)
        losers_r = -sum(trade.r_multiple for trade in side_trades if trade.r_multiple < 0)
        output[label] = {
            "trades": len(side_trades),
            "win_rate": sum(trade.r_multiple > 0 for trade in side_trades) / len(side_trades)
            if side_trades else 0.0,
            "profit_factor_r": winners_r / losers_r if losers_r > 0 else None,
            "expectancy_r": sum(trade.r_multiple for trade in side_trades) / len(side_trades)
            if side_trades else 0.0,
            "net_r": sum(trade.r_multiple for trade in side_trades),
            "exit_reasons": dict(sorted(Counter(trade.exit_reason for trade in side_trades).items())),
        }
    return output


def _trade_context_diagnostics(trades, candles, analysis_cache) -> dict:
    """Attach causal indicator/structure context and OHLC excursion to each trade."""
    candle_indices = {candle.timestamp: index for index, candle in enumerate(candles)}
    details = []
    for trade in trades:
        analysis = analysis_cache.get(trade.signal_time)
        start = candle_indices.get(trade.entry_time)
        end = candle_indices.get(trade.exit_time)
        risk_price = abs(trade.entry_price - trade.stop_price)
        mfe_r = mae_r = bars_held = None
        if start is not None and end is not None and end >= start and risk_price > 0:
            path = candles[start:end + 1]
            if trade.direction == 1:
                mfe_r = max(0.0, max(candle.high for candle in path) - trade.entry_price) / risk_price
                mae_r = max(0.0, trade.entry_price - min(candle.low for candle in path)) / risk_price
            else:
                mfe_r = max(0.0, trade.entry_price - min(candle.low for candle in path)) / risk_price
                mae_r = max(0.0, max(candle.high for candle in path) - trade.entry_price) / risk_price
            bars_held = len(path)

        timeframe_context = {}
        structure_context = {}
        if analysis is not None:
            for timeframe in TIMEFRAMES:
                evidence = analysis.timeframes.get(timeframe)
                if evidence is not None:
                    timeframe_context[timeframe] = {
                        "close": evidence.latest_close,
                        "direction": evidence.direction,
                        "ema_20": evidence.ema_20,
                        "ema_50": evidence.ema_50,
                        "ema_200": evidence.ema_200,
                        "rsi": evidence.rsi,
                        "macd_histogram": evidence.macd_histogram,
                        "roc": evidence.roc,
                        "atr": evidence.atr,
                        "bollinger_width": evidence.bollinger_width,
                        "relative_volume": evidence.relative_volume,
                        "session_vwap": evidence.session_vwap,
                    }
                structure = getattr(analysis, f"structure_{timeframe}")
                structure_context[timeframe] = [
                    {
                        "kind": event.kind,
                        "direction": event.direction,
                        "price": event.price,
                        "time_utc": event.time.isoformat(),
                    }
                    for event in structure.events[-4:]
                ]
            five = analysis.timeframes.get("5m")
            stop_distance_atr = (
                risk_price / five.atr
                if five is not None and five.atr is not None and five.atr > 0
                else None
            )
            signal_action = analysis.signal.action.value
            setup_status = analysis.setup_sequence_status
            signal_reasons = list(analysis.signal.reasons)
            fvg_context = [
                {
                    "direction": gap.direction,
                    "lower": gap.lower,
                    "upper": gap.upper,
                    "time_utc": gap.time.isoformat(),
                }
                for gap in analysis.structure_5m.fair_value_gaps[-3:]
            ]
        else:
            stop_distance_atr = None
            signal_action = None
            setup_status = None
            signal_reasons = []
            fvg_context = []

        unit_risk = risk_price * trade.quantity
        details.append({
            "signal_time_utc": trade.signal_time.isoformat(),
            "direction": "BUY" if trade.direction == 1 else "SELL",
            "entry_time_utc": trade.entry_time.isoformat(),
            "exit_time_utc": trade.exit_time.isoformat(),
            "entry_price": trade.entry_price,
            "exit_price": trade.exit_price,
            "stop_price": trade.stop_price,
            "target_price": trade.target_price,
            "exit_reason": trade.exit_reason,
            "existing_backtest_r_multiple": trade.r_multiple,
            "gross_price_r_multiple": trade.gross_pnl / unit_risk if unit_risk > 0 else None,
            "costs_r_multiple": trade.costs / unit_risk if unit_risk > 0 else None,
            "stop_distance_atr": stop_distance_atr,
            "maximum_favourable_excursion_r": mfe_r,
            "maximum_adverse_excursion_r": mae_r,
            "bars_held": bars_held,
            "signal_action_at_decision": signal_action,
            "setup_sequence_status": setup_status,
            "timeframe_context": timeframe_context,
            "recent_structure_events": structure_context,
            "recent_5m_fvgs": fvg_context,
            "signal_reasons": signal_reasons,
            "analysis_context_available": analysis is not None,
        })

    def median_for(rows, field):
        values = [item[field] for item in rows if item[field] is not None]
        return median(values) if values else None

    by_direction = {}
    for label in ("BUY", "SELL"):
        side = [item for item in details if item["direction"] == label]
        by_direction[label] = {
            "trades": len(side),
            "trades_with_analysis_context": sum(item["analysis_context_available"] for item in side),
            "median_stop_distance_atr": median_for(side, "stop_distance_atr"),
            "median_mfe_r": median_for(side, "maximum_favourable_excursion_r"),
            "median_mae_r": median_for(side, "maximum_adverse_excursion_r"),
            "median_bars_held": median_for(side, "bars_held"),
            "median_costs_r": median_for(side, "costs_r_multiple"),
        }
    return {
        "method": (
            "OHLC-based MFE/MAE from the next-candle entry through the recorded exit candle. "
            "Intrabar path is unknown; simulator stop-first handling is unchanged. "
            "Indicator context is the closed-candle analysis snapshot at signal_time."
        ),
        "by_direction": by_direction,
        "trades": details,
    }


def summarize_directional_variant(
    result, *, candles=None, analysis_cache=None, include_trade_details=False
) -> dict:
    """Summarize both price directions in R units, not account dollars."""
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
            "buy_setups": fold.buy_setups_count,
            "sell_setups": fold.sell_setups_count,
            "trades": len(fold_trades),
            "buy_trades": sum(trade.direction == 1 for trade in fold_trades),
            "sell_trades": sum(trade.direction == -1 for trade in fold_trades),
            "win_rate": fold.result.win_rate,
            "expectancy_r": fold.result.expectancy,
            "profit_factor_r": fold.result.profit_factor,
            "daily_drawdown_halts": fold.result.daily_drawdown_halts,
        })

    ordered = sorted(trades, key=lambda trade: trade.exit_time)
    winners_r = sum(trade.r_multiple for trade in ordered if trade.r_multiple > 0)
    losers_r = -sum(trade.r_multiple for trade in ordered if trade.r_multiple < 0)
    # Walk-forward folds reset their paper account independently; calculate
    # drawdown inside each fold and report the worst fold, not a stitched curve.
    fold_drawdowns_r = []
    for fold in result.report.folds:
        cumulative_r = 0.0
        peak_r = 0.0
        drawdown_r = 0.0
        for trade in sorted(fold.result.trades, key=lambda item: item.exit_time):
            cumulative_r += trade.r_multiple
            peak_r = max(peak_r, cumulative_r)
            drawdown_r = max(drawdown_r, peak_r - cumulative_r)
        fold_drawdowns_r.append(drawdown_r)
    max_drawdown_r = max(fold_drawdowns_r, default=0.0)

    summary = {
        "name": result.name,
        "sample_status": result.sample_status,
        "fold_count": result.fold_count,
        "positive_folds": result.positive_folds,
        "by_direction": _directional_side_metrics(ordered),
        "total_setups": sum(fold["setups"] for fold in folds),
        "buy_setups": sum(fold["buy_setups"] for fold in folds),
        "sell_setups": sum(fold["sell_setups"] for fold in folds),
        "total_trades": len(ordered),
        "buy_trades": sum(trade.direction == 1 for trade in ordered),
        "sell_trades": sum(trade.direction == -1 for trade in ordered),
        "win_rate": sum(trade.r_multiple > 0 for trade in ordered) / len(ordered) if ordered else 0.0,
        "profit_factor_r": winners_r / losers_r if losers_r > 0 else None,
        "expectancy_r": sum(trade.r_multiple for trade in ordered) / len(ordered) if ordered else 0.0,
        "net_r": sum(trade.r_multiple for trade in ordered),
        "max_drawdown_r": max_drawdown_r,
        "setup_reconciliation": _setup_reconciliation(result.report.folds, ordered),
        "folds": folds,
    }
    if include_trade_details and candles is not None and analysis_cache is not None:
        summary["trade_context_diagnostics"] = _trade_context_diagnostics(
            ordered, candles, analysis_cache
        )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test-days", type=int, default=30)
    parser.add_argument("--holdout-days", type=int, default=30)
    parser.add_argument("--embargo-days", type=int, default=1)
    parser.add_argument("--history-candles", type=int, default=500)
    args = parser.parse_args()
    if not 1 <= args.test_days <= 90:
        raise SystemExit("--test-days must be between 1 and 90")
    if not 1 <= args.holdout_days <= 365:
        raise SystemExit("--holdout-days must be between 1 and 365")
    if not 0 <= args.embargo_days <= 30:
        raise SystemExit("--embargo-days must be between 0 and 30")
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
    test_candles = CANDLES_PER_DAY * args.test_days
    holdout_size = CANDLES_PER_DAY * args.holdout_days
    embargo_size = CANDLES_PER_DAY * args.embargo_days
    selection_5m, embargo_candles, final_holdout_candles = _reserve_final_holdout(
        datasets["5m"],
        holdout_size=holdout_size,
        embargo_size=embargo_size,
    )
    development_count = selection_5m.candle_count
    if development_count <= test_candles + 200:
        raise ValueError("Insufficient development history before the reserved final holdout")
    selection_datasets = dict(datasets)
    selection_datasets["5m"] = selection_5m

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
                selection_datasets,
                category=MarketCategory.CRYPTO,
                backtest_config=backtest_config,
                variants=variants,
                initial_train_size=development_count - test_candles,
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
                "cscv_pbo": _cscv_pbo_summary(report.variants),
            })
    # A second pass scores BUY and SELL price paths symmetrically. It reports
    # only R-multiples: it is not a broker short-sale, leverage, or margin model.
    directional_scenario_results = []
    directional_reference_equity = 10_000.0
    for scenario_name, (spread, slippage, commission) in cost_scenarios.items():
        directional_config = BacktestConfig(
            initial_equity=directional_reference_equity,
            risk_fraction=0.01,
            spread_price=spread,
            slippage_fraction=slippage,
            commission_fraction_per_side=commission,
            daily_drawdown_limit=0.02,
            spot_only_cash=False,
        )
        directional_report = run_strategy_experiments(
            selection_datasets,
            category=MarketCategory.CRYPTO,
            backtest_config=directional_config,
            variants=variants,
            initial_train_size=development_count - test_candles,
            test_size=CANDLES_PER_DAY,
            minimum_trades_for_sample_review=30,
            minimum_folds_for_sample_review=3,
            max_history_candles=args.history_candles,
            analysis_cache=shared_analysis_cache,
        )
        directional_variants = [
            summarize_directional_variant(
                item,
                candles=datasets["5m"].candles,
                analysis_cache=shared_analysis_cache,
                include_trade_details=(
                    scenario_name == "frictionless_reference"
                    and item.name == "sm_optional_score_70_tp2_2r"
                ),
            )
            for item in directional_report.variants
        ]

        # Exit-only challenger: identical signal rules, entries, stops, sizing,
        # data folds and costs; only the protective stop changes after +1R.
        # The trigger candle cannot also stop the trade at breakeven because
        # OHLC does not reveal intrabar path; the moved stop starts next candle.
        breakeven_config = replace(directional_config, breakeven_trigger_r=1.0)
        breakeven_report = run_strategy_experiments(
            selection_datasets,
            category=MarketCategory.CRYPTO,
            backtest_config=breakeven_config,
            variants=variants,
            initial_train_size=development_count - test_candles,
            test_size=CANDLES_PER_DAY,
            minimum_trades_for_sample_review=30,
            minimum_folds_for_sample_review=3,
            max_history_candles=args.history_candles,
            analysis_cache=shared_analysis_cache,
        )
        breakeven_variants = []
        for item in breakeven_report.variants:
            summary = summarize_directional_variant(item)
            summary["name"] = f"{item.name}_breakeven_after_1r"
            summary["exit_management"] = "Move stop to entry after +1R; effective next candle."
            breakeven_variants.append(summary)

        directional_scenario_results.append({
            "scenario": scenario_name,
            "assumptions": {
                "quoted_spread_usd": spread,
                "slippage_fraction": slippage,
                "commission_fraction_per_side": commission,
                "assumption_note": "Illustrative cost stress, not a verified Bitfinex quote.",
            },
            "variants": directional_variants + breakeven_variants,
            "cscv_pbo": _cscv_pbo_summary(
                directional_report.variants,
                breakeven_variants=breakeven_report.variants,
            ),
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
    structure_event_diagnostics = {}
    for timeframe in TIMEFRAMES:
        event_counts = Counter(
            f"{event.kind}:{event.direction}"
            for analysis in analyses
            for event in getattr(analysis, f"structure_{timeframe}").events
        )
        structure_event_diagnostics[timeframe] = dict(sorted(event_counts.items()))
    evidence_vote_diagnostics = {
        group.value: dict(sorted(Counter(
            "UNAVAILABLE" if analysis.votes.get(group) is None
            else str(analysis.votes.get(group))
            for analysis in analyses
        ).items()))
        for group in EvidenceGroup
    }
    # Split the 4H trend gate into its independent components. Values are
    # {-1, 0, 1, None}; None means unavailable, while 0 means a measured
    # neutral/conflicting state. This avoids conflating missing structure with
    # a bearish or neutral market.
    higher_timeframe_gate_fields = (
        "four_hour_ema_direction",
        "four_hour_swing_direction",
        "four_hour_combined_direction",
        "one_hour_ema_direction",
        "final_context_direction",
    )
    higher_timeframe_gate_diagnostics = {
        field: dict(sorted(Counter(
            "UNAVAILABLE" if getattr(analysis, field) is None
            else str(getattr(analysis, field))
            for analysis in analyses
        ).items()))
        for field in higher_timeframe_gate_fields
    }
    four_hour_gate_cross_diagnostics = dict(sorted(Counter(
        (
            "UNAVAILABLE" if analysis.four_hour_ema_direction is None else str(analysis.four_hour_ema_direction),
            "UNAVAILABLE" if analysis.four_hour_swing_direction is None else str(analysis.four_hour_swing_direction),
        )
        for analysis in analyses
    ).items(), key=lambda item: item[0]))
    payload = {
        "status": "COMPLETED",
        "setup_sequence_diagnostics": dict(sorted(sequence_diagnostics.items())),
        "signal_action_diagnostics": dict(sorted(signal_action_diagnostics.items())),
        "smart_money_status_diagnostics": dict(sorted(smart_money_status_diagnostics.items())),
        "smart_money_reason_diagnostics": dict(sorted(smart_money_reason_diagnostics.items())),
        "signal_wait_reason_diagnostics": dict(sorted(signal_wait_reason_diagnostics.items())),
        "evidence_vote_diagnostics": evidence_vote_diagnostics,
        "higher_timeframe_gate_diagnostics": higher_timeframe_gate_diagnostics,
        "four_hour_ema_vs_swing_cross_diagnostics": [
            {"ema_direction": ema, "swing_direction": swing, "evaluations": count}
            for (ema, swing), count in four_hour_gate_cross_diagnostics.items()
        ],
        "market_structure_vote_semantics": (
            "The market_structure vote is the complete Trend Pullback Continuation trigger state, "
            "not a raw BOS/CHoCH detector status. UNAVAILABLE means the full 4H/1H bias + "
            "15M pullback + later same-direction 5M BOS/CHoCH playbook was not confirmed. "
            "See structure_event_diagnostics for separately counted structure events."
        ),
        "structure_event_diagnostics": {
            "count_semantics": "Event appearances across rolling analysis snapshots; repeated appearances are not deduplicated unique historical events.",
            "by_timeframe": structure_event_diagnostics,
        },
        "directional_r_method": {
            "label": "SYNTHETIC_BIDIRECTIONAL_PRICE_PATH_R_RESEARCH",
            "outputs": "R multiples, win rate, R profit factor, and R drawdown only; no account-dollar performance claim.",
            "entry": "Next 5m candle open after the signal close.",
            "same_candle_stop_target": "STOP_FIRST",
            "position_concurrency": "One position at a time.",
            "margin_or_borrowing": "NOT_MODELED",
            "liquidation_or_short_availability": "NOT_MODELED",
            "execution": "No orders or broker connections; directional outcome research only.",
            "scenarios": directional_scenario_results,
        },
        "market": "BTC/USD spot (tBTCUSD)",
        "provider": "Bitfinex public REST API",
        "test_days": args.test_days,
        "test_candles": test_candles,
        "reserved_final_holdout": {
            "status": "RESERVED_UNTOUCHED_NOT_EVALUATED",
            "holdout_days": args.holdout_days,
            "embargo_days": args.embargo_days,
            "embargo_candles": len(embargo_candles),
            "holdout_candles": len(final_holdout_candles),
            "start_utc": final_holdout_candles[0].timestamp.isoformat(),
            "end_utc": (
                final_holdout_candles[-1].timestamp
                + timedelta(minutes=5)
            ).isoformat(),
            "selection_policy": "No policy variant, exit challenger, or CSCV calculation receives these candles.",
        },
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
            "short_setups": "SKIPPED_IN_SPOT_RESULTS; SCORED_SEPARATELY_IN_DIRECTIONAL_R_RESEARCH",
        },
        "method": "Same causal closed-candle pipeline and identical chronological OOS folds. A final chronological holdout is reserved and excluded from all variant scoring and CSCV selection. The existing spot study remains long-only and cash-capped. A separate symmetric directional R study scores BUY and SELL price paths without reporting account-dollar returns and without claiming broker short executability. Both use next-candle entries and conservative stop-first same-candle handling. Rolling history is bounded to the configured candle count per timeframe. No production rules changed and no orders submitted.",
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
            "The separate directional R study does not model borrowing, margin requirements, short availability, or liquidation; it is not evidence that a SELL setup is executable at a broker.",
            "Historical results do not predict future performance.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
