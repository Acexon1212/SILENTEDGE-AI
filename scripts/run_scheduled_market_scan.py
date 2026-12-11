"""Run one read-only, closed-candle scan across all configured markets.

SiftingIO loads the latest 2,000-bar page per interval, derives 5m bars from complete 1m history, falls back to native 5m bars for thin commodity history, and isolates symbol failures.

This is designed for a short GitHub Actions scheduled run. It bootstraps each
provider's existing live analyzer, emits the initial analysis for every
available symbol, and writes a JSON report. It never places orders.
"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _serialize_update(provider: str, update: Any) -> dict[str, Any]:
    signal = update.analysis.signal
    return {
        "provider": provider,
        "symbol": update.symbol,
        "closed_5m_timestamp": update.candle_timestamp.isoformat(),
        "action": signal.action.value,
        "strength": signal.strength.value,
        "buy_score": signal.buy_score,
        "sell_score": signal.sell_score,
        "coverage": signal.data_coverage,
        "entry": signal.entry,
        "stop_loss": signal.stop_loss,
        "tp1": signal.take_profit_1,
        "tp2": signal.take_profit_2,
        "volume_evidence": (
            "UNAVAILABLE: FX/metals quote feed does not provide consolidated traded volume"
            if provider == "SiftingIO"
            else "Provider candle volume"
        ),
    }


def _scan_kraken() -> tuple[str, list[dict[str, Any]]]:
    from silent_edge_ai.kraken_live_analysis import KrakenLiveAnalyzer

    analyzer = KrakenLiveAnalyzer(history_limit=300)
    analyzer.bootstrap()
    return "Kraken", [
        _serialize_update("Kraken", analyzer._analyze(symbol, True))
        for symbol in analyzer.symbols
    ]


def _scan_okx() -> tuple[str, list[dict[str, Any]]]:
    from silent_edge_ai.okx_live_analysis import OKXLiveAnalyzer

    # The public endpoint may return one fewer closed bar after the current
    # partial candle is filtered out; 300 leaves safe headroom above 200.
    analyzer = OKXLiveAnalyzer(history_limit=300)
    analyzer.bootstrap()
    return "OKX", [
        _serialize_update("OKX", analyzer._analyze(symbol, True))
        for symbol in analyzer.symbols
    ]


def _scan_siftingio() -> tuple[str, list[dict[str, Any]], list[str]]:
    from silent_edge_ai.siftingio_live_analysis import SYMBOLS, SiftingIOLiveAnalyzer

    results: list[dict[str, Any]] = []
    failures: list[str] = []
    # Isolate symbols: one provider-side 503 must not discard successful markets.
    for symbol in SYMBOLS:
        try:
            analyzer = SiftingIOLiveAnalyzer(
                history_limit=2000,
                symbols=(symbol,),
            )
            analyzer.bootstrap()
            results.append(
                _serialize_update(
                    "SiftingIO", analyzer._analyze(symbol, initial=True)
                )
            )
        except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
            failures.append(f"{symbol}: {type(exc).__name__}: {exc}")
    return "SiftingIO", results, failures


def main() -> int:
    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "mode": "scheduled_read_only_closed_candle_scan",
        "refresh_target_minutes": 30,
        "order_execution": False,
        "providers": {},
        "markets": {},
        "notes": [
            "Signals are research observations, not instructions to trade.",
            "Only closed candles enter analysis.",
            "FX/metals quote feeds do not provide consolidated traded volume.",
            "GitHub Actions schedules can be delayed; this is not a 24/7 live server.",
        ],
    }

    jobs = {
        "Kraken": _scan_kraken,
        "OKX": _scan_okx,
    }
    if os.environ.get("SIFTINGIO_API_KEY"):
        jobs["SiftingIO"] = _scan_siftingio
    else:
        report["providers"]["SiftingIO"] = {
            "status": "SKIPPED",
            "reason": "Add a newly rotated key as GitHub Actions secret SIFTINGIO_API_KEY_ROTATED.",
        }

    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=len(jobs)) as executor:
        futures = {executor.submit(fn): name for name, fn in jobs.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                provider_result = future.result()
                provider, results = provider_result[:2]
                provider_errors = provider_result[2] if len(provider_result) > 2 else []
                report["providers"][provider] = {
                    "status": "PARTIAL" if provider_errors else "OK",
                    "market_count": len(results),
                }
                if provider_errors:
                    report["providers"][provider]["errors"] = provider_errors
                    errors.extend(f"{provider}: {message}" for message in provider_errors)
                for item in results:
                    report["markets"][item["symbol"]] = item
            except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:  # provider failures must be visible
                message = f"{name}: {type(exc).__name__}: {exc}"
                errors.append(message)
                report["providers"][name] = {
                    "status": "ERROR",
                    "error": message,
                }

    report["market_count"] = len(report["markets"])
    report["expected_market_count"] = 11
    report["complete"] = report["market_count"] == 11 and not errors
    report["errors"] = errors

    output = Path("market-scan.json")
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)

    if errors:
        return 1
    if report["market_count"] == 0:
        return 1
    if not report["complete"]:
        print(
            f"PARTIAL_SCAN: {report['market_count']}/11 markets; "
            "configure the rotated SiftingIO secret to include FX/metals.",
            file=sys.stderr,
            flush=True,
        )
    else:
        print("FULL_11_MARKET_SCAN=PASS", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
