"""Live end-to-end closed-candle analysis smoke test for BiQuote FX/metals."""
from __future__ import annotations

import json
import sys

from silent_edge_ai.biquote_market_data import BiQuoteMarketDataError, BiQuotePublicClient
from silent_edge_ai.instruments import get_instrument
from silent_edge_ai.live_analysis import closed_candles_by_timeframe
from silent_edge_ai.pipeline import analyze_market

SYMBOLS = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")
TIMEFRAMES = ("4h", "1h", "15m", "5m")


def main() -> int:
    client = BiQuotePublicClient(timeout=20)
    report = {"provider": "BiQuote", "read_only": True, "required_closed_bars": 200, "markets": {}}
    failures = []
    for symbol in SYMBOLS:
        try:
            instrument = get_instrument(symbol)
            candles = closed_candles_by_timeframe(client, symbol, limit=220)
            counts = {tf: len(candles[tf]) for tf in TIMEFRAMES}
            analysis = analyze_market(
                symbol=instrument.symbol,
                category=instrument.category,
                candles_by_timeframe=candles,
            )
            signal = analysis.signal
            report["markets"][symbol] = {
                "closed_bars": counts,
                "latest_closed": {
                    tf: candles[tf][-1].timestamp.isoformat() for tf in TIMEFRAMES
                },
                "analysis": {
                    "signal": signal.action.value,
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
                    "liquidity_conditions": len(analysis.liquidity_intelligence.conditions),
                },
                "volume_note": "BiQuote FX/CFD tick volume is not exchange-traded volume.",
            }
            if any(count < 200 for count in counts.values()):
                failures.append(f"{symbol}: fewer than 200 closed bars on a timeframe")
        except (BiQuoteMarketDataError, ValueError, KeyError) as exc:
            report["markets"][symbol] = {"error": str(exc)}
            failures.append(f"{symbol}: {exc}")
        except Exception as exc:  # noqa: BLE001 - report provider/pipeline failures per symbol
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
