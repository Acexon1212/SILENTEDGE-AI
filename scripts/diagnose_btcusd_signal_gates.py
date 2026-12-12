"""Measure why causal BTC/USD evidence decisions are rejected.

This diagnostic replays the same closed-candle pipeline and out-of-sample
folds as the pilot. It does not alter thresholds, create trades, or place orders.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports
from silent_edge_ai.causal import build_causal_setups
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.pipeline import REQUIRED_TIMEFRAMES, analyze_market
from silent_edge_ai.signals import (
    SIGNAL_CONFIGS,
    EvidenceGroup,
    SignalAction,
    SignalStrength,
    generate_signal,
)
from silent_edge_ai.validation import chronological_holdout_split, chronological_walk_forward_splits

TIMEFRAMES = ("5m", "15m", "1h", "4h")
TEST_CANDLES = 288
MAX_HISTORY = 2000


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test-days", type=int, default=14)
    parser.add_argument("--holdout-days", type=int, default=30)
    parser.add_argument("--embargo-days", type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.test_days <= 90:
        raise SystemExit("--test-days must be between 1 and 90")
    if args.holdout_days < 1 or args.embargo_days < 0:
        raise SystemExit("--holdout-days must be positive and --embargo-days non-negative")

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

    development_5m, embargo_5m, holdout_5m = chronological_holdout_split(
        datasets["5m"].candles,
        holdout_size=TEST_CANDLES * args.holdout_days,
        embargo_size=TEST_CANDLES * args.embargo_days,
    )
    durations = {
        "4h": timedelta(hours=4), "1h": timedelta(hours=1),
        "15m": timedelta(minutes=15), "5m": timedelta(minutes=5),
    }
    development_end = development_5m[-1].timestamp + durations["5m"]
    datasets = {
        timeframe: replace(
            dataset,
            candles=tuple(
                candle for candle in dataset.candles
                if candle.timestamp + durations[timeframe] <= development_end
            ),
        )
        for timeframe, dataset in datasets.items()
    }
    reservation = {
        "status": "QUARANTINED_PREVIOUSLY_EXPOSED_NOT_USED_IN_THIS_RUN",
        "holdout_days": args.holdout_days,
        "holdout_candles": len(holdout_5m),
        "holdout_start_utc": holdout_5m[0].timestamp.isoformat(),
        "holdout_end_utc": (holdout_5m[-1].timestamp + durations["5m"]).isoformat(),
        "embargo_days": args.embargo_days,
        "embargo_candles": len(embargo_5m),
        "embargo_start_utc": embargo_5m[0].timestamp.isoformat() if embargo_5m else None,
        "embargo_end_utc": (embargo_5m[-1].timestamp + durations["5m"]).isoformat() if embargo_5m else None,
        "development_end_utc": development_end.isoformat(),
    }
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
    counterfactual_rr: dict[str, Counter[str]] = {str(x): Counter() for x in (1, 1.5, 2, 3, 4)}
    optional_sm_policy = replace(
        policy, required_groups=policy.required_groups - {EvidenceGroup.SMART_MONEY}
    )
    optional_sm_experiments: dict[str, Counter[str]] = {
        str(x): Counter() for x in (1, 1.5, 2, 3, 4)
    }
    fvg_displacement_experiment: Counter[str] = Counter()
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
            directional_votes = []
            latest_5m = visible["5m"][-1]
            latest_sweep = next(
                (event for event in reversed(analysis.structure_5m.events)
                 if event.kind == "LIQUIDITY_SWEEP"
                 and event.candle_index == len(visible["5m"]) - 1),
                None,
            )
            if latest_sweep is not None:
                directional_votes.append(
                    1 if latest_sweep.direction == "BULLISH" else -1
                )
            if liquidity.session_trap_direction is not None:
                directional_votes.append(liquidity.session_trap_direction)
            if (
                liquidity.displacement_velocity_atr is not None
                and liquidity.displacement_velocity_atr >= 1.5
            ):
                directional_votes.append(
                    1 if latest_5m.close > latest_5m.open else -1
                )
            directions = [
                analysis.timeframes[key].direction
                for key in REQUIRED_TIMEFRAMES
            ]
            if (
                liquidity.mtf_confluence is not None
                and liquidity.mtf_confluence >= 75
            ):
                directional_votes.append(
                    1 if directions.count(1) > directions.count(-1) else -1
                )
            raw_sum = sum(directional_votes)
            raw_vote = (
                1 if raw_sum > 0 and len(directional_votes) >= 2
                else -1 if raw_sum < 0 and len(directional_votes) >= 2
                else 0 if directional_votes and raw_sum == 0
                else None
            )
            liquidity_vote_components[
                "raw_directional_vote_available" if raw_vote is not None
                else "raw_directional_vote_unavailable"
            ] += 1
            for threshold, counts in counterfactual_rr.items():
                limit = float(threshold)
                if raw_vote is None or liquidity.reward_risk_to_liquidity is None or liquidity.reward_risk_to_liquidity < limit:
                    counts["smart_money_unavailable"] += 1
                    continue
                hypothetical_votes = dict(analysis.votes)
                hypothetical_votes[EvidenceGroup.SMART_MONEY] = raw_vote
                hypothetical = generate_signal(
                    symbol="BTC/USD",
                    category=MarketCategory.CRYPTO,
                    votes=hypothetical_votes,
                    entry_price=latest_5m.close,
                    atr=analysis.timeframes["5m"].atr,
                    config=policy,
                )
                counts[hypothetical.action.value.lower()] += 1
                if hypothetical.strength is SignalStrength.WATCH:
                    counts["watch_strength"] += 1
                if hypothetical.action is SignalAction.WAIT:
                    reason = next(
                        (item for item in reversed(hypothetical.reasons)
                         if item.startswith("WAIT:")),
                        "WAIT: unspecified",
                    )
                    counts[reason] += 1

            # Research-only policy variant: Smart Money is supportive, not mandatory.
            # If raw directional evidence is absent, leave it unavailable.
            for threshold, counts in optional_sm_experiments.items():
                hypothetical_votes = dict(analysis.votes)
                limit = float(threshold)
                hypothetical_votes[EvidenceGroup.SMART_MONEY] = (
                    raw_vote if raw_vote is not None
                    and liquidity.reward_risk_to_liquidity is not None
                    and liquidity.reward_risk_to_liquidity >= limit
                    else None
                )
                hypothetical = generate_signal(
                    symbol="BTC/USD", category=MarketCategory.CRYPTO,
                    votes=hypothetical_votes, entry_price=latest_5m.close,
                    atr=analysis.timeframes["5m"].atr, config=optional_sm_policy,
                )
                counts[hypothetical.action.value.lower()] += 1
                if hypothetical.strength is SignalStrength.WATCH:
                    counts["watch_strength"] += 1
                if hypothetical.action is SignalAction.WAIT:
                    reason = next(
                        (item for item in reversed(hypothetical.reasons)
                         if item.startswith("WAIT:")),
                        "WAIT: unspecified",
                    )
                    counts[reason] += 1

            # FVG experiment: only add structure evidence when a newly confirmed
            # FVG and same-candle displacement agree directionally.
            latest_fvg = next(
                (gap for gap in reversed(analysis.structure_5m.fair_value_gaps)
                 if gap.candle_index == len(visible["5m"]) - 1), None,
            )
            latest_displacement = next(
                (event for event in reversed(analysis.structure_5m.events)
                 if event.kind == "DISPLACEMENT"
                 and event.candle_index == len(visible["5m"]) - 1), None,
            )
            fvg_votes = dict(analysis.votes)
            if (
                latest_fvg is not None and latest_displacement is not None
                and latest_fvg.direction == latest_displacement.direction
                and fvg_votes.get(EvidenceGroup.MARKET_STRUCTURE) is None
            ):
                fvg_votes[EvidenceGroup.MARKET_STRUCTURE] = (
                    1 if latest_fvg.direction == "BULLISH" else -1
                )
            fvg_votes[EvidenceGroup.SMART_MONEY] = None
            fvg_signal = generate_signal(
                symbol="BTC/USD", category=MarketCategory.CRYPTO,
                votes=fvg_votes, entry_price=latest_5m.close,
                atr=analysis.timeframes["5m"].atr, config=optional_sm_policy,
            )
            fvg_displacement_experiment[fvg_signal.action.value.lower()] += 1
            if fvg_signal.strength is SignalStrength.WATCH:
                fvg_displacement_experiment["watch_strength"] += 1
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
        "development_window": {
            "start_utc": datasets["5m"].first_timestamp.isoformat(),
            "end_utc": (datasets["5m"].last_timestamp + durations["5m"]).isoformat(),
        },
        "reserved_final_holdout": reservation,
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
        "counterfactual_reward_risk_thresholds": {key: dict(value) for key, value in counterfactual_rr.items()},
        "optional_smart_money_experiments": {key: dict(value) for key, value in optional_sm_experiments.items()},
        "fvg_plus_same_candle_displacement_experiment": dict(fvg_displacement_experiment),
        "evidence_vote_counts": {
            group: dict(counts) for group, counts in group_votes.items()
        },
        "coverage_histogram": dict(coverage_histogram),
        "buy_score_histogram": dict(buy_score_histogram),
        "sell_score_histogram": dict(sell_score_histogram),
        "directional_score_histogram": dict(directional_score_histogram),
        "counterfactual_note": "Research-only signal-count experiments. Optional Smart Money variants remove only Smart Money from required_groups; they preserve score, coverage, other required groups and risk-level rules. R:R variants change only the minimum reward-to-liquidity threshold and preserve the raw two-condition Smart Money vote. The FVG variant supplies market-structure evidence only when a newly formed FVG agrees with same-candle displacement, and makes Smart Money optional. These are signal counts, not backtested trades or performance.",
        "method": (
            "Same causal closed-candle analyze_market pipeline; decisions restricted "
            "to the final requested out-of-sample folds; max 2000 visible candles "
            "per timeframe. No thresholds changed and no orders submitted."
        ),
        "limitations": [
            "This measures policy sensitivity, not strategy profitability or execution quality.",
            "The FVG experiment is a narrowly defined research hypothesis, not a validated production rule.",
            "The final historical block and preceding embargo are excluded from this run; the block was exposed by an earlier experiment and is not a pristine final holdout.",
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
