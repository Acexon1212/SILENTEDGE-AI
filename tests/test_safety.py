import pytest

from silent_edge_ai.config import AppConfig, RiskConfig
from silent_edge_ai.paper import PaperOrder, validate_paper_order
from silent_edge_ai.risk import calculate_position_size, daily_drawdown_exceeded


def test_live_mode_is_rejected():
    with pytest.raises(ValueError):
        AppConfig(mode="live")


def test_risk_config_cannot_exceed_one_percent():
    with pytest.raises(ValueError):
        RiskConfig(max_risk_fraction=0.02)


def test_position_size_respects_one_percent_cap():
    decision = calculate_position_size(10_000, 100, 90, 0.01)
    assert decision.allowed
    assert decision.risk_amount == 100
    assert decision.quantity == 10


def test_invalid_buy_stop_is_rejected():
    valid, _ = validate_paper_order(PaperOrder("BTC/USD", "buy", 1, 100, 101))
    assert not valid


def test_daily_drawdown_limit():
    assert daily_drawdown_exceeded(10_000, 9_800, 0.02)
