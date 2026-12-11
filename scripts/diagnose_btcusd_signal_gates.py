"""Measure why causal BTC/USD evidence decisions are rejected.

This diagnostic replays the same closed-candle pipeline and out-of-sample
folds as the pilot. It does not alter thresholds, create trades, or place orders.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.causal import build_causal_setups
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.pipeline import REQUIRED_TIMEFRAMES, analyze_market
from silent_edge_ai.signals import SIGNAL_CONFIGS, EvidenceGroup, SignalAction
from silent_edge_ai.validation import chronological_walk_forward_splits

TIMEFRAMES = ("5m", "15m", "1h", "4h")
TEST_CANDLES = 288
MAX_HISTORY = 2000


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test-days", type=int, default=14)
    args = parser.parse_args()
    if not 1 <= args.test_days <= 90:
        raise SystemExit("--test-days must be between 1 and 90")

    datasets = {
        timeframe: combine_archive_reports((import_ohlcvt_csv(
            args.archive_dir / f"BTCUSD_{timeframe}.csv",
            symbol="BTC/USD", timeframe=timeframe,
        ),))
        for timeframe in TIMEFRAMES
    }
    manifest = json.loads((args.archive_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("provider") != "Bitfinex public REST API" or manifest.get("market") != "BTC/USD spot (tBTCUSD)":
        raise ValueError("Expected the verified Bitfinex BTC/USD spot archive")

    five_minute = datasets["5m"].candles
    test_count = TEST_CANDLES * args.test_days
    if len(five_minute) <= test_count + 200:
        raise ValueError("Insufficient 5m history for requested diagnostic")
    partitions = chronological_walk_forward_splits(
        five_minute,
        initial_train_size=len(five_minute) - test_count,
        test_size=TEST_CANDLES,
    )
    policy = SIGNAL_CONFIGS[MarketCategory.CRYPTO]
    group_votes = {group.value: Counter() for group in EvidenceGroup}
    wait_reasons: Counter[str] = Counter()
    missing_required: Counter[str] = Counter()
    coverage_histogram: Counter[str] = Counter()
    buy_score_histogram: Counter[str] = Counter()
    sell_score_histogram: Counter[str] = Counter()
    directional_score_histogram: Counter[str] = Counter()
    smart_money_gates: Counter[str] = Counter()
    liquidity_vote_components: Counter[str] = Counter()
    liquidity_rr_buckets: Counter[str] = Counter()
    total = 0
    qualified = 0
    watch = 0
    maximum_directional_score = 0
    folds = []

    for partition in partitions:
        test_start = partition.testing[0].timestamp
        test_end = partition.testing[-1].timestamp + timedelta(minutes=5)
        histories = {
            timeframe: tuple(
                candle for candle in datasets[timeframe].candles
                if candle.timestamp + {
                    "4h": timedelta(hours=4), "1h": timedelta(hours=1),
                    "15m": timedelta(minutes=15), "5m": timedelta(minutes=5),
                }[timeframe] <= test_end
            )
            for timeframe in REQUIRED_TIMEFRAMES
        }
        fold_count = 0

        def inspect_decision(decision_time, visible):
            nonlocal total, qualified, watch, maximum_directional_score
            nonlocal fold_count
            if any(not visible[key] for key in REQUIRED_TIMEFRAMES):
                return
            analysis = analyze_market(
                symbol="BTC/USD", category=MarketCategory.CRYPTO,
                candles_by_timeframe=visible,
            )
            signal = analysis.signal
            liquidity = analysis.liquidity_intelligence
            total += 1
            fold_count += 1
            liquidity_rr_buckets[
                "rr_unavailable" if liquidity.reward_risk_to_liquidity is None
                else "rr_below_4" if liquidity.reward_risk_to_liquidity < 4.0
                else "rr_at_least_4"
            ] += 1
            liquidity_rr_buckets[
                "rr_qualified_true" if liquidity.reward_risk_qualified is True
                else "rr_qualified_false" if liquidity.reward_risk_qualified is False
                else "rr_qualification_unavailable"
            ] += 1
            liquidity_vote_components[
                "directional_vote_available" if liquidity.directional_vote is not None
                else "directional_vote_unavailable"
            ] += 1
            liquidity_vote_components[
                "mtf_confluence_unavailable" if liquidity.mtf_confluence is None
                else "mtf_confluence_below_75" if liquidity.mtf_confluence < 75
                else "mtf_confluence_at_least_75"
            ] += 1
            liquidity_vote_components[
                "displacement_unavailable" if liquidity.displacement_velocity_atr is None
                else "displacement_below_1_5_atr" if liquidity.displacement_velocity_atr < 1.5
                else "displacement_at_least_1_5_atr"
            ] += 1
            liquidity_vote_components[
                "session_trap_present" if liquidity.session_trap_direction is not None
                else "session_trap_absent"
            ] += 1
            liquidity_vote_components[
                "liquidity_magnet_present" if liquidity.liquidity_magnet is not None
                else "liquidity_magnet_absent"
            ] += 1
            for group, vote in analysis.votes.items():
                group_votes[group.value][
                    "unavailable" if vote is None else
                    "bullish" if vote == 1 else
                    "bearish" if vote == -1 else "neutral"
                ] += 1
            coverage_histogram[str(signal.data_coverage)] += 1
            buy_score_histogram[str(signal.buy_score)] += 1
            sell_score_histogram[str(signal.sell_score)] += 1
            maximum_directional_score = max(
                maximum_directional_score, signal.buy_score, signal.sell_score
            )
            directional_score = max(signal.buy_score, signal.sell_score)
            directional_score_histogram[str(directional_score)] += 1
            if signal.action in (SignalAction.BUY, SignalAction.SELL):
                qualified += 1
            elif signal.strength.value == "WATCH":
                watch += 1

            for group in policy.required_groups:
                if analysis.votes.get(group) is None:
                    missing_required[group.value] += 1
            if analysis.votes.get(EvidenceGroup.SMART_MONEY) is None:
                if liquidity.reward_risk_qualified is not True:
                    smart_money_gates["blocked_by_reward_risk_filter"] += 1
                if liquidity.reward_risk_to_liquidity is None:
                    smart_money_gates["no_directional_liquidity_target_or_atr"] += 1
                elif liquidity.reward_risk_to_liquidity < 4.0:
                    smart_money_gates["target_below_4R"] += 1
                if liquidity.mtf_confluence is None or liquidity.mtf_confluence < 75:
                    smart_money_gates["insufficient_mtf_confluence"] += 1

            terminal_reason = next(
                (reason for reason in reversed(signal.reasons)
                 if reason.startswith("WAIT:")),
                "QUALIFIED",
            )
            wait_reasons[terminal_reason] += 1

        build_causal_setups(
            histories, inspect_decision,
            decision_timeframe="5m",
            decision_start_time=test_start + timedelta(minutes=5),
            max_history_candles=MAX_HISTORY,
        )
        folds.append({
            "fold": partition.fold_number,
            "test_start_utc": test_start.isoformat(),
            "test_end_utc": partition.testing[-1].timestamp.isoformat(),
            "observed_test_candles": len(partition.testing),
            "decisions_diagnosed": fold_count,
        })

    result = {
        "status": "COMPLETED",
        "provider": manifest["provider"],
        "market": manifest["market"],
        "test_days_requested": args.test_days,
        "folds": folds,
        "total_decisions_diagnosed": total,
        "qualified_signals": qualified,
        "watch_decisions": watch,
        "maximum_directional_score_observed": maximum_directional_score,
        "policy": {
            "minimum_signal_score": policy.minimum_signal_score,
            "watch_score": policy.watch_score,
            "minimum_data_coverage": policy.minimum_data_coverage,
            "required_groups": sorted(group.value for group in policy.required_groups),
            "weights": {group.value: weight for group, weight in policy.weights.items()},
        },
        "wait_reasons": dict(wait_reasons),
        "required_group_unavailable_decisions": dict(missing_required),
        "smart_money_gate_breakdown": dict(smart_money_gates),
        "liquidity_rr_breakdown": dict(liquidity_rr_buckets),
        "liquidity_vote_component_breakdown": dict(liquidity_vote_components),
        "evidence_vote_counts": {
            group: dict(counts) for group, counts in group_votes.items()
        },
        "coverage_histogram": dict(coverage_histogram),
        "buy_score_histogram": dict(buy_score_histogram),
        "sell_score_histogram": dict(sell_score_histogram),
        "directional_score_histogram": dict(directional_score_histogram),
        "method": (
            "Same causal closed-candle analyze_market pipeline; decisions restricted "
            "to the final requested out-of-sample folds; max 2000 visible candles "
            "per timeframe. No thresholds changed and no orders submitted."
        ),
        "limitations": [
            "This measures the current rule gates, not strategy profitability.",
            "Historical diagnostic results do not predict future performance.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "decisions": total,
        "qualified": qualified,
        "maximum_directional_score": maximum_directional_score,
        "wait_reasons": dict(wait_reasons),
        "output": str(args.output),
    }, indent=2))


if __name__ == "__main__":
    main()
