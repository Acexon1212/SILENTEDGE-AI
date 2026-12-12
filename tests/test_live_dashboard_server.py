from __future__ import annotations

import importlib.util
from datetime import UTC, datetime

from silent_edge_ai.models import Candle
from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveAnalyzer


def test_live_dashboard_module_can_be_imported_without_starting_server():
    path = "scripts/serve_siftingio_dashboard.py"
    spec = importlib.util.spec_from_file_location("serve_siftingio_dashboard", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.SYMBOLS == ("BTC/USD", "ETH/USD", "SOL/USD", "BTC/USDT", "ETH/USDT", "SOL/USDT", "EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")


def test_live_analyzer_history_snapshot_is_immutable_copy():
    analyzer = SiftingIOLiveAnalyzer.__new__(SiftingIOLiveAnalyzer)
    from collections import deque
    analyzer._history = {
        "EUR/USD": {
            "5m": deque([Candle(datetime(2026, 12, 11, 12, 0, tzinfo=UTC), 1, 2, 0.5, 1.5, 0)])
        }
    }
    snapshot = analyzer.history_snapshot("EUR/USD")
    assert isinstance(snapshot["5m"], tuple)
    assert snapshot["5m"][0].close == 1.5
    analyzer._history["EUR/USD"]["5m"].append(
        Candle(datetime(2026, 12, 11, 12, 5, tzinfo=UTC), 1.5, 2, 1, 1.8, 0)
    )
    assert len(snapshot["5m"]) == 1


def test_support_resistance_uses_nearest_confirmed_swings_on_each_side_of_price():
    from types import SimpleNamespace

    from scripts.serve_siftingio_dashboard import support_resistance_levels

    swings = [
        SimpleNamespace(kind="LOW", price=95.0),
        SimpleNamespace(kind="LOW", price=99.0),
        SimpleNamespace(kind="LOW", price=97.0),
        SimpleNamespace(kind="LOW", price=101.0),
        SimpleNamespace(kind="HIGH", price=105.0),
        SimpleNamespace(kind="HIGH", price=102.0),
        SimpleNamespace(kind="HIGH", price=98.0),
        SimpleNamespace(kind="HIGH", price=108.0),
    ]

    result = support_resistance_levels(swings, 100.0)

    assert result["basis"] == "CONFIRMED_SWING_PIVOTS"
    assert result["supports"] == [99.0, 97.0, 95.0]
    assert result["resistances"] == [102.0, 105.0, 108.0]
    assert result["nearest_support"] == 99.0
    assert result["nearest_resistance"] == 102.0


def test_support_resistance_empty_when_no_pivots_exist_on_price_sides():
    from scripts.serve_siftingio_dashboard import support_resistance_levels

    result = support_resistance_levels([], 100.0)

    assert result["supports"] == []
    assert result["resistances"] == []
    assert result["nearest_support"] is None
    assert result["nearest_resistance"] is None


def test_dashboard_basic_auth_uses_expected_header():
    from scripts.serve_siftingio_dashboard import authorization_matches

    assert authorization_matches("Basic dXNlcjpwYXNz", "user", "pass")
    assert not authorization_matches("Basic dXNlcjpiYWQ=", "user", "pass")
    assert not authorization_matches(None, "user", "pass")
