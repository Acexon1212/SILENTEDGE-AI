from types import SimpleNamespace

from scripts.serve_siftingio_dashboard import (
    DashboardState,
    evaluate_signal_builder_request,
)


def _config():
    return {
        "version": 1,
        "name": "API test",
        "rules": [{
            "id": "buy",
            "name": "Buy when trend aligned",
            "direction": "BUY",
            "group": {"logic": "ALL", "conditions": [
                {"source": "indicator", "timeframe": "4h",
                 "field": "direction", "operator": "eq", "value": 1},
                {"source": "indicator", "timeframe": "1h",
                 "field": "direction", "operator": "eq", "value": 1},
            ]},
        }],
    }


def test_signal_builder_request_evaluates_latest_symbol_snapshot():
    state = DashboardState()
    evidence = SimpleNamespace(direction=1)
    analysis = SimpleNamespace(
        timeframes={name: evidence for name in ("4h", "1h", "15m", "5m")},
        structure_4h=SimpleNamespace(events=()),
        structure_1h=SimpleNamespace(events=()),
        structure_15m=SimpleNamespace(events=()),
        structure_5m=SimpleNamespace(events=()),
    )
    state.analysis_objects["BTC/USD"] = analysis

    status, result = evaluate_signal_builder_request(
        state, {"symbol": "BTC/USD", "config": _config()}
    )

    assert status == 200
    assert result["action"] == "BUY"
    assert result["matched_rule_ids"] == ("buy",)
    assert result["note"].startswith("Research-only")


def test_signal_builder_request_fails_closed_when_analysis_is_missing():
    state = DashboardState()

    status, result = evaluate_signal_builder_request(
        state, {"symbol": "BTC/USD", "config": _config()}
    )

    assert status == 409
    assert "No closed-candle analysis" in result["error"]


def test_signal_builder_request_rejects_unsupported_symbol_and_bad_config():
    state = DashboardState()

    status, result = evaluate_signal_builder_request(
        state, {"symbol": "NOT-A-MARKET", "config": _config()}
    )
    assert status == 400
    assert "supported market symbol" in result["error"]

    state.analysis_objects["BTC/USD"] = SimpleNamespace(
        timeframes={}, structure_4h=None, structure_1h=None,
        structure_15m=None, structure_5m=None,
    )
    status, result = evaluate_signal_builder_request(
        state, {"symbol": "BTC/USD", "config": {"rules": []}}
    )
    assert status == 400
    assert "non-empty tuple of rules" in result["error"]
