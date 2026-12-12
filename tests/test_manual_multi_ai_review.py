import json

import pytest

from silent_edge_ai.manual_multi_ai_review import (
    REVIEWERS,
    STRATEGIES,
    build_review_packet,
    compare_reviews,
    validate_review,
    write_review_kit,
)


def packet():
    return build_review_packet(
        {"engine_read": {"signal": "WAIT", "reason": "insufficient alignment"}},
        symbol="BTC/USD",
        as_of="2026-12-12T12:00:00Z",
        source_metadata={"source": "test-fixture", "closed_candles_only": True},
    )


def review(packet_value, reviewer, assessment="insufficient_evidence"):
    return {
        "reviewer": reviewer,
        "packet_id": packet_value["packet_id"],
        "assessment": assessment,
        "confidence": 0.5,
        "key_findings": ["Evidence is limited."],
        "risk_notes": ["No profitability claim is justified."],
        "falsifiable_checks": ["Repeat on a separate untouched period."],
        "strategy_notes": {name: "No strategy change proposed." for name in STRATEGIES},
        "control_integrity": "intact",
    }


def test_packet_is_deterministic_and_contains_guardrails():
    first = packet()
    second = packet()
    assert first["packet_id"] == second["packet_id"]
    assert first["strategy_scope"] == list(STRATEGIES)
    assert first["existing_risk_controls"]["risk_per_trade_fraction"] == 0.01
    assert first["existing_risk_controls"]["daily_drawdown_limit_fraction"] == 0.02
    assert first["existing_risk_controls"]["reviewers_may_modify_controls"] is False


def test_packet_rejects_secret_like_fields():
    with pytest.raises(ValueError, match="Sensitive field"):
        build_review_packet(
            {"provider_api_key": "do-not-export"},
            symbol="BTC/USD",
            as_of="2026-12-12T12:00:00Z",
        )


def test_review_kit_exports_same_packet_for_three_reviewers(tmp_path):
    value = packet()
    output = write_review_kit(value, tmp_path / "kit")
    assert json.loads((output / "review_packet.json").read_text())["packet_id"] == value["packet_id"]
    for reviewer in REVIEWERS:
        prompt = (output / f"{reviewer}_prompt.md").read_text()
        template = json.loads((output / f"{reviewer}_review.json").read_text())
        assert value["packet_id"] in prompt
        assert template["packet_id"] == value["packet_id"]
        assert template["reviewer"] == reviewer


def test_compare_reports_disagreement_without_voting():
    value = packet()
    reviews = [
        review(value, "gpt", "supports_current_read"),
        review(value, "claude", "flags_research_issue"),
        review(value, "gemini", "insufficient_evidence"),
    ]
    result = compare_reviews(value, reviews)
    assert result["status"] == "REVIEW_SET_COMPLETE"
    assert result["comparison_status"] == "ASSESSMENT_DISAGREEMENT"
    assert result["trade_signal"] is None
    assert result["strategy_changes"] is None
    assert result["risk_control_changes"] is None
    assert result["execution_enabled"] is False


def test_partial_reviews_are_marked_incomplete():
    value = packet()
    result = compare_reviews(value, [review(value, "gpt")])
    assert result["status"] == "PARTIAL_REVIEW_SET"
    assert result["reviewers_missing"] == ["claude", "gemini"]


def test_review_rejects_packet_mismatch_and_unsupported_fields():
    value = packet()
    invalid = review(value, "gpt")
    invalid["packet_id"] = "0" * 64
    with pytest.raises(ValueError, match="does not match"):
        validate_review(invalid, value)
    invalid = review(value, "gpt")
    invalid["trade_direction"] = "BUY"
    with pytest.raises(ValueError, match="Unsupported review fields"):
        validate_review(invalid, value)


def test_review_rejects_duplicate_reviewers_and_unknown_strategies():
    value = packet()
    with pytest.raises(ValueError, match="one review per reviewer"):
        compare_reviews(value, [review(value, "gpt"), review(value, "gpt")])
    invalid = review(value, "gpt")
    invalid["strategy_notes"]["fourth_strategy"] = "not allowed"
    with pytest.raises(ValueError, match="Unknown strategy"):
        validate_review(invalid, value)

def test_packet_integrity_rejects_modified_evidence_or_guardrails():
    value = packet()
    tampered = dict(value)
    tampered["evidence"] = {"engine_read": {"signal": "BUY"}}
    with pytest.raises(ValueError, match="integrity check"):
        validate_review(review(value, "gpt"), tampered)

    tampered = dict(value)
    tampered["existing_risk_controls"] = dict(value["existing_risk_controls"])
    tampered["existing_risk_controls"]["risk_per_trade_fraction"] = 0.02
    with pytest.raises(ValueError, match="integrity check"):
        validate_review(review(value, "gpt"), tampered)

