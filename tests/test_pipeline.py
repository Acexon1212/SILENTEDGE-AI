from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import (
    _fvg_vote,
    _sequential_setup_vote,
    _structural_stop,
    analyze_market,
    rescore_market_analysis,
)
from silent_edge_ai.signals import SIGNAL_CONFIGS, EvidenceGroup, SignalAction
from silent_edge_ai.structure import (
    FairValueGap,
    StructureAnalysis,
    StructureEvent,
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

    assert result.votes[EvidenceGroup.TREND] == 1
    assert result.votes[EvidenceGroup.MULTI_TIMEFRAME] == 1
    assert result.votes[EvidenceGroup.MOMENTUM] == 0  # RSI is exhausted above the bullish band
    assert result.votes[EvidenceGroup.VOLATILITY] == 0
    assert result.votes[EvidenceGroup.VOLUME_LIQUIDITY] == 1  # relative volume confirms price above VWAP
    assert result.votes[EvidenceGroup.FAIR_VALUE_GAP] is None  # no active FVG reaction in smooth trend data
    # No confirmed BOS/CHoCH + 5m displacement pair means no structure vote.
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


def test_sequential_setup_requires_fresh_sweep_displacement_then_structure():
    setup_candles = make_candles(10)
    confirmation_candles = [
        replace(row, timestamp=row.timestamp + timedelta(minutes=20))
        for row in make_candles(10)
    ]
    sweep = StructureEvent(
        "LIQUIDITY_SWEEP", "BULLISH", 99.0,
        setup_candles[8].timestamp, 8, setup_candles[7].timestamp,
    )
    displacement = StructureEvent(
        "DISPLACEMENT", "BULLISH", 2.0,
        confirmation_candles[8].timestamp, 8, confirmation_candles[8].timestamp,
    )
    bos = StructureEvent(
        "BOS", "BULLISH", 102.0,
        confirmation_candles[9].timestamp, 9, confirmation_candles[7].timestamp,
    )
    vote, status = _sequential_setup_vote(
        StructureAnalysis((), (sweep,), ()),
        StructureAnalysis((), (displacement, bos), ()),
        setup_candles=setup_candles,
        confirmation_candles=confirmation_candles,
    )
    assert vote == 1
    assert status == "SEQUENCE_CONFIRMED"


def test_sequential_setup_rejects_stale_sweep():
    setup_candles = make_candles(10)
    confirmation_candles = [
        replace(row, timestamp=row.timestamp + timedelta(minutes=20))
        for row in make_candles(10)
    ]
    stale_sweep = StructureEvent(
        "LIQUIDITY_SWEEP", "BULLISH", 99.0,
        setup_candles[2].timestamp, 2, setup_candles[1].timestamp,
    )
    vote, status = _sequential_setup_vote(
        StructureAnalysis((), (stale_sweep,), ()),
        StructureAnalysis((), (), ()),
        setup_candles=setup_candles,
        confirmation_candles=confirmation_candles,
    )
    assert vote is None
    assert status == "WAIT: no fresh 15m liquidity sweep"


def test_sequential_setup_rejects_displacement_before_sweep():
    setup_candles = make_candles(10)
    confirmation_candles = [
        replace(row, timestamp=row.timestamp + timedelta(minutes=5))
        for row in make_candles(10)
    ]
    sweep = StructureEvent(
        "LIQUIDITY_SWEEP", "BULLISH", 99.0,
        setup_candles[8].timestamp, 8, setup_candles[7].timestamp,
    )
    old_displacement = StructureEvent(
        "DISPLACEMENT", "BULLISH", 2.0,
        confirmation_candles[7].timestamp, 7, confirmation_candles[7].timestamp,
    )
    vote, status = _sequential_setup_vote(
        StructureAnalysis((), (sweep,), ()),
        StructureAnalysis((), (old_displacement,), ()),
        setup_candles=setup_candles,
        confirmation_candles=confirmation_candles,
    )
    assert vote is None
    assert status == "WAIT: no fresh 5m displacement after the 15m sweep"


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



def test_rescoring_cannot_bypass_missing_sequential_setup_confirmation():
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
        setup_sequence_status="WAIT: no fresh 15m liquidity sweep",
    )
    permissive_policy = replace(
        SIGNAL_CONFIGS[MarketCategory.CRYPTO],
        required_groups=frozenset(),
        minimum_data_coverage=1,
    )
    result = rescore_market_analysis(blocked, permissive_policy)
    assert result.signal.action is SignalAction.WAIT
    assert result.signal.entry is None
    assert "WAIT: no fresh 15m liquidity sweep" in result.signal.reasons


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
