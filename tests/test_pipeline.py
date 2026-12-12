from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import (
    _fvg_vote,
    _structural_stop,
    analyze_market,
    rescore_market_analysis,
)
from silent_edge_ai.signals import SIGNAL_CONFIGS, EvidenceGroup, SignalAction
from silent_edge_ai.structure import (
    FairValueGap,
    StructureAnalysis,
    SwingPoint,
)


def make_candles(count=220, *, rising=True):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = []
    for index in range(count):
        base = 100 + index * (0.2 if rising else -0.2)
        close = base + (0.05 if rising else -0.05)
        candles.append(Candle(
            timestamp=start + timedelta(minutes=index),
            open=base,
            high=max(base, close) + 0.5,
            low=min(base, close) - 0.5,
            close=close,
            volume=100 + index,
        ))
    return candles


def market_data():
    return {timeframe: make_candles() for timeframe in ("4h", "1h", "15m", "5m")}


def test_pipeline_derives_votes_from_closed_candles_and_waits_without_structure():
    result = analyze_market(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=market_data(),
    )

    # A smooth monotonic series has aligned EMAs but no confirmed 4H
    # higher-high / higher-low pivots, so the higher-timeframe context remains
    # unavailable rather than treating EMA stacking alone as a complete trend.
    assert result.votes[EvidenceGroup.TREND] is None
    assert result.votes[EvidenceGroup.MULTI_TIMEFRAME] is None
    # The diagnostics must show which independent 4H gate is available:
    # smooth rising prices produce EMA direction but no confirmed swing pair.
    assert result.four_hour_ema_direction == 1
    assert result.four_hour_swing_direction is None
    assert result.four_hour_combined_direction is None
    assert result.one_hour_ema_direction == 1
    assert result.final_context_direction is None
    assert result.votes[EvidenceGroup.MOMENTUM] == 0  # RSI is exhausted above the bullish band
    assert result.votes[EvidenceGroup.VOLATILITY] == 0
    assert result.votes[EvidenceGroup.VOLUME_LIQUIDITY] == 1  # relative volume confirms price above VWAP
    assert result.votes[EvidenceGroup.FAIR_VALUE_GAP] is None  # no active FVG reaction in smooth trend data
    # No 15m EMA20 pullback plus later 5m BOS/CHoCH means no structure vote.
    assert result.votes[EvidenceGroup.MARKET_STRUCTURE] is None
    assert result.signal.action is SignalAction.WAIT
    assert result.signal.entry is None
    # Structure diagnostics and chart-pattern scans are available independently
    # on every chart timeframe, not only the 15m/5m signal setup pair.
    assert result.structure_4h is not None
    assert result.structure_1h is not None
    assert result.structure_15m is not None
    assert result.structure_5m is not None
    assert set(result.chart_patterns_by_timeframe) == {"4h", "1h", "15m", "5m"}
    assert set(result.candlestick_patterns_by_timeframe) == {"4h", "1h", "15m", "5m"}


def test_pipeline_rejects_missing_timeframe():
    data = market_data()
    del data["5m"]
    with pytest.raises(ValueError, match="Missing timeframes"):
        analyze_market(
            symbol="BTC/USD",
            category=MarketCategory.CRYPTO,
            candles_by_timeframe=data,
        )


def test_pipeline_rejects_non_chronological_timeframe():
    data = market_data()
    data["1h"] = list(reversed(data["1h"]))
    with pytest.raises(ValueError, match="strictly chronological"):
        analyze_market(
            symbol="BTC/USD",
            category=MarketCategory.CRYPTO,
            candles_by_timeframe=data,
        )


def test_pipeline_keeps_insufficient_history_unavailable():
    data = {timeframe: make_candles(30) for timeframe in ("4h", "1h", "15m", "5m")}
    result = analyze_market(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=data,
    )
    assert result.votes[EvidenceGroup.TREND] is None
    assert result.votes[EvidenceGroup.MULTI_TIMEFRAME] is None
    assert result.signal.action is SignalAction.WAIT



def test_rescored_cached_analysis_matches_direct_policy_analysis():
    data = market_data()
    base = SIGNAL_CONFIGS[MarketCategory.CRYPTO]
    policy = replace(
        base,
        required_groups=base.required_groups - {EvidenceGroup.SMART_MONEY},
        minimum_signal_score=65,
    )

    cached_evidence = analyze_market(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=data,
    )
    cached_result = rescore_market_analysis(cached_evidence, policy)
    direct_result = analyze_market(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=data,
        signal_config=policy,
    )

    assert cached_result.signal == direct_result.signal



