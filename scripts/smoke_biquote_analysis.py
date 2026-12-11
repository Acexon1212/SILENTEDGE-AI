"""Diagnose provider history depth and run live analysis when complete."""
from __future__ import annotations

import json
import sys

from silent_edge_ai.biquote_market_data import BiQuoteMarketDataError, BiQuotePublicClient
from silent_edge_ai.instruments import get_instrument
from silent_edge_ai.pipeline import REQUIRED_TIMEFRAMES, analyze_market

SYMBOLS = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")
INTERVALS = {"4h": "4h", "1h": "1h", "15m": "15m", "5m": "5m"}
REQUEST_LIMIT = 1000
MINIMUM_CLOSED = 200


def main() -> int:
    client = BiQuotePublicClient(timeout=20)
    report = {
        "provider": "BiQuote",
        "read_only": True,
        "requested_bars_per_timeframe": REQUEST_LIMIT,
        "required_closed_bars": MINIMUM_CLOSED,
        "markets": {},
    }
    failures = []
    for symbol in SYMBOLS:
        try:
            instrument = get_instrument(symbol)
            candles = {}
            counts = {}
            for timeframe in REQUIRED_TIMEFRAMES:
                rows = client.candles(symbol, INTERVALS[timeframe], REQUEST_LIMIT)
                closed = [row.candle for row in rows if not row.is_open]
                counts[timeframe] = {
                    "returned": len(rows),
                    "closed": len(closed),
                    "open": len(rows) - len(closed),
                    "first_closed": closed[0].timestamp.isoformat() if closed else None,
                    "latest_closed": closed[-1].timestamp.isoformat() if closed else None,
                }
                if len(closed) >= MINIMUM_CLOSED:
                    candles[timeframe] = closed
            missing = [
                timeframe for timeframe in REQUIRED_TIMEFRAMES
                if counts[timeframe]["closed"] < MINIMUM_CLOSED
            ]
            market = {"history": counts, "analysis": None}
            if missing:
                market["blocked_timeframes"] = missing
                failures.append(f"{symbol}: insufficient closed history on {', '.join(missing)}")
            else:
                analysis = analyze_market(
                    symbol=instrument.symbol,
                    category=instrument.category,
                    candles_by_timeframe=candles,
                )
                signal = analysis.signal
                market["analysis"] = {
                    "signal": signal.action.value,
                    "strength": signal.strength.value,
                    "buy_score": signal.buy_score,
                    "sell_score": signal.sell_score,
                    "data_coverage": signal.data_coverage,
                    "entry": signal.entry,
                    "stop_loss": signal.stop_loss,
                    "tp1": signal.take_profit_1,
                    "tp2": signal.take_profit_2,
                    "bos_choch_sweep_events_15m": len(analysis.structure_15m.events),
                    "structure_events_5m": len(analysis.structure_5m.events),
                    "candlestick_patterns": list(analysis.latest_candlestick_patterns),
                    "chart_patterns": list(analysis.latest_chart_patterns),
                    "liquidity_directional_vote": analysis.liquidity_intelligence.directional_vote,
                    "volume_note": "BiQuote FX/CFD tick volume is not exchange-traded volume.",
                }
            report["markets"][symbol] = market
        except (BiQuoteMarketDataError, ValueError, KeyError) as exc:
            report["markets"][symbol] = {"error": str(exc)}
            failures.append(f"{symbol}: {exc}")
        except Exception as exc:  # noqa: BLE001 - report failures per instrument
            report["markets"][symbol] = {"error": f"{type(exc).__name__}: {exc}"}
            failures.append(f"{symbol}: {type(exc).__name__}: {exc}")
    print(json.dumps(report, indent=2, sort_keys=True))
    if failures:
        print("BIQUOTE_ANALYSIS_FAILURES=" + json.dumps(failures), file=sys.stderr)
        return 1
    print("BIQUOTE_FX_METALS_ANALYSIS=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
