from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.backtest import BacktestConfig, BacktestSetup, run_backtest
from silent_edge_ai.models import Candle


def candles(rows):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return [
        Candle(
            timestamp=start + timedelta(minutes=i),
            open=row[0], high=row[1], low=row[2], close=row[3], volume=100,
        )
        for i, row in enumerate(rows)
    ]


def config(**overrides):
    values = {
        "initial_equity": 10_000,
        "risk_fraction": 0.01,
        "spread_price": 0.0,
        "slippage_fraction": 0.0,
        "commission_fraction_per_side": 0.0,
    }
    values.update(overrides)
    return BacktestConfig(**values)


def test_entry_occurs_on_next_candle_and_target_is_recorded():
    data = candles([(100, 101, 99, 100), (100, 103, 100, 102), (102, 106, 101, 105)])
    setup = BacktestSetup(data[1].timestamp, 1, 98, 104)
    result = run_backtest(data, [setup], config())
    assert len(result.trades) == 1
    assert result.trades[0].entry_time == data[1].timestamp
    assert result.trades[0].exit_reason == "TARGET"
    assert result.trades[0].exit_price == 104


def test_same_candle_stop_and_target_uses_stop_first():
    data = candles([(100, 101, 99, 100), (100, 106, 97, 101)])
    setup = BacktestSetup(data[0].timestamp, 1, 98, 105)
    result = run_backtest(data, [setup], config())
    assert result.trades[0].exit_reason.startswith("STOP")
    assert result.trades[0].exit_price == 98


def test_costs_reduce_net_pnl_and_position_size_respects_risk_budget():
    data = candles([(100, 101, 99, 100), (100, 104, 100, 103)])
    setup = BacktestSetup(data[0].timestamp, 1, 98, 103)
    result = run_backtest(
        data, [setup],
        config(spread_price=0.2, slippage_fraction=0.001, commission_fraction_per_side=0.0005),
    )
    trade = result.trades[0]
    assert trade.costs > 0
    assert trade.net_pnl < trade.gross_pnl
    assert trade.quantity > 0


def test_setup_cannot_enter_using_its_own_signal_candle():
    data = candles([(100, 101, 99, 100), (100, 103, 99, 102)])
    setup = BacktestSetup(data[1].timestamp + timedelta(minutes=1), 1, 98, 104)
    result = run_backtest(data, [setup], config())
    assert result.trades == ()


def test_invalid_config_and_chronology_are_rejected():
    with pytest.raises(ValueError, match="risk_fraction"):
        config(risk_fraction=0.02)
    data = candles([(100, 101, 99, 100), (100, 101, 99, 100)])
    with pytest.raises(ValueError, match="chronological"):
        run_backtest(list(reversed(data)), [], config())



def test_short_setup_can_reach_downside_target_in_directional_paper_mode():
    data = candles([(100, 101, 99, 100), (100, 101, 95, 96), (96, 97, 90, 92)])
    setup = BacktestSetup(data[0].timestamp, -1, 105, 92)

    result = run_backtest(data, [setup], config())

    assert len(result.trades) == 1
    assert result.trades[0].direction == -1
    assert result.trades[0].exit_reason == "TARGET"
    assert result.trades[0].net_pnl > 0


def test_spot_only_cash_mode_skips_short_setups():
    data = candles([(100, 101, 99, 100), (100, 101, 99, 100), (100, 101, 99, 100)])
    setup = BacktestSetup(data[0].timestamp, -1, 102, 98)
    result = run_backtest(data, [setup], config(spot_only_cash=True))
    assert result.trades == ()


def test_spot_only_cash_mode_caps_position_to_available_cash():
    data = candles([(100, 101, 99, 100), (100, 106, 99, 105)])
    setup = BacktestSetup(data[0].timestamp, 1, 99, 105)
    result = run_backtest(
        data, [setup],
        config(initial_equity=10, spot_only_cash=True),
    )
    assert len(result.trades) == 1
    assert result.trades[0].quantity <= 10 / result.trades[0].entry_price