def test_rescoring_cannot_bypass_missing_primary_playbook_confirmation():
    data = market_data()
    analysis = analyze_market(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=data,
    )
    bullish_votes = {group: 1 for group in SIGNAL_CONFIGS[MarketCategory.CRYPTO].weights}
    blocked = replace(
        analysis,
        votes=bullish_votes,
        setup_sequence_status="WAIT: no 15m EMA20 pullback and rejection",
    )
    permissive_policy = replace(
        SIGNAL_CONFIGS[MarketCategory.CRYPTO],
        required_groups=frozenset(),
        minimum_data_coverage=1,
    )
    result = rescore_market_analysis(blocked, permissive_policy)
    assert result.signal.action is SignalAction.WAIT
    assert result.signal.entry is None
    assert "WAIT: no 15m EMA20 pullback and rejection" in result.signal.reasons


def test_pipeline_marks_volume_evidence_unavailable_when_provider_has_no_live_volume():
    result = analyze_market(
        symbol="EUR/USD",
        category=MarketCategory.FOREX,
        candles_by_timeframe=market_data(),
        volume_available=False,
    )
    assert result.votes[EvidenceGroup.VOLUME_LIQUIDITY] is None
    assert result.liquidity_intelligence.directional_vote is None


def test_forex_weekend_calendar_forces_wait():
    data = market_data()
    weekend_start = datetime(2026, 12, 13, 16, tzinfo=UTC)
    for timeframe, rows in data.items():
        data[timeframe] = [
            replace(row, timestamp=weekend_start + timedelta(minutes=index))
            for index, row in enumerate(rows)
        ]
    result = analyze_market(
        symbol="EUR/USD",
        category=MarketCategory.FOREX,
        candles_by_timeframe=data,
        volume_available=False,
    )
    assert result.market_status == "CLOSED"
    assert result.signal.action is SignalAction.WAIT
    assert any("market calendar reports" in reason for reason in result.signal.reasons)



def test_forex_friday_close_is_checked_at_candle_close():
    data = market_data()
    friday_start = datetime(2026, 12, 11, 18, 16, tzinfo=UTC)
    for timeframe, rows in data.items():
        data[timeframe] = [
            replace(row, timestamp=friday_start + timedelta(minutes=index))
            for index, row in enumerate(rows)
        ]
    result = analyze_market(
        symbol="EUR/USD",
        category=MarketCategory.FOREX,
        candles_by_timeframe=data,
        volume_available=False,
    )
    assert result.market_status == "CLOSED"
    assert result.signal.action is SignalAction.WAIT



def test_bullish_fvg_reaction_votes_bullish():
    candles = make_candles(4)
    candles[-1] = replace(candles[-1], open=101.7, high=102.2, low=101.6, close=101.9)
    gap = FairValueGap(
        direction="BULLISH", lower=101.0, upper=102.0,
        time=candles[2].timestamp, candle_index=2,
        middle_candle_time=candles[1].timestamp,
    )
    assert _fvg_vote(candles, StructureAnalysis((), (), (gap,))) == 1


def test_bearish_fvg_reaction_votes_bearish():
    candles = make_candles(4)
    candles[-1] = replace(candles[-1], open=101.3, high=101.4, low=100.6, close=101.1)
    gap = FairValueGap(
        direction="BEARISH", lower=101.0, upper=102.0,
        time=candles[2].timestamp, candle_index=2,
        middle_candle_time=candles[1].timestamp,
    )
    assert _fvg_vote(candles, StructureAnalysis((), (), (gap,))) == -1


def test_bullish_fvg_close_through_invalidation_is_ignored():
    candles = make_candles(4)
    candles[-1] = replace(candles[-1], open=100.8, high=101.2, low=100.5, close=100.9)
    gap = FairValueGap(
        direction="BULLISH", lower=101.0, upper=102.0,
        time=candles[2].timestamp, candle_index=2,
        middle_candle_time=candles[1].timestamp,
    )
    assert _fvg_vote(candles, StructureAnalysis((), (), (gap,))) is None


def test_bearish_fvg_full_traversal_is_ignored():
    candles = make_candles(4)
    candles[-1] = replace(candles[-1], open=101.5, high=102.1, low=100.8, close=101.2)
    gap = FairValueGap(
        direction="BEARISH", lower=101.0, upper=102.0,
        time=candles[2].timestamp, candle_index=2,
        middle_candle_time=candles[1].timestamp,
    )
    assert _fvg_vote(candles, StructureAnalysis((), (), (gap,))) is None



def test_structural_stop_uses_latest_confirmed_5m_swing_without_15m_timestamp_filter():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    structure = StructureAnalysis(
        swings=(
            SwingPoint("LOW", 95.0, start, start, 0, 2),
            SwingPoint("LOW", 97.0, start + timedelta(minutes=5),
                       start + timedelta(minutes=15), 3, 5),
            SwingPoint("HIGH", 105.0, start, start, 0, 2),
            SwingPoint("HIGH", 103.0, start + timedelta(minutes=5),
                       start + timedelta(minutes=15), 3, 5),
        ),
        events=(),
        fair_value_gaps=(),
    )

    assert _structural_stop(structure, 1, 100.0) == 97.0
    assert _structural_stop(structure, -1, 100.0) == 103.0
    assert _structural_stop(structure, 0, 100.0) is None
