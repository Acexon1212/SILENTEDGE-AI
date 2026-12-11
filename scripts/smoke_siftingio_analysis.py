"""Authenticated SiftingIO history + analysis smoke; no orders are placed."""
from __future__ import annotations

import json
import sys

from silent_edge_ai.instruments import get_instrument
from silent_edge_ai.pipeline import analyze_market
from silent_edge_ai.siftingio_market_data import SiftingIOClient

SYMBOLS = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")


def main() -> int:
    client = SiftingIOClient()
    report = {"provider": "SiftingIO", "read_only": True, "required_closed_bars": 200, "markets": {}}
    failures = []
    for symbol in SYMBOLS:
        try:
            instrument = get_instrument(symbol)
            candles = client.candles_by_timeframe(
                symbol, minimum=200, page_limit=1000, max_pages=1
            )
            analysis = analyze_market(
                symbol=instrument.symbol,
                category=instrument.category,
                candles_by_timeframe=candles,
            )
            signal = analysis.signal
            report["markets"][symbol] = {
                "closed_bars": {tf: len(rows) for tf, rows in candles.items()},
                "analysis": {
                    "action": signal.action.value,
                    "strength": signal.strength.value,
                    "buy_score": signal.buy_score,
                    "sell_score": signal.sell_score,
                    "data_coverage": signal.data_coverage,
                    "entry": signal.entry,
                    "stop_loss": signal.stop_loss,
                    "tp1": signal.take_profit_1,
                    "tp2": signal.take_profit_2,
                    "structure_15m_events": len(analysis.structure_15m.events),
                    "structure_5m_events": len(analysis.structure_5m.events),
                    "candlestick_patterns": list(analysis.latest_candlestick_patterns),
                    "chart_patterns": list(analysis.latest_chart_patterns),
                },
                "volume_note": "FX and commodity v is provider-reported activity/tick volume, not consolidated global traded volume.",
            }
        except Exception as exc:  # noqa: BLE001 - report each symbol independently
            report["markets"][symbol] = {"error": f"{type(exc).__name__}: {exc}"}
            failures.append(f"{symbol}: {type(exc).__name__}: {exc}")
    print(json.dumps(report, indent=2, sort_keys=True))
    if failures:
        print("SIFTINGIO_FAILURES=" + json.dumps(failures), file=sys.stderr)
        return 1
    print("SIFTINGIO_FX_METALS_ANALYSIS=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
