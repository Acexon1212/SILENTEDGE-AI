from __future__ import annotations

import importlib.util
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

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


def test_dashboard_basic_auth_uses_expected_header():
    from scripts.serve_siftingio_dashboard import authorization_matches

    assert authorization_matches("Basic dXNlcjpwYXNz", "user", "pass")
    assert not authorization_matches("Basic dXNlcjpiYWQ=", "user", "pass")
    assert not authorization_matches(None, "user", "pass")



def test_dashboard_snapshot_downgrades_stale_market_analysis_to_wait():
    from scripts.serve_siftingio_dashboard import DashboardState

    now = datetime.now(UTC)
    stale_close = now - timedelta(minutes=12)
    fresh_close = now - timedelta(minutes=12)
    state = DashboardState()
    state.analyses["BTC/USD"] = {
        "analysis_time": now.isoformat(),
        "market_status": "OPEN_24_7",
        "timeframes": {
            "5m": {"closed_at": stale_close.isoformat()},
            "15m": {"closed_at": fresh_close.isoformat()},
            "1h": {"closed_at": fresh_close.isoformat()},
            "4h": {"closed_at": fresh_close.isoformat()},
        },
        "signal": {
            "action": "BUY",
            "strength": "STRONG",
            "entry": 100.0,
            "stop": 98.0,
            "tp1": 104.0,
            "tp2": 108.0,
            "reasons": ["Original research reason"],
        },
    }

    snapshot = state.snapshot(SimpleNamespace(latest_ticks={}))
    analysis = snapshot["markets"]["BTC/USD"]["analysis"]

    assert analysis["health"]["status"] == "STALE"
    assert analysis["timeframes"]["5m"]["freshness"] == "STALE"
    assert analysis["signal"]["action"] == "WAIT"
    assert analysis["signal"]["strength"] == "NONE"
    assert analysis["signal"]["entry"] is None
    assert analysis["signal"]["stop"] is None
    assert analysis["signal"]["tp1"] is None
    assert analysis["signal"]["tp2"] is None
    assert any("No fresh closed-candle update" in reason
               for reason in analysis["signal"]["reasons"])
    # Snapshot health checks must not mutate the server's stored analysis.
    assert state.analyses["BTC/USD"]["signal"]["action"] == "BUY"


def test_dashboard_snapshot_marks_closed_market_without_calling_it_stale():
    from scripts.serve_siftingio_dashboard import DashboardState

    old_close = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    state = DashboardState()
    state.analyses["EUR/USD"] = {
        "analysis_time": old_close,
        "market_status": "CLOSED",
        "timeframes": {
            timeframe: {"closed_at": old_close}
            for timeframe in ("5m", "15m", "1h", "4h")
        },
        "signal": {
            "action": "BUY",
            "strength": "STRONG",
            "entry": 1.1,
            "stop": 1.09,
            "tp1": 1.12,
            "tp2": 1.13,
            "reasons": [],
        },
    }

    snapshot = state.snapshot(SimpleNamespace(latest_ticks={}))
    analysis = snapshot["markets"]["EUR/USD"]["analysis"]

    assert analysis["health"]["status"] == "MARKET_CLOSED"
    assert analysis["timeframes"]["5m"]["freshness"] == "MARKET_CLOSED"
    assert analysis["signal"]["action"] == "WAIT"
    assert analysis["signal"]["entry"] is None



def test_provider_health_tracks_recovery_after_error():
    from scripts.serve_siftingio_dashboard import DashboardState

    state = DashboardState()
    state.set_provider_status("Kraken", "Kraken BTC/USD data error: timeout")
    assert state.provider_health["Kraken"]["status"] == "DEGRADED"
    assert state.provider_health["Kraken"]["last_error"] is not None

    state.set_provider_status("Kraken", "Bootstrapped Kraken BTC/USD closed candles")
    assert state.provider_health["Kraken"]["status"] == "CONNECTED"
    assert state.provider_health["Kraken"]["last_error"] is None
    assert state.provider_health["Kraken"]["last_success_at"] is not None


def test_dashboard_snapshot_marks_stale_quote_and_keeps_provider_health():
    from scripts.serve_siftingio_dashboard import DashboardState
    from silent_edge_ai.siftingio_live_market_data import TradeTick

    state = DashboardState()
    old = datetime.now(UTC) - timedelta(minutes=3)
    client = SimpleNamespace(
        latest_ticks={
            "EUR/USD": TradeTick("EUR/USD", old, 1.1, 0.0),
        }
    )
    state.set_provider_status("SiftingIO", "Authenticated tier=free")

    snapshot = state.snapshot(client)
    tick = snapshot["markets"]["EUR/USD"]["tick"]

    assert tick["freshness"] == "STALE"
    assert tick["age_seconds"] >= 180
    assert snapshot["provider_health"]["SiftingIO"]["status"] == "CONNECTED"


def test_degraded_provider_forces_market_analysis_to_wait():
    from scripts.serve_siftingio_dashboard import DashboardState

    now = datetime.now(UTC)
    close = now - timedelta(seconds=20)
    state = DashboardState()
    state.set_provider_status("Kraken", "Kraken BTC/USD data error: timeout")
    state.ticks["BTC/USD"] = {
        "price": 100.0,
        "time": now.isoformat(),
        "source": "Last closed 5m candle",
    }
    state.analyses["BTC/USD"] = {
        "analysis_time": now.isoformat(),
        "market_status": "OPEN_24_7",
        "timeframes": {
            timeframe: {"closed_at": close.isoformat()}
            for timeframe in ("5m", "15m", "1h", "4h")
        },
        "signal": {
            "action": "BUY",
            "strength": "STRONG",
            "entry": 100.0,
            "stop": 98.0,
            "tp1": 104.0,
            "tp2": 108.0,
            "reasons": [],
        },
    }

    snapshot = state.snapshot(SimpleNamespace(latest_ticks={}))
    analysis = snapshot["markets"]["BTC/USD"]["analysis"]

    assert analysis["health"]["status"] == "PROVIDER_DEGRADED"
    assert analysis["signal"]["action"] == "WAIT"
    assert analysis["signal"]["entry"] is None



def test_stale_quote_forces_market_analysis_to_wait():
    from scripts.serve_siftingio_dashboard import DashboardState

    now = datetime.now(UTC)
    close = now - timedelta(seconds=20)
    old_quote = now - timedelta(minutes=3)
    state = DashboardState()
    state.set_provider_status("SiftingIO", "Authenticated tier=free")
    state.ticks["EUR/USD"] = {
        "price": 1.1,
        "time": old_quote.isoformat(),
        "source": "SiftingIO quote midpoint",
    }
    state.analyses["EUR/USD"] = {
        "analysis_time": now.isoformat(),
        "market_status": "OPEN_24_7",
        "timeframes": {
            timeframe: {"closed_at": close.isoformat()}
            for timeframe in ("5m", "15m", "1h", "4h")
        },
        "signal": {
            "action": "BUY",
            "strength": "STRONG",
            "entry": 1.1,
            "stop": 1.09,
            "tp1": 1.12,
            "tp2": 1.13,
            "reasons": [],
        },
    }

    snapshot = state.snapshot(SimpleNamespace(latest_ticks={}))
    analysis = snapshot["markets"]["EUR/USD"]["analysis"]

    assert analysis["health"]["status"] == "STALE_QUOTE"
    assert analysis["signal"]["action"] == "WAIT"
    assert analysis["signal"]["entry"] is None
