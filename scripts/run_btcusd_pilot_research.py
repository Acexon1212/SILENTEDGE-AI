"""Validate the real Bitfinex BTC/USD archive and run a small OOS pilot.

The pilot is a diagnostic, not a performance claim. It evaluates a requested
number of consecutive one-day out-of-sample folds, each containing 288
observed 5m candles (gaps may extend elapsed time), using zero execution costs
because no verified cost schedule has been selected. It never places orders.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.dashboard_html import export_experiment_dashboard
from silent_edge_ai.experiment_registry import ExperimentRegistry
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.strategy_experiments import run_strategy_experiments
from silent_edge_ai.validation import chronological_holdout_split

TIMEFRAMES = ("5m", "15m", "1h", "4h")
TEST_CANDLES = 288  # 288 observed 5m candles; gaps may extend elapsed time.
DURATIONS = {"5m": timedelta(minutes=5), "15m": timedelta(minutes=15), "1h": timedelta(hours=1), "4h": timedelta(hours=4)}


def _verify_4h_aggregation(hourly, four_hourly) -> int:
    by_time = {candle.timestamp: candle for candle in hourly}
    checked = 0
    for candle in four_hourly:
        if candle.timestamp.minute or candle.timestamp.second:
            raise ValueError("4h candle is not aligned to a UTC hour")
        if candle.timestamp.hour % 4:
            raise ValueError("4h candle is not aligned to a UTC 4-hour boundary")
        group = [
            by_time.get(candle.timestamp + timedelta(hours=offset))
            for offset in range(4)
        ]
        if any(item is None for item in group):
            raise ValueError("4h candle has no complete four-candle 1h source group")
        first, _, _, fourth = group
        expected = (
            first.open,
            max(item.high for item in group),
            min(item.low for item in group),
            fourth.close,
            sum(item.volume for item in group),
        )
        actual = (
            candle.open, candle.high, candle.low, candle.close, candle.volume
        )
        if any(
            not math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-8)
            for a, b in zip(actual, expected)
        ):
            raise ValueError(f"4h OHLCV does not match its 1h source candles at {candle.timestamp}")
        checked += 1
    return checked


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--test-days",
        type=int,
        default=1,
        help="Number of consecutive one-day development-only folds to evaluate (1-90).",
    )
    parser.add_argument("--holdout-days", type=int, default=30)
    parser.add_argument("--embargo-days", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.test_days <= 90:
        raise SystemExit("--test-days must be between 1 and 90")
    if args.holdout_days < 1 or args.embargo_days < 0:
        raise SystemExit("--holdout-days must be positive and --embargo-days non-negative")

    archive_dir = args.archive_dir
    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    reports = {
        timeframe: import_ohlcvt_csv(
            archive_dir / f"BTCUSD_{timeframe}.csv",
            symbol="BTC/USD",
            timeframe=timeframe,
        )
        for timeframe in TIMEFRAMES
    }
    datasets = {
        timeframe: combine_archive_reports((report,))
        for timeframe, report in reports.items()
    }

    verified_4h_bars = _verify_4h_aggregation(
        datasets["1h"].candles, datasets["4h"].candles
    )
    manifest_path = archive_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("provider") != "Bitfinex public REST API":
        raise ValueError("Archive manifest provider does not match Bitfinex")
    if manifest.get("market") != "BTC/USD spot (tBTCUSD)":
        raise ValueError("Archive manifest market does not match BTC/USD spot")
    for timeframe, dataset in datasets.items():
        declared = manifest.get("timeframes", {}).get(timeframe, {}).get("candles")
        if declared != dataset.candle_count:
            raise ValueError(f"{timeframe} manifest count does not match imported CSV")

    development_5m, embargo_5m, holdout_5m = chronological_holdout_split(
        datasets["5m"].candles,
        holdout_size=TEST_CANDLES * args.holdout_days,
        embargo_size=TEST_CANDLES * args.embargo_days,
    )
    development_end = development_5m[-1].timestamp + DURATIONS["5m"]
    datasets = {
        timeframe: replace(
            dataset,
            candles=tuple(
                candle for candle in dataset.candles
                if candle.timestamp + DURATIONS[timeframe] <= development_end
            ),
        )
        for timeframe, dataset in datasets.items()
    }
    reservation = {
        "status": "QUARANTINED_PREVIOUSLY_EXPOSED_NOT_USED_IN_THIS_RUN",
        "holdout_days": args.holdout_days,
        "holdout_candles": len(holdout_5m),
        "holdout_start_utc": holdout_5m[0].timestamp.isoformat(),
        "holdout_end_utc": (holdout_5m[-1].timestamp + DURATIONS["5m"]).isoformat(),
        "embargo_days": args.embargo_days,
        "embargo_candles": len(embargo_5m),
        "embargo_start_utc": embargo_5m[0].timestamp.isoformat() if embargo_5m else None,
        "embargo_end_utc": (embargo_5m[-1].timestamp + DURATIONS["5m"]).isoformat() if embargo_5m else None,
        "development_end_utc": development_end.isoformat(),
    }
    five_minute_count = datasets["5m"].candle_count
    total_test_candles = TEST_CANDLES * args.test_days
    if five_minute_count <= total_test_candles + 200:
        raise ValueError("Not enough 5m candles for the requested pilot test window")
    initial_train_size = five_minute_count - total_test_candles

    # Reference equity and risk settings are research parameters, not user funds.
    # Zero costs are a frictionless diagnostic because provider execution costs
    # have not been verified. Results must not be presented as tradable returns.
    backtest_config = BacktestConfig(
        initial_equity=10_000.0,
        risk_fraction=0.01,
        spread_price=0.0,
        slippage_fraction=0.0,
        commission_fraction_per_side=0.0,
        daily_drawdown_limit=0.02,
    )
    registry_path = output_dir / "btc_usd_pilot.sqlite"
    registry = ExperimentRegistry(registry_path)
    report = run_strategy_experiments(
        datasets,
        category=MarketCategory.CRYPTO,
        backtest_config=backtest_config,
        variants={"baseline": None},
        initial_train_size=initial_train_size,
        test_size=TEST_CANDLES,
        minimum_trades_for_sample_review=30,
        minimum_folds_for_sample_review=3,
    )
    stored = registry.save(
        report,
        datasets_by_timeframe=datasets,
        category=MarketCategory.CRYPTO,
        backtest_config=backtest_config,
    )
    export_experiment_dashboard(
        registry,
        output_dir / "btc_usd_pilot_dashboard.html",
    )
    variant = report.variants[0]
    fold_summaries = []
    for fold in variant.report.folds:
        fold_summaries.append({
            "fold": fold.fold_number,
            "training_start_utc": fold.training_start.isoformat(),
            "training_end_utc": fold.training_end.isoformat(),
            "testing_start_utc": fold.testing_start.isoformat(),
            "testing_end_utc": fold.testing_end.isoformat(),
            "test_candles": TEST_CANDLES,
            "test_span_hours": (fold.testing_end - fold.testing_start).total_seconds() / 3600 + (5 / 60),
            "setups": fold.setups_count,
            "trades": len(fold.result.trades),
            "net_pnl_usd_reference": fold.result.final_equity - fold.result.initial_equity,
            "win_rate": fold.result.win_rate,
            "expectancy_r": fold.result.expectancy,
            "profit_factor": fold.result.profit_factor,
            "max_drawdown": fold.result.max_drawdown,
        })

    summary = {
        "status": "COMPLETED",
        "provider": manifest["provider"],
        "market": manifest["market"],
        "source_start_utc": manifest["start_date_utc_inclusive"],
        "source_end_utc_exclusive": manifest["end_date_utc_exclusive"],
        "timeframes": {
            timeframe: {
                "candles": dataset.candle_count,
                "first_utc": dataset.first_timestamp.isoformat(),
                "last_utc": dataset.last_timestamp.isoformat(),
                "gap_intervals": dataset.gap_count,
                "missing_candles": dataset.missing_candle_count,
                "source_sha256": dataset.source_sha256[0],
            }
            for timeframe, dataset in datasets.items()
        },
        "four_hour_bars_verified_against_hourly": verified_4h_bars,
        "development_window": {
            "start_utc": datasets["5m"].first_timestamp.isoformat(),
            "end_utc": (datasets["5m"].last_timestamp + DURATIONS["5m"]).isoformat(),
        },
        "reserved_final_holdout": reservation,
        "experiment": {
            "test_days_requested": args.test_days,
            "folds_requested": args.test_days,
            "symbol": report.symbol,
            "variant": variant.name,
            "sample_status": variant.sample_status,
            "folds": fold_summaries,
            "total_test_candles": variant.report.total_test_candles,
            "total_trades": variant.report.total_trades,
            "aggregate_win_rate": variant.report.aggregate_win_rate,
            "total_net_pnl_usd_reference": variant.report.total_net_pnl,
            "profit_factor": variant.profit_factor,
        },
        "backtest_assumptions": {
            "reference_equity_usd": backtest_config.initial_equity,
            "risk_fraction_per_trade": backtest_config.risk_fraction,
            "daily_drawdown_limit": backtest_config.daily_drawdown_limit,
            "spread_price": backtest_config.spread_price,
            "slippage_fraction": backtest_config.slippage_fraction,
            "commission_fraction_per_side": backtest_config.commission_fraction_per_side,
            "cost_model": "FRICTIONLESS_DIAGNOSTIC_ONLY",
        },
        "limitations": [
            f"{args.test_days} consecutive one-day folds are still a limited sample, not statistical validation; missing intervals can extend fold durations.",
            "Zero spread, slippage, and commission are not realistic execution assumptions.",
            "The sample-status label is insufficient until the configured trade and fold thresholds are met.",
            "This analysis does not place orders and is not a live trading system.",
            "The final historical block and preceding embargo are excluded from this run; the block was exposed by an earlier experiment and is not a pristine final holdout.",
            "Historical results do not predict future performance.",
        ],
        "experiment_id": stored.experiment_id,
        "experiment_payload_sha256": stored.payload_sha256,
    }
    summary_path = output_dir / "btc_usd_pilot_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(json.dumps({
        "validation": "passed",
        "candles": {key: value.candle_count for key, value in datasets.items()},
        "gap_intervals": {key: value.gap_count for key, value in datasets.items()},
        "verified_4h_bars": verified_4h_bars,
        "pilot_test_candles": variant.report.total_test_candles,
        "folds": variant.fold_count,
        "trades": variant.report.total_trades,
        "sample_status": variant.sample_status,
        "summary": str(summary_path),
    }, indent=2))


if __name__ == "__main__":
    main()
