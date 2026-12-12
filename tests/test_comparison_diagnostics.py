from types import SimpleNamespace

from scripts.compare_btcusd_signal_policies import _directional_side_metrics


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
