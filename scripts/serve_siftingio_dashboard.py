"""Run the read-only SILENT EDGE AI live market dashboard.

Requires SIFTINGIO_API_KEY in the environment. No order endpoints exist.
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import os
import threading
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from enum import Enum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from silent_edge_ai.kraken_live_analysis import KrakenLiveAnalyzer
from silent_edge_ai.kraken_trade_data import KrakenPublicTradesClient
from silent_edge_ai.market_intelligence import summarize_market_intelligence
from silent_edge_ai.okx_live_analysis import OKXLiveAnalyzer
from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveAnalyzer
from silent_edge_ai.siftingio_live_market_data import SiftingIOLiveClient
from silent_edge_ai.support_resistance import analyze_support_resistance

ROOT = Path(__file__).resolve().parents[1]
HTML_PATH = ROOT / "dashboard" / "live.html"
FX_METAL_SYMBOLS = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")
CRYPTO_SYMBOLS = ("BTC/USD", "ETH/USD", "SOL/USD", "BTC/USDT", "ETH/USDT", "SOL/USDT")
SYMBOLS = CRYPTO_SYMBOLS + FX_METAL_SYMBOLS
TIMEFRAME_DELTAS = {
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "1h": timedelta(hours=1),
    "4h": timedelta(hours=4),
}


def authorization_matches(header: str | None, username: str, password: str) -> bool:
    """Constant-time comparison for the dashboard's HTTP Basic credentials."""
    expected = "Basic " + base64.b64encode(
        f"{username}:{password}".encode()
    ).decode("ascii")
    return hmac.compare_digest(header or "", expected)


def iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value else None


def enum_value(value: Any) -> Any:
    return value.value if isinstance(value, Enum) else value


def _price_level_payload(level: Any) -> dict[str, Any]:
    """Serialize a confirmed swing level without losing its provenance."""
    return {
        "side": level.side,
        "price": level.price,
        "pivot_time": iso(level.pivot_time),
        "confirmed_time": iso(level.confirmed_time),
        "age_bars": level.age_bars,
        "distance_percent": level.distance_percent,
        "status": level.status,
    }


def _fvg_status(gap: Any, candles: list[Any]) -> str:
    """Classify a closed-candle FVG by subsequent price interaction."""
    later = candles[gap.candle_index + 1:]
    if not later:
        return "FRESH"
    if gap.direction == "BULLISH":
        if any(c.close < gap.lower for c in later):
            return "INVALIDATED"
        if any(c.low <= gap.lower for c in later):
            return "FILLED"
        if any(c.low <= (gap.lower + gap.upper) / 2 for c in later):
            return "MIDPOINT MITIGATED"
        if any(c.low <= gap.upper for c in later):
            return "TOUCHED"
    else:
        if any(c.close > gap.upper for c in later):
            return "INVALIDATED"
        if any(c.high >= gap.upper for c in later):
            return "FILLED"
        if any(c.high >= (gap.lower + gap.upper) / 2 for c in later):
            return "MIDPOINT MITIGATED"
        if any(c.high >= gap.lower for c in later):
            return "TOUCHED"
    return "FRESH"