def test_optional_breakeven_stop_arms_only_for_the_next_candle_long():
    data = candles([
        (100, 102, 99, 101),
        (100, 101, 99, 100),
        (100, 105, 100, 104),
    ])
    setup = BacktestSetup(data[0].timestamp, 1, 98, 104)

    result = run_backtest(data, [setup], config(breakeven_trigger_r=1.0))

    assert len(result.trades) == 1
    assert result.trades[0].exit_reason == "BREAKEVEN_STOP"
    assert result.trades[0].exit_price == 100


def test_optional_breakeven_stop_works_for_short_positions():
    data = candles([
        (100, 101, 98, 99),
        (100, 101, 99, 100),
        (100, 100, 95, 96),
    ])
    setup = BacktestSetup(data[0].timestamp, -1, 102, 96)

    result = run_backtest(data, [setup], config(breakeven_trigger_r=1.0))

    assert len(result.trades) == 1
    assert result.trades[0].exit_reason == "BREAKEVEN_STOP"
    assert result.trades[0].exit_price == 100


def test_breakeven_exit_is_disabled_by_default_and_rejects_invalid_trigger():
    data = candles([
        (100, 102, 99, 101),
        (100, 101, 99, 100),
        (100, 103, 97, 99),
    ])
    setup = BacktestSetup(data[0].timestamp, 1, 98, 104)

    unchanged = run_backtest(data, [setup], config())
    assert unchanged.trades[0].exit_reason == "STOP (pessimistic same-candle ordering)"

    with pytest.raises(ValueError, match="breakeven_trigger_r"):
        config(breakeven_trigger_r=0)


def test_daily_drawdown_halt_counts_overnight_gap_from_prior_close():
    first = datetime(2026, 1, 1, 23, 58, tzinfo=UTC)
    data = [
        Candle(first, 100, 101, 99, 100, 100),
        Candle(first + timedelta(minutes=1), 100, 101, 99, 100, 100),
        Candle(first + timedelta(minutes=2), 70, 75, 68, 70, 100),
    ]
    setup = BacktestSetup(first, 1, 90, 120)

    result = run_backtest(data, [setup], config())

    assert len(result.trades) == 1
    assert result.trades[0].exit_reason == "STOP_GAP"
    assert result.trades[0].exit_price == 70
    assert result.daily_drawdown_halts == 1
    assert result.final_equity < 9_800


def test_daily_drawdown_halt_blocks_later_same_day_entries():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    data = [
        Candle(start, 100, 101, 99, 100, 100),
        Candle(start + timedelta(minutes=1), 70, 75, 68, 70, 100),
        Candle(start + timedelta(minutes=2), 70, 71, 69, 70, 100),
        Candle(start + timedelta(minutes=3), 70, 71, 69, 70, 100),
    ]
    setups = [
        BacktestSetup(start, 1, 90, 120),
        BacktestSetup(start + timedelta(minutes=2), 1, 60, 80),
    ]

    result = run_backtest(data, setups, config())

    assert len(result.trades) == 1
    assert result.daily_drawdown_halts == 1


def test_daily_drawdown_halts_on_floating_loss_after_prior_realized_losses():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [
        (100, 101, 99, 100),
        (100, 101, 90, 90),
        (100, 101, 99, 100),
        (100, 101, 90, 90),
        (100, 101, 99.5, 100),
    ]
    data = [
        Candle(
            start + timedelta(minutes=i),
            open_price, high, low, close, 100,
        )
        for i, (open_price, high, low, close) in enumerate(rows)
    ]
    setups = [
        BacktestSetup(data[index].timestamp, 1, 90, 120)
        for index in (0, 2, 4)
    ]

    result = run_backtest(data, setups, config())

    assert len(result.trades) == 3
    assert result.trades[-1].exit_reason == "DAILY_DRAWDOWN_HALT"
    assert result.trades[-1].exit_price == 99.5
    assert result.daily_drawdown_halts == 1
    assert result.final_equity < 9_800
