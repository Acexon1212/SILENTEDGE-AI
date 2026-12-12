from collections import Counter
from datetime import UTC, datetime, timedelta

from silent_edge_ai.backtest import BacktestConfig, BacktestSetup, run_backtest
from silent_edge_ai.models import Candle


def _candles(rows):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return tuple(
        Candle(
            timestamp=start + timedelta(minutes=index),
            open=row[0],
            high=row[1],
            low=row[2],
            close=row[3],
            volume=100,
        )
        for index, row in enumerate(rows)
    )


def _config(**overrides):
    values = {
        "initial_equity": 10_000.0,
        "risk_fraction": 0.01,
        "spread_price": 0.0,
        "slippage_fraction": 0.0,
        "commission_fraction_per_side": 0.0,
    }
    values.update(overrides)
    return BacktestConfig(**values)


def test_every_setup_receives_one_audit_outcome():
    data = _candles([
        (100, 101, 99, 100),
        (100, 101, 99, 100),
        (100, 106, 99, 105),
        (105, 106, 104, 105),
    ])
    setups = (
        BacktestSetup(data[0].timestamp, 1, 98, 105),
        BacktestSetup(data[1].timestamp, 1, 98, 105),
        BacktestSetup(data[3].timestamp + timedelta(minutes=1), 1, 98, 105),
    )

    result = run_backtest(data, setups, _config())

    assert len(result.setup_audit) == len(setups)
    reasons = Counter(item.reason for item in result.setup_audit)
    assert reasons == {
        "TRADE_RECORDED": 1,
        "POSITION_ALREADY_OPEN": 1,
        "NO_ENTRY_CANDLE": 1,
    }


def test_spot_only_short_skip_is_audited():
    data = _candles([
        (100, 101, 99, 100),
        (100, 101, 99, 100),
        (100, 101, 99, 100),
    ])
    setup = BacktestSetup(data[0].timestamp, -1, 102, 98)

    result = run_backtest(data, [setup], _config(spot_only_cash=True))

    assert result.trades == ()
    assert len(result.setup_audit) == 1
    assert result.setup_audit[0].outcome == "SKIPPED"
    assert result.setup_audit[0].reason == "SHORT_SKIPPED_SPOT_ONLY"


def test_cash_cap_exposes_nominal_and_effective_stop_risk():
    data = _candles([
        (100, 101, 99.95, 100),
        (100, 106, 99.95, 105),
    ])
    setup = BacktestSetup(data[0].timestamp, 1, 99.9, 105)

    result = run_backtest(
        data,
        [setup],
        _config(initial_equity=10.0, spot_only_cash=True),
    )

    trade = result.trades[0]
    audit = result.setup_audit[0]
    assert trade.cash_capped is True
    assert trade.risk_budget_usd == 0.1
    assert trade.modeled_stop_risk_usd < trade.risk_budget_usd
    assert trade.modeled_stop_risk_usd == audit.modeled_stop_risk_usd
    assert trade.effective_r_multiple == trade.net_pnl / trade.modeled_stop_risk_usd
    assert trade.r_multiple == trade.net_pnl / trade.risk_budget_usd
    assert audit.reason == "TRADE_RECORDED"
    assert audit.cash_capped is True