class DashboardState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.status = "STARTING"
        self.status_message = "Waiting for authenticated market-data connection"
        self.updated_at: str | None = None
        self.analyses: dict[str, dict[str, Any]] = {}
        self.ticks: dict[str, dict[str, Any]] = {}
        self.errors: list[str] = []
        self.provider_health: dict[str, dict[str, Any]] = {
            name: {
                "status": "STARTING",
                "message": "Waiting for first provider event",
                "last_event_at": None,
                "last_success_at": None,
                "last_error": None,
            }
            for name in ("Kraken", "OKX", "SiftingIO")
        }

    def set_provider_status(self, provider: str, message: str) -> None:
        """Record provider-specific lifecycle and recovery information."""
        if provider not in self.provider_health:
            raise ValueError(f"Unknown market-data provider: {provider}")
        now = iso(datetime.now(UTC))
        lowered = message.lower()
        with self.lock:
            item = self.provider_health[provider]
            item["message"] = message
            item["last_event_at"] = now
            if any(word in lowered for word in ("fatal", "error", "failed", "failure")):
                item["status"] = "DEGRADED"
                item["last_error"] = message
            elif "connecting" in lowered:
                item["status"] = "CONNECTING"
            elif any(word in lowered for word in (
                "authenticated", "bootstrapped", "updated", "acknowledged"
            )):
                item["status"] = "CONNECTED"
                item["last_success_at"] = now
                item["last_error"] = None
            self.updated_at = now

    def set_status(self, message: str) -> None:
        with self.lock:
            self.status_message = message
            lowered = message.lower()
            if "fatal" in lowered or "error" in lowered:
                self.status = "DEGRADED"
            elif "authenticated" in lowered:
                self.status = "CONNECTED"
            elif "connecting" in lowered:
                self.status = "CONNECTING"
            self.updated_at = iso(datetime.now(UTC))

    def update(self, analyzer: SiftingIOLiveAnalyzer, symbol: str, analysis: Any) -> None:
        histories = analyzer.history_snapshot(symbol)
        signal = analysis.signal
        now = datetime.now(UTC)
        structures: dict[str, Any] = {}
        for timeframe, structure in (
            ("4h", analysis.structure_4h),
            ("1h", analysis.structure_1h),
            ("15m", analysis.structure_15m),
            ("5m", analysis.structure_5m),
        ):
            level_analysis = analyze_support_resistance(
                candles=histories[timeframe],
                structure=structure,
                timeframe=timeframe,
            )
            structures[timeframe] = {
                "support_resistance": {
                    "timeframe": level_analysis.timeframe,
                    "reference_close": level_analysis.reference_close,
                    "support": [_price_level_payload(item) for item in level_analysis.support],
                    "resistance": [_price_level_payload(item) for item in level_analysis.resistance],
                    "swept": [_price_level_payload(item) for item in level_analysis.swept],
                    "broken": [_price_level_payload(item) for item in level_analysis.broken],
                },
                "events": [
                    {"kind": item.kind, "direction": item.direction, "price": item.price,
                     "time": iso(item.time)}
                    for item in structure.events[-12:]
                ],
                "gaps": [
                    {
                        "direction": gap.direction,
                        "lower": gap.lower,
                        "upper": gap.upper,
                        "midpoint": (gap.lower + gap.upper) / 2,
                        "size": gap.upper - gap.lower,
                        "size_percent": ((gap.upper - gap.lower) / max(abs(gap.lower), 1e-12)) * 100,
                        "time": iso(gap.time),
                        "candle_index": gap.candle_index,
                        "age_bars": max(0, len(histories[timeframe]) - 1 - gap.candle_index),
                        "status": _fvg_status(gap, histories[timeframe]),
                        "last_close": histories[timeframe][-1].close,
                    }
                    for gap in structure.fair_value_gaps[-20:]
                ],
                "swings": [
                    {"kind": item.kind, "price": item.price, "pivot_time": iso(item.pivot_time),
                     "confirmed_time": iso(item.confirmed_time)}
                    for item in structure.swings[-12:]
                ],
            }
        payload = {
            "symbol": symbol,
            "analysis_time": iso(now),
            "candle_time": iso(analysis.timeframes["5m"].timestamp)
            if hasattr(analysis.timeframes["5m"], "timestamp") else iso(histories["5m"][-1].timestamp),
            "initial": bool(getattr(analysis, "initial", False)),
            "signal": {
                "action": enum_value(signal.action),
                "strength": enum_value(signal.strength),
                "buy_score": signal.buy_score,
                "sell_score": signal.sell_score,
                "coverage": signal.data_coverage,
                "entry": signal.entry,
                "stop": signal.stop_loss,
                "tp1": signal.take_profit_1,
                "tp2": signal.take_profit_2,
                "reasons": list(signal.reasons),
            },
            "votes": {group.value: value for group, value in analysis.votes.items()},
            "intelligence": summarize_market_intelligence(
                timeframes=analysis.timeframes,
                votes=analysis.votes,
            ),
            "timeframes": {
                timeframe: {
                    "timestamp": iso(rows[-1].timestamp),
                    "closed_at": iso(rows[-1].timestamp + TIMEFRAME_DELTAS[timeframe]),
                    "close_age_seconds": max(
                        0.0,
                        (now - (rows[-1].timestamp + TIMEFRAME_DELTAS[timeframe])).total_seconds(),
                    ),
                    "freshness": (
                        "MARKET_CLOSED"
                        if getattr(analysis, "market_status", None) == "CLOSED"
                        else "FRESH"
                        if (now - (rows[-1].timestamp + TIMEFRAME_DELTAS[timeframe])).total_seconds()
                        <= max(90.0, 2.0 * TIMEFRAME_DELTAS[timeframe].total_seconds())
                        else "STALE"
                    ),
                    "count": len(rows),
                    "close": rows[-1].close,
                    "ema20": analysis.timeframes[timeframe].ema_20,
                    "ema50": analysis.timeframes[timeframe].ema_50,
                    "ema200": analysis.timeframes[timeframe].ema_200,
                    "rsi": analysis.timeframes[timeframe].rsi,
                    "atr": analysis.timeframes[timeframe].atr,
                    "bollinger_width": analysis.timeframes[timeframe].bollinger_width,
                    "relative_volume": analysis.timeframes[timeframe].relative_volume,
                    "direction": analysis.timeframes[timeframe].direction,
                    "candles": [
                        {"time": iso(c.timestamp), "open": c.open, "high": c.high,
                         "low": c.low, "close": c.close}
                        for c in rows[-120:]
                    ],
                }
                for timeframe, rows in histories.items()
            },
            "structures": structures,
            "candlesticks": list(analysis.latest_candlestick_patterns),
            "candlestick_patterns_by_timeframe": {
                timeframe: list(patterns)
                for timeframe, patterns in analysis.candlestick_patterns_by_timeframe.items()
            },
            "chart_patterns": list(analysis.latest_chart_patterns),
            "chart_patterns_by_timeframe": {
                timeframe: list(patterns)
                for timeframe, patterns in analysis.chart_patterns_by_timeframe.items()
            },
            "sessions": list(analysis.active_sessions),
            "market_status": analysis.market_status,
            "market_status_reason": analysis.market_status_reason,
            "liquidity": asdict(analysis.liquidity_intelligence),
        }
        provider = (
            "Kraken" if symbol in ("BTC/USD", "ETH/USD", "SOL/USD")
            else "OKX" if symbol in ("BTC/USDT", "ETH/USDT", "SOL/USDT")
            else "SiftingIO"
        )
        self.set_provider_status(provider, f"Analysis refreshed for {symbol}")
        with self.lock:
            self.analyses[symbol] = payload
            last_candle = histories["5m"][-1]
            self.ticks[symbol] = {"price": last_candle.close, "time": iso(last_candle.timestamp + timedelta(minutes=5)), "bid": None, "ask": None, "source": "Last closed 5m candle"}
            self.updated_at = iso(datetime.now(UTC))
            self.status = "CONNECTED"

    def snapshot(self, client: SiftingIOLiveClient, okx_client: Any | None = None, kraken_trade_client: Any | None = None) -> dict[str, Any]:
        with self.lock:
            ticks = deepcopy(self.ticks)
            analyses = deepcopy(self.analyses)
            status = self.status
            message = self.status_message
            updated = self.updated_at
            provider_health = deepcopy(self.provider_health)
        if okx_client is not None and hasattr(okx_client, "volume_profile_snapshot"):
            for symbol in ("BTC/USDT", "ETH/USDT", "SOL/USDT"):
                if symbol in analyses:
                    analyses[symbol]["volume_profile"] = okx_client.volume_profile_snapshot(symbol)
        if kraken_trade_client is not None and hasattr(kraken_trade_client, "volume_profile_snapshot"):
            for symbol in ("BTC/USD", "ETH/USD", "SOL/USD"):
                if symbol in analyses:
                    analyses[symbol]["volume_profile"] = kraken_trade_client.volume_profile_snapshot(symbol)
        for symbol, tick in {**(okx_client.latest_ticks if okx_client else {}), **client.latest_ticks}.items():
            ticks[symbol] = {
                "price": tick.price,
                "time": iso(tick.timestamp),
                "bid": None,
                "ask": None,
                "source": (
                    "OKX public trade" if symbol in ("BTC/USDT", "ETH/USDT", "SOL/USDT")
                    else "SiftingIO quote midpoint"
                ),
            }
        now = datetime.now(UTC)
        for analysis in analyses.values():
            profiles = analysis.get("volume_profile")
            if not isinstance(profiles, dict):
                continue
            for profile in profiles.values():
                if not isinstance(profile, dict) or profile.get("status") != "READY":
                    continue
                try:
                    last_trade = datetime.fromisoformat(profile["window_end"])
                    if last_trade.tzinfo is None:
                        raise ValueError("profile window_end must be timezone-aware")
                    age = max(0.0, (now - last_trade.astimezone(UTC)).total_seconds())
                    profile["age_seconds"] = age
                    profile["freshness"] = "FRESH" if age <= 60.0 else "STALE"
                except (KeyError, TypeError, ValueError):
                    profile["age_seconds"] = None
                    profile["freshness"] = "UNKNOWN"
        for symbol, tick in ticks.items():
            stamp = datetime.fromisoformat(tick["time"])
            tick["age_seconds"] = max(0.0, (now - stamp).total_seconds())
            max_age = 600.0 if tick.get("source") == "Last closed 5m candle" else 60.0
            tick["freshness"] = "FRESH" if tick["age_seconds"] <= max_age else "STALE"
            tick["health_limit_seconds"] = max_age

        # Recalculate candle freshness on every API poll. A health value stored
        # only when an analysis arrives would remain falsely FRESH after a feed stalls.
        for symbol, analysis in analyses.items():
            timeframe_rows = analysis.get("timeframes", {})
            stale_timeframes: list[str] = []
            unknown_timeframes: list[str] = []
            market_closed = analysis.get("market_status") == "CLOSED"
            for timeframe, interval in TIMEFRAME_DELTAS.items():
                row = timeframe_rows.get(timeframe)
                if not isinstance(row, dict) or not row.get("closed_at"):
                    unknown_timeframes.append(timeframe)
                    continue
                try:
                    closed_at = datetime.fromisoformat(row["closed_at"])
                    if closed_at.tzinfo is None:
                        raise ValueError("closed_at must be timezone-aware")
                    age_seconds = max(0.0, (now - closed_at.astimezone(UTC)).total_seconds())
                except (TypeError, ValueError):
                    unknown_timeframes.append(timeframe)
                    continue
                row["close_age_seconds"] = age_seconds
                if market_closed:
                    row["freshness"] = "MARKET_CLOSED"
                elif age_seconds <= max(90.0, 2.0 * interval.total_seconds()):
                    row["freshness"] = "FRESH"
                else:
                    row["freshness"] = "STALE"
                    stale_timeframes.append(timeframe)

            provider = (
                "Kraken" if symbol in ("BTC/USD", "ETH/USD", "SOL/USD")
                else "OKX" if symbol in ("BTC/USDT", "ETH/USDT", "SOL/USDT")
                else "SiftingIO"
            )
            provider_status = provider_health.get(provider, {}).get("status", "UNKNOWN")
            tick = ticks.get(symbol)
            stale_quote = bool(tick and tick.get("freshness") == "STALE")

            if market_closed:
                health_status = "MARKET_CLOSED"
                health_reasons = ["Market calendar reports the market is closed."]
            elif provider_status == "DEGRADED":
                health_status = "PROVIDER_DEGRADED"
                health_reasons = [
                    f"{provider} provider is degraded: "
                    + str(provider_health.get(provider, {}).get("last_error") or "feed error")
                ]
            elif stale_quote:
                health_status = "STALE_QUOTE"
                health_reasons = [
                    (
                        f"Latest {provider} market quote/candle is stale "
                        f"({tick['age_seconds']:.0f}s old)."
                    )
                ]
            elif stale_timeframes:
                health_status = "STALE"
                health_reasons = [
                    "No fresh closed-candle update for: " + ", ".join(stale_timeframes)
                ]
            elif unknown_timeframes:
                health_status = "UNKNOWN"
                health_reasons = [
                    "Closed-candle timestamps unavailable for: "
                    + ", ".join(unknown_timeframes)
                ]
            else:
                health_status = "HEALTHY"
                health_reasons = []
            analysis["health"] = {
                "status": health_status,
                "reasons": health_reasons,
            }

            if health_status != "HEALTHY":
                signal = analysis.get("signal")
                if isinstance(signal, dict):
                    signal["action"] = "WAIT"
                    signal["strength"] = "NONE"
                    signal["entry"] = None
                    signal["stop"] = None
                    signal["tp1"] = None
                    signal["tp2"] = None
                    reasons = list(signal.get("reasons") or [])
                    reasons.extend(
                        reason for reason in health_reasons if reason not in reasons
                    )
                    signal["reasons"] = reasons
        return {
            "product": "SILENT EDGE AI",
            "mode": "READ_ONLY",
            "provider": "Kraken + OKX + SiftingIO",
            "status": status,
            "status_message": message,
            "provider_health": provider_health,
            "server_time": iso(now),
            "last_update": updated,
            "markets": {symbol: {"tick": ticks.get(symbol), "analysis": analyses.get(symbol)}
                        for symbol in SYMBOLS},
            "disclaimer": "Analysis only. BTC/USD, ETH/USD and SOL/USD use Kraken closed-candle REST polling; USDT crypto uses OKX public spot trades; FX/metals use SiftingIO quote midpoints without consolidated traded volume. No orders are placed.",
        }


