"""Run cached, one-pass BTC/USD research for the existing control and three strategies."""
from __future__ import annotations

import argparse
import json
from dataclasses import replace
from bisect import bisect_right
from datetime import timedelta
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.backtest import BacktestConfig, BacktestSetup, run_backtest
from silent_edge_ai.causal import build_causal_setup_groups
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.pipeline import REQUIRED_TIMEFRAMES, analyze_market
from silent_edge_ai.research_ledger import build_trade_ledger_row, summarize_stop_distance_quartiles, write_trade_ledger
from silent_edge_ai.research_strategies import (
    STRATEGIES, build_focused_setup_builder,
    build_trend_pullback_experiment_builder,
)
from silent_edge_ai.signals import SignalAction
from silent_edge_ai.validation import chronological_holdout_split, chronological_walk_forward_splits

TIMEFRAMES = ("5m", "15m", "1h", "4h")
DURATIONS = {
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
}
CONTROL = "existing_pipeline_control"
CANDIDATES = (
    CONTROL, *STRATEGIES,
    "trend_pullback_layered_15r",
    "trend_pullback_layered_20r",
    "trend_pullback_adx20_15r",
    "trend_pullback_adx25_15r",
)


def reserve_development_datasets(
    datasets, *, holdout_days: int = 30, embargo_days: int = 1
):
    """Remove the final holdout and embargo before any strategy analysis."""
    if holdout_days < 1 or embargo_days < 0:
        raise ValueError("holdout_days must be positive and embargo_days non-negative")
    development_5m, embargo_5m, holdout_5m = chronological_holdout_split(
        datasets["5m"].candles,
        holdout_size=288 * holdout_days,
        embargo_size=288 * embargo_days,
    )
    development_end = development_5m[-1].timestamp + DURATIONS["5m"]
    development = {}
    for timeframe, dataset in datasets.items():
        candles = tuple(
            candle for candle in dataset.candles
            if candle.timestamp + DURATIONS[timeframe] <= development_end
        )
        if not candles:
            raise ValueError(f"No development candles remain for {timeframe}")
        development[timeframe] = replace(dataset, candles=candles)
    reservation = {
        "status": "QUARANTINED_PREVIOUSLY_EXPOSED_NOT_USED_IN_THIS_RUN",
        "holdout_days": holdout_days,
        "holdout_candles": len(holdout_5m),
        "holdout_start_utc": holdout_5m[0].timestamp.isoformat(),
        "holdout_end_utc": (holdout_5m[-1].timestamp + DURATIONS["5m"]).isoformat(),
        "embargo_days": embargo_days,
        "embargo_candles": len(embargo_5m),
        "embargo_start_utc": embargo_5m[0].timestamp.isoformat() if embargo_5m else None,
        "embargo_end_utc": (embargo_5m[-1].timestamp + DURATIONS["5m"]).isoformat() if embargo_5m else None,
        "development_end_utc": development_end.isoformat(),
    }
    return development, reservation


