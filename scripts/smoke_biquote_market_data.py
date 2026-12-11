"""Live read-only BiQuote smoke test for supported FX and metals only."""
from __future__ import annotations

import json
import sys

from silent_edge_ai.biquote_market_data import BiQuoteMarketDataError, BiQuotePublicClient

REQUIRED = ("EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD")


def main() -> int:
    client = BiQuotePublicClient(timeout=15)
    report = {"provider": "BiQuote", "read_only": True, "markets": {}}
    failures = []
    for symbol in REQUIRED:
        try:
            quote = client.latest_tick(symbol, allow_stale=False)
            bars = client.candles(symbol, "5m", 10)
            closed = sum(not bar.is_open for bar in bars)
            report["markets"][symbol] = {
                "provider_symbol": client.provider_symbol(symbol),
                "source": quote.source,
                "market_state": quote.market_state,
                "stale": quote.stale,
                "quote_age_seconds": quote.quote_age_seconds,
                "spread": quote.spread,
                "5m_bars": len(bars),
                "closed_5m_bars": closed,
            }
            if quote.stale or quote.market_state.lower() != "open":
                failures.append(f"{symbol}: quote not fresh/open")
            if closed == 0:
                failures.append(f"{symbol}: no closed 5m candles")
        except (BiQuoteMarketDataError, ValueError) as exc:
            report["markets"][symbol] = {"error": str(exc)}
            failures.append(f"{symbol}: {exc}")
    print(json.dumps(report, indent=2, sort_keys=True))
    if failures:
        print("SMOKE_FAILURES=" + json.dumps(failures), file=sys.stderr)
        return 1
    print("BIQUOTE_FX_METALS_SMOKE=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