def main() -> None:
    if not os.environ.get("SIFTINGIO_API_KEY"):
        raise SystemExit("Set SIFTINGIO_API_KEY before starting the live dashboard.")
    state = DashboardState()
    client = SiftingIOLiveClient(
        status_callback=lambda message: state.set_provider_status("SiftingIO", message)
    )
    analyzer = SiftingIOLiveAnalyzer(
        stream_client=client,
        status_callback=lambda message: state.set_provider_status("SiftingIO", message),
    )
    okx_analyzer = OKXLiveAnalyzer(
        status_callback=lambda message: state.set_provider_status("OKX", message)
    )
    kraken_analyzer = KrakenLiveAnalyzer(
        status_callback=lambda message: state.set_provider_status("Kraken", message)
    )
    kraken_trade_client = KrakenPublicTradesClient(
        status_callback=lambda message: state.set_provider_status("Kraken", message)
    )
    okx_client = okx_analyzer.stream_client

    async def consume_one(source: Any) -> None:
        async for update in source.stream_analyses():
            state.update(source, update.symbol, update.analysis)

    async def consume_trades() -> None:
        async for _tick in kraken_trade_client.stream_ticks():
            pass

    async def consume() -> None:
        await asyncio.gather(
            consume_one(analyzer), consume_one(okx_analyzer), consume_one(kraken_analyzer),
            consume_trades(),
        )

    def feed_thread() -> None:
        try:
            asyncio.run(consume())
        except (OSError, RuntimeError, ValueError, TypeError) as exc:  # surface feed failures
            state.set_status(f"Fatal feed/analyzer error: {type(exc).__name__}: {exc}")

    threading.Thread(target=feed_thread, name="market-data-feeds", daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/healthz":
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
            elif self.path == "/api/state":
                body = json.dumps(state.snapshot(client, okx_client, kraken_trade_client), allow_nan=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
            elif self.path in ("/", "/index.html"):
                body = HTML_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
            else:
                body = b"Not found"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            print(f"[dashboard-http] {format % args}")

    host = os.environ.get("SILENT_EDGE_DASHBOARD_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", os.environ.get("SILENT_EDGE_DASHBOARD_PORT", "8765")))
    username = os.environ.get("SILENT_EDGE_DASHBOARD_USERNAME", "")
    password = os.environ.get("SILENT_EDGE_DASHBOARD_PASSWORD", "")
    if host not in {"127.0.0.1", "localhost", "::1"} and not (username and password):
        raise SystemExit(
            "Remote binding requires SILENT_EDGE_DASHBOARD_USERNAME and "
            "SILENT_EDGE_DASHBOARD_PASSWORD."
        )
    original_do_get = Handler.do_GET

    def authenticated_get(handler: Handler) -> None:
        if handler.path == "/healthz":
            original_do_get(handler)
            return
        if username and password and not authorization_matches(
            handler.headers.get("Authorization"), username, password
        ):
            handler.send_response(401)
            handler.send_header("WWW-Authenticate", 'Basic realm="SILENT EDGE AI"')
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        original_do_get(handler)

    Handler.do_GET = authenticated_get
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"SILENT EDGE AI dashboard: http://{host}:{port}")
    print("Read-only live market monitor. Keep this process running.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping dashboard.")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
