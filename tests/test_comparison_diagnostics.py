from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from scripts.compare_btcusd_signal_policies import (
    _directional_side_metrics,
    _setup_reconciliation,
)
from silent_edge_ai.backtest import BacktestConfig, BacktestSetup, run_backtest
from silent_edge_ai.models import Candle


def test_directional_side_metrics_separates_buy_and_sell_outcomes():
    trades = [
        SimpleNamespace(direction=1, r_multiple=2.0, exit_reason="TARGET"),
        SimpleNamespace(direction=1, r_multiple=-1.0, exit_reason="STOP"),
        SimpleNamespace(direction=-1, r_multiple=-1.0, exit_reason="STOP"),
        SimpleNamespace(direction=-1, r_multiple=1.5, exit_reason="TARGET"),
    ]

    result = _directional_side_metrics(trades)

    assert result["BUY"]["trades"] == 2
    assert result["BUY"]["win_rate"] == 0.5
    assert result["BUY"]["profit_factor_r"] == 2.0
    assert result["BUY"]["expectancy_r"] == 0.5
    assert result["BUY"]["exit_reasons"] == {"STOP": 1, "TARGET": 1}

    assert result["SELL"]["trades"] == 2
    assert result["SELL"]["win_rate"] == 0.5
    assert result["SELL"]["profit_factor_r"] == 1.5
    assert result["SELL"]["expectancy_r"] == 0.25
    assert result["SELL"]["exit_reasons"] == {"STOP": 1, "TARGET": 1}


def test_directional_side_metrics_handles_empty_direction():
    result = _directional_side_metrics([])

    assert result["BUY"]["trades"] == 0
    assert result["BUY"]["profit_factor_r"] is None
    assert result["SELL"]["trades"] == 0
    assert result["SELL"]["profit_factor_r"] is None



def test_setup_reconciliation_matches_trade_ledger_and_fold_equity():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = (
        Candle(start, 100, 101, 99, 100, 100),
        Candle(start + timedelta(minutes=1), 100, 105, 99, 104, 100),
    )
    setup = BacktestSetup(start, 1, 98, 104)
    result = run_backtest(
        candles,
        [setup],
        BacktestConfig(
            initial_equity=1000,
            risk_fraction=0.01,
            spread_price=0,
            slippage_fraction=0,
            commission_fraction_per_side=0,
        ),
    )
    fold = SimpleNamespace(result=result, setups_count=1)

    audit = _setup_reconciliation((fold,), result.trades)

    assert audit["setup_audit_matches_reported_setups"] is True
    assert audit["executed_audit_matches_recorded_trades"] is True
    assert audit["setup_outcome_counts"] == {"TRADE_RECORDED": 1}
    assert audit["net_pnl_usd_from_trade_ledger"] == result.final_equity - result.initial_equity
    assert audit["trade_pnl_reconciliation_delta_usd"] == 0
    assert audit["mean_trade_nominal_r"] == result.expectancy


def test_setup_reconciliation_explains_unexecuted_spot_short_setup():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = (
        Candle(start, 100, 101, 99, 100, 100),
        Candle(start + timedelta(minutes=1), 100, 101, 99, 100, 100),
        Candle(start + timedelta(minutes=2), 100, 101, 99, 100, 100),
    )
    setup = BacktestSetup(start, -1, 102, 98)
    result = run_backtest(
        candles,
        [setup],
        BacktestConfig(
            initial_equity=1000,
            risk_fraction=0.01,
            spread_price=0,
            slippage_fraction=0,
            commission_fraction_per_side=0,
            spot_only_cash=True,
        ),
    )
    fold = SimpleNamespace(result=result, setups_count=1)

    audit = _setup_reconciliation((fold,), result.trades)

    assert audit["setup_audit_rows"] == 1
    assert audit["recorded_trades"] == 0
    assert audit["setup_outcome_counts"] == {"SHORT_SKIPPED_SPOT_ONLY": 1}
    assert audit["setup_audit_matches_reported_setups"] is True
    assert audit["executed_audit_matches_recorded_trades"] is True
