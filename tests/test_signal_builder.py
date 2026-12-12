from types import SimpleNamespace

import pytest

from silent_edge_ai.signal_builder import (
    RuleCondition,
    RuleGroup,
    SignalBuilderConfig,
    evaluate_signal_builder,
)


def _analysis(*, rsi=58.0, direction_4h=1, events=()):
    return SimpleNamespace(
        timeframes={
            "4h": SimpleNamespace(direction=direction_4h, rsi=rsi, ema_20=105.0),
            "1h": SimpleNamespace(direction=1, rsi=55.0, ema_20=104.0),
            "15m": SimpleNamespace(direction=1, rsi=52.0, ema_20=103.0),
            "5m": SimpleNamespace(direction=1, rsi=61.0, ema_20=106.0),
        },
        structure_5m=SimpleNamespace(events=events),
        structure_15m=SimpleNamespace(events=()),
        structure_1h=SimpleNamespace(events=()),
        structure_4h=SimpleNamespace(events=()),
    )


def _config():
    return SignalBuilderConfig.from_mapping({
        "version": 1,
        "name": "Trend continuation test",
        "rules": [{
            "id": "buy-trend",
            "name": "Buy trend",
            "direction": "BUY",
            "group": {
                "logic": "ALL",
                "conditions": [
                    {"source": "indicator", "timeframe": "4h",
                     "field": "direction", "operator": "eq", "value": 1},
                    {"logic": "ANY", "conditions": [
                        {"source": "indicator", "timeframe": "1h",
                         "field": "rsi", "operator": "gte", "value": 50},
                        {"source": "structure_event", "timeframe": "5m",
                         "event": "BOS", "direction": "BULLISH", "operator": "present"},
                    ]},
                ],
            },
        }],
    })


def test_nested_all_any_rule_matches_and_round_trips():
    config = _config()
    decision = evaluate_signal_builder(_analysis(rsi=58), config)

    assert decision.action == "BUY"
    assert decision.matched_rule_ids == ("buy-trend",)
    restored = SignalBuilderConfig.from_mapping(config.to_dict())
    assert restored.to_dict() == config.to_dict()


def test_unavailable_indicator_never_matches_an_all_group():
    config = SignalBuilderConfig.from_mapping({
        "rules": [{
            "id": "missing",
            "name": "Missing RSI",
            "direction": "BUY",
            "group": {"logic": "ALL", "conditions": [
                {"source": "indicator", "timeframe": "4h",
                 "field": "macd_histogram", "operator": "gt", "value": 0},
            ]},
        }],
    })
    decision = evaluate_signal_builder(_analysis(), config)

    assert decision.action == "WAIT"
    assert decision.traces[0].group.children[0].status == "UNAVAILABLE"


def test_opposing_rules_return_wait_instead_of_picking_a_side():
    shared_group = RuleGroup("ALL", (
        RuleCondition("indicator", "5m", "gte", field="rsi", value=40),
    ))
    base = type(_config().rules[0])(
        rule_id="buy-trend",
        name="Buy trend",
        direction="BUY",
        group=shared_group,
    )
    sell = type(base)(
        rule_id="sell-trend",
        name="Sell trend",
        direction="SELL",
        group=shared_group,
    )
    decision = evaluate_signal_builder(
        _analysis(rsi=58), SignalBuilderConfig((base, sell))
    )

    assert decision.action == "WAIT"
    assert set(decision.matched_rule_ids) == {"buy-trend", "sell-trend"}
    assert "conflicting BUY and SELL" in decision.reasons[0]


@pytest.mark.parametrize("raw", [
    {"source": "indicator", "timeframe": "2m", "field": "rsi", "operator": "gt", "value": 50},
    {"source": "indicator", "timeframe": "5m", "field": "unknown", "operator": "gt", "value": 50},
    {"source": "indicator", "timeframe": "5m", "field": "rsi", "operator": "crosses", "value": 50},
    {"source": "structure_event", "timeframe": "5m", "event": "BOS",
     "direction": "UP", "operator": "present"},
])
def test_invalid_condition_configuration_is_rejected(raw):
    with pytest.raises(ValueError):
        RuleCondition.from_mapping(raw)


def test_duplicate_rule_ids_are_rejected():
    rule = _config().rules[0].to_dict()
    with pytest.raises(ValueError, match="unique"):
        SignalBuilderConfig.from_mapping({"rules": [rule, rule]})
