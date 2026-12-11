"""Tests for market registry and category-isolated research profiles."""

from dataclasses import replace

import pytest

from silent_edge_ai.indicator_profiles import (
    INDICATOR_PROFILES,
    IndicatorConfig,
    get_indicator_profile,
)
from silent_edge_ai.instruments import (
    INSTRUMENTS,
    MarketCategory,
    SessionModel,
    get_instrument,
    instruments_for,
)


def test_initial_research_instrument_registry():
    assert len(INSTRUMENTS) == 11
    assert len(instruments_for(MarketCategory.CRYPTO)) == 6
    assert len(instruments_for(MarketCategory.FOREX)) == 3
    assert len(instruments_for(MarketCategory.METALS)) == 2


def test_crypto_has_continuous_session_model():
    assert get_instrument("BTC/USD").session_model == SessionModel.CONTINUOUS_24_7
    assert get_instrument("BTC/USDT").session_model == SessionModel.CONTINUOUS_24_7


def test_usd_and_usdt_pairs_are_distinct_instruments():
    assert get_instrument("BTC/USD").symbol != get_instrument("BTC/USDT").symbol
    assert get_instrument("ETH/USDT").symbol == "ETH/USDT"
    assert get_instrument("SOL/USDT").symbol == "SOL/USDT"


def test_index_instruments_are_not_registered():
    for symbol in ("US100", "US500", "US30"):
        with pytest.raises(ValueError, match="Unknown research instrument"):
            get_instrument(symbol)


def test_execution_values_are_not_fabricated():
    spec = get_instrument("XAU/USD").execution
    assert spec.typical_spread is None
    assert spec.contract_size is None
    assert spec.leverage_assumption is None
    assert spec.commission_per_unit is None


def test_unknown_symbol_is_rejected():
    with pytest.raises(ValueError, match="Unknown research instrument"):
        get_instrument("UNKNOWN")


def test_each_category_has_its_own_profile():
    assert set(INDICATOR_PROFILES) == set(MarketCategory)
    assert len({id(profile) for profile in INDICATOR_PROFILES.values()}) == 3


def test_indicator_defaults_match_requested_research_set():
    config = get_indicator_profile(MarketCategory.CRYPTO)
    assert config.ema_periods == (20, 50, 200)
    assert (config.macd_fast, config.macd_slow, config.macd_signal) == (12, 26, 9)
    assert config.rsi_period == 14
    assert config.bollinger_period == 20
    assert config.bollinger_deviations == 2.0
    assert config.atr_period == 14


def test_invalid_macd_configuration_is_rejected():
    with pytest.raises(ValueError, match="MACD fast"):
        replace(IndicatorConfig(), macd_fast=30, macd_slow=20)
