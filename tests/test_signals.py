"""Tests for weighted, non-executing signal generation."""


from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.signals import (
    DEFAULT_WEIGHTS,
    SignalAction,
    SignalStrength,
    generate_signal,
)
from silent_edge_ai.signals import EvidenceGroup as G


def all_votes(value):
    return {group: value for group in DEFAULT_WEIGHTS}


def test_full_bullish_alignment_returns_buy_with_levels():
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=all_votes(1),
        entry_price=100.0,
        atr=2.0,
    )
    assert result.action == SignalAction.BUY
    assert result.buy_score == 100
    assert result.strength == SignalStrength.FULL_ALIGNMENT
    assert result.stop_loss == 97.0
    assert result.take_profit_1 == 103.0
    assert result.take_profit_2 == 106.0
    assert result.is_trade_signal is True
    assert "No order has been placed" in result.note


def test_full_bearish_alignment_returns_sell_with_levels():
    result = generate_signal(
        symbol="EUR/USD",
        category=MarketCategory.FOREX,
        votes=all_votes(-1),
        entry_price=100.0,
        atr=2.0,
    )
    assert result.action == SignalAction.SELL
    assert result.stop_loss == 103.0
    assert result.take_profit_1 == 97.0
    assert result.take_profit_2 == 94.0


def test_incomplete_evidence_forces_wait_without_inflating_score():
    votes = {
        G.TREND: 1,
        G.MOMENTUM: 1,
        G.VOLATILITY: 0,
        G.VOLUME_LIQUIDITY: None,
        G.MARKET_STRUCTURE: 1,
        G.MULTI_TIMEFRAME: 0,
    }
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=votes,
        entry_price=100,
        atr=2,
    )
    assert result.buy_score == 65
    assert result.action == SignalAction.WAIT
    assert result.data_coverage == 92


def test_core_trend_pullback_groups_are_sufficient_without_smart_money():
    votes = {group: None for group in DEFAULT_WEIGHTS}
    votes.update({
        G.TREND: 1,
        G.MARKET_STRUCTURE: 1,
        G.MULTI_TIMEFRAME: 1,
    })
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=votes,
        entry_price=100,
        atr=2,
    )
    assert result.buy_score == 85
    assert result.data_coverage == 85
    assert result.action == SignalAction.BUY
    assert result.strength == SignalStrength.STRONG



def test_structural_stop_wait_message_shows_precision_near_atr_limit():
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=all_votes(1),
        entry_price=100.0,
        atr=1.0,
        structure_stop=96.999,
    )
    assert result.action == SignalAction.WAIT
    assert any("3.001 ATR; maximum 3.000 ATR" in reason for reason in result.reasons)


def test_structural_stop_beyond_maximum_atr_distance_forces_wait():
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=all_votes(1),
        entry_price=100.0,
        atr=2.0,
        structure_stop=90.0,
    )
    assert result.action == SignalAction.WAIT
    assert result.entry is None
    assert any("structural stop is too far" in reason for reason in result.reasons)
