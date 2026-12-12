from types import SimpleNamespace

from silent_edge_ai.market_intelligence import summarize_market_intelligence
from silent_edge_ai.signals import EvidenceGroup, REQUIRED_GROUPS


def complete_votes(value=1):
    return {group: value for group in EvidenceGroup}


def directions(four_hour, one_hour, fifteen, five):
    return {
        "4h": SimpleNamespace(direction=four_hour),
        "1h": SimpleNamespace(direction=one_hour),
        "15m": SimpleNamespace(direction=fifteen),
        "5m": SimpleNamespace(direction=five),
    }


def test_market_intelligence_reports_aligned_context_without_calling_it_a_signal():
    result = summarize_market_intelligence(
        timeframes=directions(1, 1, 1, 1),
        votes=complete_votes(1),
    )

    assert result["state"] == "ALIGNED"
    assert result["higher_timeframe"] == "BULLISH"
    assert result["lower_timeframe"] == "BULLISH"
    assert result["cross_timeframe"] == "ALIGNED_BULLISH"
    assert result["counts"] == {
        "bullish": len(EvidenceGroup),
        "bearish": 0,
        "neutral": 0,
        "unavailable": 0,
        "total": len(EvidenceGroup),
    }


def test_market_intelligence_exposes_higher_lower_timeframe_conflict():
    result = summarize_market_intelligence(
        timeframes=directions(1, 1, -1, -1),
        votes=complete_votes(1),
    )

    assert result["state"] == "CONFLICTED"
    assert result["higher_timeframe"] == "BULLISH"
    assert result["lower_timeframe"] == "BEARISH"
    assert result["cross_timeframe"] == "HIGHER_LOWER_CONFLICT"
    assert any("Lower-timeframe" in reason for reason in result["conflicts"])


def test_market_intelligence_distinguishes_neutral_from_unavailable():
    votes = complete_votes(0)
    votes[EvidenceGroup.SMART_MONEY] = None
    result = summarize_market_intelligence(
        timeframes=directions(0, 0, 1, 1),
        votes=votes,
    )

    assert result["state"] == "INCOMPLETE"
    assert result["evidence"]["trend"] == "NEUTRAL"
    assert result["evidence"]["smart_money"] == "UNAVAILABLE"
    assert result["counts"]["neutral"] == len(EvidenceGroup) - 1
    assert result["counts"]["unavailable"] == 1
    assert result["missing_required"] == ["smart_money"]


def test_market_intelligence_detects_conflict_inside_timeframe_pairs():
    result = summarize_market_intelligence(
        timeframes=directions(1, -1, 1, 1),
        votes=complete_votes(0),
    )

    assert result["state"] == "CONFLICTED"
    assert result["higher_timeframe"] == "CONFLICT"
    assert "4H and 1H directions disagree" in result["conflicts"]


def test_market_intelligence_marks_missing_timeframe_direction_incomplete():
    result = summarize_market_intelligence(
        timeframes=directions(1, None, 1, 1),
        votes=complete_votes(1),
    )

    assert result["state"] == "INCOMPLETE"
    assert result["higher_timeframe"] == "INCOMPLETE"
    assert result["cross_timeframe"] == "INCOMPLETE"
