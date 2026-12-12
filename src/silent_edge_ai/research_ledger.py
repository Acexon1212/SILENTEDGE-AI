"""Trade-level, execution-cost-aware audit helpers for frozen backtests."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Iterable


def build_trade_ledger_row(
    trade,
    *,
    trade_id: str,
    fold_id: int,
    candidate: str,
    execution_mode: str,
    starting_balance: float,
    equity_before: float,
    cost_scenario: str,
    candles,
    risk_fraction: float,
    spread_price: float,
    slippage_fraction: float,
) -> dict:
    """Reconstruct pre-friction prices without changing simulator execution."""
    direction = trade.direction
    half_spread = spread_price / 2.0
    entry_reference = (
        (trade.entry_price - direction * half_spread)
        / (1.0 + direction * slippage_fraction)
    )
    exit_reference = (
        (trade.exit_price + direction * half_spread)
        / (1.0 - direction * slippage_fraction)
    )
    spread_cost = spread_price * trade.quantity
    slippage_cost = (
        entry_reference + exit_reference
    ) * trade.quantity * slippage_fraction
    commission_cost = trade.costs
    gross_market_pnl = trade.gross_pnl + spread_cost + slippage_cost
    reconstructed_net = gross_market_pnl - spread_cost - slippage_cost - commission_cost
    if abs(reconstructed_net - trade.net_pnl) > max(1e-8, abs(trade.net_pnl) * 1e-9):
        raise ValueError("Trade ledger cost reconstruction does not reconcile to simulator net PnL")

    initial_risk_dollars = equity_before * risk_fraction
    if initial_risk_dollars <= 0:
        raise ValueError("Initial dollar risk must be positive")
    candle_index = {c.timestamp: i for i, c in enumerate(candles)}
    if trade.entry_time not in candle_index or trade.exit_time not in candle_index:
        raise ValueError("Trade entry/exit timestamp is missing from its fold candles")
    bars_held = candle_index[trade.exit_time] - candle_index[trade.entry_time] + 1
    if bars_held <= 0:
        raise ValueError("Trade duration must be positive")

    reason = trade.exit_reason
    if reason == "TARGET":
        normalized_reason = "TP"
    elif reason == "DAILY_DRAWDOWN_HALT":
        normalized_reason = "DAILY_DD"
    elif reason == "END_OF_DATA":
        normalized_reason = "EOD"
    elif reason.startswith(("STOP", "BREAKEVEN")):
        normalized_reason = "SL"
    else:
        normalized_reason = "OTHER"

    entry_notional = entry_reference * trade.quantity
    if entry_notional <= 0:
        raise ValueError("Entry notional must be positive")
    return {
        "trade_id": trade_id,
        "fold_id": fold_id,
        "candidate": candidate,
        "execution_mode": execution_mode,
        "starting_balance_usd": starting_balance,
        "cost_scenario": cost_scenario,
        "direction": "BUY" if direction == 1 else "SELL",
        "signal_time": trade.signal_time.isoformat(),
        "entry_time": trade.entry_time.isoformat(),
        "exit_time": trade.exit_time.isoformat(),
        "bars_held": bars_held,
        "entry_price": trade.entry_price,
        "entry_reference_price": entry_reference,
        "stop_price": trade.stop_price,
        "target_price": trade.target_price,
        "exit_price": trade.exit_price,
        "exit_reference_price": exit_reference,
        "exit_reason": normalized_reason,
        "exit_reason_detail": reason,
        "quantity": trade.quantity,
        "stop_distance_bps": abs(trade.entry_price - trade.stop_price) / trade.entry_price * 10_000,
        "gross_return_bps": gross_market_pnl / entry_notional * 10_000,
        "net_return_bps": trade.net_pnl / entry_notional * 10_000,
        "gross_pnl_usd": gross_market_pnl,
        "net_pnl_usd": trade.net_pnl,
        "initial_risk_dollars": initial_risk_dollars,
        "gross_r": gross_market_pnl / initial_risk_dollars,
        "net_r": trade.net_pnl / initial_risk_dollars,
        "fee_cost_usd": commission_cost,
        "fee_cost_r": commission_cost / initial_risk_dollars,
        "spread_cost_usd": spread_cost,
        "spread_cost_r": spread_cost / initial_risk_dollars,
        "slippage_cost_usd": slippage_cost,
        "slippage_cost_r": slippage_cost / initial_risk_dollars,
        "total_execution_cost_usd": commission_cost + spread_cost + slippage_cost,
        "total_cost_r": (commission_cost + spread_cost + slippage_cost) / initial_risk_dollars,
        "equity_before_trade_usd": equity_before,
    }


def _quantile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("Cannot calculate a quantile for an empty sample")
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def summarize_stop_distance_quartiles(rows: Iterable[dict]) -> list[dict]:
    groups = defaultdict(list)
    for row in rows:
        key = (
            row["candidate"], row["execution_mode"],
            row["starting_balance_usd"], row["cost_scenario"],
        )
        groups[key].append(row)

    output = []
    for key, group in sorted(groups.items()):
        distances = [float(row["stop_distance_bps"]) for row in group]
        boundaries = [_quantile(distances, q) for q in (0.25, 0.50, 0.75)]
        buckets = [
            ("Q1_TIGHTEST", lambda value: value <= boundaries[0]),
            ("Q2", lambda value: boundaries[0] < value <= boundaries[1]),
            ("Q3", lambda value: boundaries[1] < value <= boundaries[2]),
            ("Q4_WIDEST", lambda value: value > boundaries[2]),
        ]
        for bucket_name, predicate in buckets:
            selected = [row for row in group if predicate(float(row["stop_distance_bps"]))]
            if not selected:
                continue
            net_bps = [float(row["net_return_bps"]) for row in selected]
            net_r = [float(row["net_r"]) for row in selected]
            gross_bps = [float(row["gross_return_bps"]) for row in selected]
            fee_r = [float(row["fee_cost_r"]) for row in selected]
            spread_r = [float(row["spread_cost_r"]) for row in selected]
            slip_r = [float(row["slippage_cost_r"]) for row in selected]
            wins = sum(float(row["net_pnl_usd"]) > 0 for row in selected)
            gross_profit = sum(max(float(row["net_pnl_usd"]), 0.0) for row in selected)
            gross_loss = -sum(min(float(row["net_pnl_usd"]), 0.0) for row in selected)
            output.append({
                "candidate": key[0],
                "execution_mode": key[1],
                "starting_balance_usd": key[2],
                "cost_scenario": key[3],
                "bucket": bucket_name,
                "trades": len(selected),
                "stop_distance_min_bps": min(float(r["stop_distance_bps"]) for r in selected),
                "stop_distance_max_bps": max(float(r["stop_distance_bps"]) for r in selected),
                "mean_gross_return_bps": sum(gross_bps) / len(gross_bps),
                "mean_net_return_bps": sum(net_bps) / len(net_bps),
                "median_net_return_bps": median(net_bps),
                "mean_net_r": sum(net_r) / len(net_r),
                "median_net_r": median(net_r),
                "win_rate_percent": 100.0 * wins / len(selected),
                "profit_factor": gross_profit / gross_loss if gross_loss else None,
                "mean_fee_cost_r": sum(fee_r) / len(fee_r),
                "mean_spread_cost_r": sum(spread_r) / len(spread_r),
                "mean_slippage_cost_r": sum(slip_r) / len(slip_r),
            })
    return output


def write_trade_ledger(output_dir: Path, rows: list[dict], quartiles: list[dict]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "trade-ledger.json").write_text(
        json.dumps(rows, indent=2, sort_keys=True), encoding="utf-8"
    )
    (output_dir / "stop-distance-quartiles.json").write_text(
        json.dumps(quartiles, indent=2, sort_keys=True), encoding="utf-8"
    )
    if rows:
        with (output_dir / "trade-ledger.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    else:
        (output_dir / "trade-ledger.csv").write_text("trade_id\n", encoding="utf-8")
