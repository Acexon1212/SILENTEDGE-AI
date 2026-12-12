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
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from enum import Enum
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from silent_edge_ai.kraken_live_analysis import KrakenLiveAnalyzer
from silent_edge_ai.okx_live_analysis import OKXLiveAnalyzer
from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveAnalyzer
from silent_edge_ai.siftingio_live_market_data import SiftingIOLiveClient
from silent_edge_ai.signal_builder import SignalBuilderConfig, evaluate_signal_builder

ROOT = Path(__file__).resolve().parents[1]
HTML_PATH = ROOT / "dashboard" / "live.html"
FX_METAL_SYMBOLS = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")
CRYPTO_SYMBOLS = ("BTC/USD", "ETH/USD", "SOL/USD", "BTC/USDT", "ETH/USDT", "SOL/USDT")
SYMBOLS = CRYPTO_SYMBOLS + FX_METAL_SYMBOLS


def support_resistance_levels(swings: Any, last_close: float, *, limit: int = 3) -> dict[str, Any]:
    """Return nearest confirmed swing-pivot supports and resistances.

    Levels use only pivots already confirmed by right-side closed candles.
    They are reference zones, not guaranteed reversal prices.
    """
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("limit must be a positive integer")
    supports = sorted({
        float(item.price) for item in swings
        if item.kind == "LOW" and 0 < item.price < last_close
    }, reverse=True)[:limit]
    resistances = sorted({
        float(item.price) for item in swings
        if item.kind == "HIGH" and item.price > last_close
    })[:limit]
    return {
        "basis": "CONFIRMED_SWING_PIVOTS",
        "last_close": last_close,
        "supports": supports,
        "resistances": resistances,
        "nearest_support": supports[0] if supports else None,
        "nearest_resistance": resistances[0] if resistances else None,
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
        self.analysis_objects: dict[str, Any] = {}
        self.ticks: dict[str, dict[str, Any]] = {}
        self.errors: list[str] = []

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
        structures: dict[str, Any] = {}
        for timeframe, structure in (
            ("4h", analysis.structure_4h),
            ("1h", analysis.structure_1h),
            ("15m", analysis.structure_15m),
            ("5m", analysis.structure_5m),
        ):
            structures[timeframe] = {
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
                "support_resistance": support_resistance_levels(
                    structure.swings, histories[timeframe][-1].close,
                ),
            }
        payload = {
            "symbol": symbol,
            "analysis_time": iso(datetime.now(UTC)),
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
            "timeframes": {
                timeframe: {
                    "timestamp": iso(rows[-1].timestamp),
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
            "setup_sequence_status": analysis.setup_sequence_status,
            "liquidity": asdict(analysis.liquidity_intelligence),
        }
        with self.lock:
            self.analyses[symbol] = payload
            self.analysis_objects[symbol] = analysis
            last_candle = histories["5m"][-1]
            self.ticks[symbol] = {"price": last_candle.close, "time": iso(last_candle.timestamp + timedelta(minutes=5)), "bid": None, "ask": None, "source": "Last closed 5m candle"}
            self.updated_at = iso(datetime.now(UTC))
            self.status = "CONNECTED"

    def snapshot(self, client: SiftingIOLiveClient, okx_client: Any | None = None) -> dict[str, Any]:
        with self.lock:
            ticks = dict(self.ticks)
            analyses = dict(self.analyses)
            status = self.status
            message = self.status_message
            updated = self.updated_at
        for symbol, tick in {**(okx_client.latest_ticks if okx_client else {}), **client.latest_ticks}.items():
            ticks[symbol] = {
                "price": tick.price,
                "time": iso(tick.timestamp),
                "bid": None,
                "ask": None,
                "source": "SiftingIO quote midpoint",
            }
        now = datetime.now(UTC)
        for tick in ticks.values():
            stamp = datetime.fromisoformat(tick["time"])
            tick["age_seconds"] = max(0.0, (now - stamp).total_seconds())
        return {
            "product": "SILENT EDGE AI",
            "mode": "READ_ONLY",
            "provider": "Kraken + OKX + SiftingIO",
            "status": status,
            "status_message": message,
            "server_time": iso(now),
            "last_update": updated,
            "markets": {symbol: {"tick": ticks.get(symbol), "analysis": analyses.get(symbol)}
                        for symbol in SYMBOLS},
            "disclaimer": "Analysis only. BTC/USD, ETH/USD and SOL/USD use Kraken closed-candle REST polling; USDT crypto uses OKX public spot trades; FX/metals use SiftingIO quote midpoints without consolidated traded volume. No orders are placed.",
        }


def evaluate_signal_builder_request(
    state: DashboardState, payload: Any
) -> tuple[int, dict[str, Any]]:
    """Validate and evaluate a bounded rule config against the latest closed snapshot."""
    if not isinstance(payload, dict):
        return 400, {"error": "Request body must be a JSON object."}
    symbol = payload.get("symbol")
    raw_config = payload.get("config")
    if not isinstance(symbol, str) or symbol not in SYMBOLS:
        return 400, {"error": "A supported market symbol is required."}
    if not isinstance(raw_config, dict):
        return 400, {"error": "A Signal Builder config object is required."}
    with state.lock:
        analysis = state.analysis_objects.get(symbol)
    if analysis is None:
        return 409, {"error": f"No closed-candle analysis is available for {symbol} yet."}
    try:
        config = SignalBuilderConfig.from_mapping(raw_config)
        decision = evaluate_signal_builder(analysis, config)
        return 200, asdict(decision)
    except (ValueError, TypeError, KeyError) as exc:
        return 400, {"error": str(exc)}


def main() -> None:
    if not os.environ.get("SIFTINGIO_API_KEY"):
        raise SystemExit("Set SIFTINGIO_API_KEY before starting the live dashboard.")
    state = DashboardState()
    client = SiftingIOLiveClient(status_callback=state.set_status)
    analyzer = SiftingIOLiveAnalyzer(stream_client=client, status_callback=state.set_status)
    okx_analyzer = OKXLiveAnalyzer(status_callback=state.set_status)
    kraken_analyzer = KrakenLiveAnalyzer(status_callback=state.set_status)
    okx_client = okx_analyzer.stream_client

    async def consume_one(source: Any) -> None:
        async for update in source.stream_analyses():
            state.update(source, update.symbol, update.analysis)

    async def consume() -> None:
        await asyncio.gather(
            consume_one(analyzer), consume_one(okx_analyzer), consume_one(kraken_analyzer)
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
                body = json.dumps(state.snapshot(client, okx_client), allow_nan=False).encode()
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

        def do_POST(self) -> None:
            if self.path != "/api/signal-builder/evaluate":
                body = b"Not found"
                self.send_response(404)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
            else:
                raw_length = self.headers.get("Content-Length")
                try:
                    length = int(raw_length or "0")
                except ValueError:
                    length = 0
                if length < 1:
                    status, result = 411, {"error": "Content-Length is required."}
                elif length > 65_536:
                    status, result = 413, {"error": "Signal Builder config exceeds 64 KiB."}
                else:
                    try:
                        payload = json.loads(self.rfile.read(length).decode("utf-8"))
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        status, result = 400, {"error": "Request body must contain valid UTF-8 JSON."}
                    else:
                        status, result = evaluate_signal_builder_request(state, payload)
                body = json.dumps(result, allow_nan=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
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
    original_do_post = Handler.do_POST

    def authenticated_post(handler: Handler) -> None:
        if username and password and not authorization_matches(
            handler.headers.get("Authorization"), username, password
        ):
            handler.send_response(401)
            handler.send_header("WWW-Authenticate", 'Basic realm="SILENT EDGE AI"')
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        original_do_post(handler)

    Handler.do_POST = authenticated_post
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
