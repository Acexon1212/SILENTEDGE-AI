from datetime import UTC, datetime, timedelta

from silent_edge_ai.backtest import BacktestTrade
from silent_edge_ai.models import Candle
from silent_edge_ai.research_ledger import (
    build_trade_ledger_row,
    summarize_stop_distance_quartiles,
)


def test_trade_ledger_reconstructs_gross_and_execution_costs():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = [
        Candle(start + timedelta(minutes=i), 100, 105, 99, 104, 100)
        for i in range(3)
    ]
    # Raw entry=100 and raw exit=104 with 0.1 spread half-side and 0.1% slippage.
    entry = 100.2
    exit_price = 104 - 0.1 - 0.104
    quantity = 1.0
    gross_fill_pnl = exit_price - entry
    commission = (entry + exit_price) * 0.0005
    trade = BacktestTrade(
        direction=1,
        signal_time=candles[0].timestamp,
        entry_time=candles[0].timestamp,
        exit_time=candles[2].timestamp,
        entry_price=entry,
        exit_price=exit_price,
        stop_price=98,
        target_price=106,
        quantity=quantity,
        gross_pnl=gross_fill_pnl,
        costs=commission,
        net_pnl=gross_fill_pnl - commission,
        r_multiple=(gross_fill_pnl - commission) / 10,
        exit_reason="TARGET",
    )
    row = build_trade_ledger_row(
        trade,
        trade_id="test-1",
        fold_id=1,
        candidate="trend_continuation",
        execution_mode="LONG_ONLY_CASH_CAPPED_SPOT",
        starting_balance=1000,
        equity_before=1000,
        cost_scenario="conservative_stress",
        candles=candles,
        risk_fraction=0.01,
        spread_price=0.2,
        slippage_fraction=0.001,
    )
    assert abs(row["entry_reference_price"] - 100) < 1e-9
    assert abs(row["exit_reference_price"] - 104) < 1e-9
    assert abs(row["gross_pnl_usd"] - 4.0) < 1e-9
    assert abs(row["spread_cost_usd"] - 0.2) < 1e-9
    assert abs(row["slippage_cost_usd"] - 0.204) < 1e-9
    assert abs(row["net_pnl_usd"] - trade.net_pnl) < 1e-9
    assert row["gross_r"] > row["net_r"]
    assert row["exit_reason"] == "TP"
    assert row["bars_held"] == 3


def test_stop_distance_quartiles_separate_tight_and_wide_stops():
    rows = []
    for index, distance in enumerate((10.0, 20.0, 30.0, 40.0)):
        rows.append({
            "candidate": "trend_continuation",
            "execution_mode": "LONG_ONLY_CASH_CAPPED_SPOT",
            "starting_balance_usd": 10.0,
            "cost_scenario": "conservative_stress",
            "stop_distance_bps": distance,
            "net_return_bps": distance / 10,
            "gross_return_bps": distance / 5,
            "net_r": distance / 100,
            "net_pnl_usd": distance / 100,
            "fee_cost_r": 0.01,
            "spread_cost_r": 0.02,
            "slippage_cost_r": 0.03,
        })
    result = summarize_stop_distance_quartiles(rows)
    assert [row["bucket"] for row in result] == [
        "Q1_TIGHTEST", "Q2", "Q3", "Q4_WIDEST"
    ]
    assert result[0]["trades"] == 1
    assert result[-1]["stop_distance_min_bps"] == 40.0
