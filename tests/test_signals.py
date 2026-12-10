"""Tests for weighted, non-executing signal generation."""

import pytest

from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.signals import (
    DEFAULT_WEIGHTS,
    SignalAction,
    SignalConfig,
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


def test_60_points_remains_watch_and_does_not_signal():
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
    assert result.buy_score == 60
    assert result.action == SignalAction.WAIT
    assert result.strength == SignalStrength.WATCH


def test_70_point_signal_with_mandatory_groups_and_coverage():
    votes = {
        G.TREND: 1,
        G.MOMENTUM: 1,
        G.VOLATILITY: 1,
        G.VOLUME_LIQUIDITY: 0,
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
    assert result.buy_score == 70
    assert result.action == SignalAction.BUY
    assert result.strength == SignalStrength.QUALIFIED


def test_missing_required_group_forces_wait():
    votes = all_votes(1)
    votes[G.MULTI_TIMEFRAME] = None
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=votes,
        entry_price=100,
        atr=2,
    )
    assert result.action == SignalAction.WAIT
    assert result.entry is None


def test_missing_optional_group_does_not_inflate_score():
    votes = all_votes(1)
    votes[G.VOLUME_LIQUIDITY] = None
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=votes,
        entry_price=100,
        atr=2,
    )
    assert result.buy_score == 90
    assert result.data_coverage == 90


def test_structure_stop_is_used_when_valid():
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=all_votes(1),
        entry_price=100,
        atr=2,
        structure_stop=96.5,
    )
    assert result.stop_loss == 96.5
    assert result.take_profit_1 == 103.5
    assert result.take_profit_2 == 107.0


def test_invalid_structure_stop_forces_wait():
    result = generate_signal(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        votes=all_votes(1),
        entry_price=100,
        atr=2,
        structure_stop=101,
    )
    assert result.action == SignalAction.WAIT


def test_too_low_alignment_forces_wait():
    votes = {
        G.TREND: 1,
        G.MOMENTUM: 0,
        G.VOLATILITY: 0,
        G.VOLUME_LIQUIDITY: 0,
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
    assert result.action == SignalAction.WAIT


def test_category_policies_are_distinct_objects():
    from silent_edge_ai.signals import SIGNAL_CONFIGS
    assert len({id(config) for config in SIGNAL_CONFIGS.values()}) == 4


def test_invalid_weights_rejected():
    weights = dict(DEFAULT_WEIGHTS)
    weights[G.TREND] = 30
    with pytest.raises(ValueError, match="total 100"):
        SignalConfig(weights=weights)