def _fold_metrics(setups, result) -> dict:
    trades = result.trades
    wins = sum(trade.net_pnl > 0 for trade in trades)
    losses = sum(trade.net_pnl <= 0 for trade in trades)
    gross_profit = sum(trade.net_pnl for trade in trades if trade.net_pnl > 0)
    gross_loss = -sum(trade.net_pnl for trade in trades if trade.net_pnl < 0)
    return {
        "setups": len(setups),
        "buy_setups": sum(setup.direction == 1 for setup in setups),
        "sell_setups": sum(setup.direction == -1 for setup in setups),
        "executed_trades": len(trades),
        "wins": wins,
        "losses": losses,
        "win_rate_percent": 100 * wins / len(trades) if trades else None,
        "profit_factor": gross_profit / gross_loss if gross_loss else None,
        "gross_profit_usd": gross_profit,
        "gross_loss_usd": gross_loss,
        "execution_costs_usd": sum(trade.costs for trade in trades),
        "net_profit_loss_usd": sum(trade.net_pnl for trade in trades),
        "ending_balance_usd": result.final_equity,
        "max_drawdown_percent": 100 * result.max_drawdown,
        "expectancy_r": result.expectancy if trades else None,
        "daily_drawdown_halts": result.daily_drawdown_halts,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test-days", type=int, default=30)
    parser.add_argument("--history-candles", type=int, default=500)
    parser.add_argument("--holdout-days", type=int, default=30)
    parser.add_argument("--embargo-days", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.test_days <= 90:
        raise SystemExit("--test-days must be between 1 and 90")
    if args.history_candles < 250:
        raise SystemExit("--history-candles must be at least 250")
    if args.holdout_days < 1 or args.embargo_days < 0:
        raise SystemExit("--holdout-days must be positive and --embargo-days non-negative")

    datasets = {
        timeframe: combine_archive_reports((import_ohlcvt_csv(
            args.archive_dir / f"BTCUSD_{timeframe}.csv",
            symbol="BTC/USD",
            timeframe=timeframe,
        ),))
        for timeframe in TIMEFRAMES
    }
    manifest = json.loads((args.archive_dir / "manifest.json").read_text(encoding="utf-8"))
    if (
        manifest.get("provider") != "Bitfinex public REST API"
        or manifest.get("market") != "BTC/USD spot (tBTCUSD)"
    ):
        raise ValueError("Expected the verified Bitfinex BTC/USD archive")

    datasets, reservation = reserve_development_datasets(
        datasets, holdout_days=args.holdout_days, embargo_days=args.embargo_days
    )
    count = datasets["5m"].candle_count
    test_candles = 288 * args.test_days
    if count <= test_candles + 200:
        raise ValueError("Insufficient 5m history for requested out-of-sample window")
    partitions = chronological_walk_forward_splits(
        datasets["5m"].candles,
        initial_train_size=count - test_candles,
        test_size=288,
    )

    # Shared caches are populated only during candidate generation. Each
    # decision is analyzed once, then reused by the control and all strategies.
    analysis_cache = {}
    setup_cache = {}
    strategy_builders = {
        name: build_focused_setup_builder(
            name,
            symbol="BTC/USD",
            category=MarketCategory.CRYPTO,
            analysis_cache=analysis_cache,
            setup_cache=setup_cache,
        )
        for name in STRATEGIES
    }

    pullback_experiments = {
        "trend_pullback_layered_15r": (1.5, None),
        "trend_pullback_layered_20r": (2.0, None),
        "trend_pullback_adx20_15r": (1.5, 20.0),
        "trend_pullback_adx25_15r": (1.5, 25.0),
    }
    pullback_builders = {
        name: build_trend_pullback_experiment_builder(
            name=name,
            target_r=target_r,
            adx_threshold=adx_threshold,
            analysis_cache=analysis_cache,
            setup_cache=setup_cache,
        )
        for name, (target_r, adx_threshold) in pullback_experiments.items()
    }

    def build_all(decision_time, visible):
        if any(not visible[timeframe] for timeframe in REQUIRED_TIMEFRAMES):
            return {}
        analysis = analysis_cache.get(decision_time)
        if analysis is None:
            analysis = analyze_market(
                symbol="BTC/USD",
                category=MarketCategory.CRYPTO,
                candles_by_timeframe=visible,
            )
            analysis_cache[decision_time] = analysis
        signal = analysis.signal
        control_setup = None
        if (
            signal.action in (SignalAction.BUY, SignalAction.SELL)
            and signal.stop_loss is not None
            and signal.take_profit_2 is not None
        ):
            control_setup = BacktestSetup(
                decision_time,
                1 if signal.action is SignalAction.BUY else -1,
                signal.stop_loss,
                signal.take_profit_2,
            )
        candidates = {CONTROL: control_setup}
        candidates.update({
            name: builder(decision_time, visible)
            for name, builder in strategy_builders.items()
        })
        candidates.update({
            name: builder(decision_time, visible)
            for name, builder in pullback_builders.items()
        })
        return candidates

    close_times = {
        timeframe: tuple(
            candle.timestamp + DURATIONS[timeframe]
            for candle in dataset.candles
        )
        for timeframe, dataset in datasets.items()
    }
    cost_scenarios = {
        "frictionless_reference": (0.0, 0.0, 0.0),
        "conservative_stress": (20.0, 0.0005, 0.0010),
    }
    results = []
    ledger_rows = []
    for partition in partitions:
        test_start = partition.testing[0].timestamp
        test_end = partition.testing[-1].timestamp + DURATIONS["5m"]
        histories = {
            timeframe: dataset.candles[
                :bisect_right(close_times[timeframe], test_end)
            ]
            for timeframe, dataset in datasets.items()
        }
        candidate_streams = build_causal_setup_groups(
            histories,
            build_all,
            decision_start_time=test_start,
            decision_end_time=test_end,
            max_history_candles=args.history_candles,
        )
        for candidate in CANDIDATES:
            setups = candidate_streams.get(candidate, ())
            for balance in (10.0, 50.0):
                for cost_name, (spread, slippage, commission) in cost_scenarios.items():
                    for execution_mode, spot_only_cash in (
                        ("LONG_ONLY_CASH_CAPPED_SPOT", True),
                        ("SHORT_ENABLED_UNCAPPED_RESEARCH_PROXY", False),
                    ):
                        config = BacktestConfig(
                            initial_equity=balance,
                            risk_fraction=0.01,
                            spread_price=spread,
                            slippage_fraction=slippage,
                            commission_fraction_per_side=commission,
                            daily_drawdown_limit=0.02,
                            spot_only_cash=spot_only_cash,
                        )
                        simulation = run_backtest(partition.testing, setups, config)
                        local_ledger = []
                        equity_before = balance
                        for trade_number, trade in enumerate(simulation.trades, start=1):
                            ledger_row = build_trade_ledger_row(
                                trade,
                                trade_id=(
                                    f"{candidate}|{execution_mode}|{balance:g}|{cost_name}|"
                                    f"fold-{partition.fold_number}|trade-{trade_number}"
                                ),
                                fold_id=partition.fold_number,
                                candidate=candidate,
                                execution_mode=execution_mode,
                                starting_balance=balance,
                                equity_before=equity_before,
                                cost_scenario=cost_name,
                                candles=partition.testing,
                                risk_fraction=config.risk_fraction,
                                spread_price=config.spread_price,
                                slippage_fraction=config.slippage_fraction,
                            )
                            local_ledger.append(ledger_row)
                            equity_before += trade.net_pnl
                        if len(local_ledger) != len(simulation.trades):
                            raise AssertionError("Trade ledger count does not reconcile to simulator")
                        ledger_net = sum(row["net_pnl_usd"] for row in local_ledger)
                        simulator_net = sum(trade.net_pnl for trade in simulation.trades)
                        if abs(ledger_net - simulator_net) > max(1e-8, abs(simulator_net) * 1e-9):
                            raise AssertionError("Trade ledger PnL does not reconcile to simulator")
                        ledger_rows.extend(local_ledger)
                        results.append({
                            "candidate": candidate,
                            "execution_mode": execution_mode,
                            "fold": partition.fold_number,
                            "test_start_utc": partition.testing[0].timestamp.isoformat(),
                            "test_end_utc": partition.testing[-1].timestamp.isoformat(),
                            "starting_balance_usd": balance,
                            "cost_scenario": cost_name,
                            "cost_assumptions": {
                                "spread_usd": spread,
                                "slippage_bps": slippage * 10_000,
                                "commission_bps_per_side": commission * 10_000,
                                "note": "Illustrative stress assumptions, not verified Bitfinex quotes.",
                            },
                            **_fold_metrics(setups, simulation),
                        })

    summary = {}
    for candidate in CANDIDATES:
        for execution_mode in (
            "LONG_ONLY_CASH_CAPPED_SPOT",
            "SHORT_ENABLED_UNCAPPED_RESEARCH_PROXY",
        ):
            for balance in (10.0, 50.0):
                for cost_name in cost_scenarios:
                    rows = [
                        row for row in results
                        if row["candidate"] == candidate
                        and row["execution_mode"] == execution_mode
                        and row["starting_balance_usd"] == balance
                        and row["cost_scenario"] == cost_name
                    ]
                    trades = sum(row["executed_trades"] for row in rows)
                    wins = sum(row["wins"] for row in rows)
                    losses = sum(row["losses"] for row in rows)
                    gross_profit = sum(row["gross_profit_usd"] for row in rows)
                    gross_loss = sum(row["gross_loss_usd"] for row in rows)
                    summary[f"{candidate}|{execution_mode}|{balance:g}|{cost_name}"] = {
                        "folds": len(rows),
                        "setups": sum(row["setups"] for row in rows),
                        "buy_setups": sum(row["buy_setups"] for row in rows),
                        "sell_setups": sum(row["sell_setups"] for row in rows),
                        "executed_trades": trades,
                        "wins": wins,
                        "losses": losses,
                        "win_rate_percent": 100 * wins / trades if trades else None,
                        "profit_factor": gross_profit / gross_loss if gross_loss else None,
                        "gross_profit_usd": gross_profit,
                        "gross_loss_usd": gross_loss,
                        "execution_costs_usd": sum(row["execution_costs_usd"] for row in rows),
                        "net_profit_loss_usd_sum_of_independent_folds": sum(
                            row["net_profit_loss_usd"] for row in rows
                        ),
                        "positive_folds": sum(row["net_profit_loss_usd"] > 0 for row in rows),
                        "worst_fold_drawdown_percent": max(
                            (row["max_drawdown_percent"] for row in rows), default=0.0
                        ),
                        "expectancy_r_mean_of_folds": (
                            sum(row["expectancy_r"] or 0.0 for row in rows) / len(rows)
                            if rows else None
                        ),
                        "daily_drawdown_halts": sum(row["daily_drawdown_halts"] for row in rows),
                        "warning": "Each daily fold resets capital; aggregate P&L is not a compounded live curve.",
                    }

    stop_distance_quartiles = summarize_stop_distance_quartiles(ledger_rows)
    write_trade_ledger(args.output.parent, ledger_rows, stop_distance_quartiles)

    payload = {
        "status": "COMPLETED",
        "market": "BTC/USD spot (tBTCUSD)",
        "provider": "Bitfinex public REST API",
        "test_days": args.test_days,
        "test_candles": test_candles,
        "development_window": {
            "start_utc": datasets["5m"].first_timestamp.isoformat(),
            "end_utc": (datasets["5m"].last_timestamp + DURATIONS["5m"]).isoformat(),
        },
        "reserved_final_holdout": reservation,
        "candidate_strategies": list(CANDIDATES),
        "execution_modes": [
            "LONG_ONLY_CASH_CAPPED_SPOT",
            "SHORT_ENABLED_UNCAPPED_RESEARCH_PROXY",
        ],
        "risk_fraction": 0.01,
        "daily_drawdown_limit": 0.02,
        "analysis_cache_decisions": len(analysis_cache),
        "strategy_decisions_cached": len(setup_cache),
        "trade_ledger": {
            "rows": len(ledger_rows),
            "csv": "trade-ledger.csv",
            "json": "trade-ledger.json",
            "stop_distance_quartiles": "stop-distance-quartiles.json",
            "accounting": (
                "Gross return is reconstructed before spread, slippage and commission. "
                "Net return reconciles to the unchanged simulator trade PnL. "
                "Initial dollar risk is equity immediately before each executed trade times risk_fraction. "
                "The spot cash cap can reduce actual exposure without changing the nominal 1R risk budget."
            ),
            "limitations": [
                "Stop-distance quartiles are computed within candidate, execution mode, starting balance and cost scenario.",
                "Spread, slippage and commission are reported separately; commission is the simulator's recorded round-trip cost.",
                "The existing simulator's exit labels are normalized to TP, SL, DAILY_DD and EOD while retaining the original detail.",
            ],
        },
        "method": (
            "One causal analysis pass per closed 5m decision candle emits the "
            "existing pipeline control, three independent research strategies, and four isolated trend-pullback ablations. "
            "The same candidate streams are reused for both account balances and "
            "both cost scenarios. The layered pullback candidates use 15m EMA20 touch, EMA50 invalidation, 5m close-through confirmation, swing/0.2 ATR stops, 1.5R or 2R targets, and optional 1h ADX >=20/25. CHOCH, BOS, liquidity sweeps, displacement, FVG, "
            "candlesticks, chart patterns, sessions and support/resistance remain "
            "in the shared analysis. No production policy changes or orders."
        ),
        "structure_features_preserved": [
            "BOS", "CHOCH", "confirmed swing highs/lows", "liquidity sweeps",
            "displacement", "fair value gaps", "support/resistance",
        ],
        "limitations": [
            "Each daily fold resets to the selected balance; aggregate P&L sums independent folds and is not a compounded account curve.",
            "Venue minimum order size, quantity increments, actual account fees and live spread are not modeled.",
            "The conservative cost scenario is illustrative, not a verified Bitfinex quote.",
            "The short-enabled proxy permits both directions and does not model margin limits, borrow availability, funding, liquidation, or venue-specific derivatives execution; it is diagnostic only and cannot establish tradable short performance.",
            "Strategy candidates are hypotheses; the 90 daily folds are dependent observations, not 90 independent regimes.",
            "Trend-pullback ablations are research-only variants, not a replacement for the three core strategies.",
            "The final historical block and preceding embargo are excluded from this run; the block was exposed by an earlier experiment and is not a pristine final holdout.",
        ],
        "summary": summary,
        "fold_results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
