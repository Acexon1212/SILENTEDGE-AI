"""Smoke-test public Kraken OHLC history for the three USD crypto pairs."""
from __future__ import annotations

import time
from datetime import UTC, datetime

from silent_edge_ai.kraken_live_analysis import KRAKEN_INTERVALS, KRAKEN_PAIRS
from silent_edge_ai.market_data import KrakenPublicDataClient


def main() -> None:
    client = KrakenPublicDataClient(timeout_seconds=15)
    now = datetime.now(UTC)
    for symbol, pair in KRAKEN_PAIRS.items():
        for index, (timeframe, interval) in enumerate(KRAKEN_INTERVALS.items()):
            if index:
                time.sleep(1.1)
            candles = client.get_ohlc(pair=pair, interval=interval)
            if len(candles) < 200:
                raise SystemExit(
                    f"{symbol} {timeframe}: expected >=200 closed candles, got {len(candles)}"
                )
            latest = candles[-1]
            age = (now - latest.timestamp).total_seconds()
            if age < 0 or age > interval * 60 * 3:
                raise SystemExit(
                    f"{symbol} {timeframe}: latest closed candle is stale ({age:.0f}s)"
                )
            print(
                f"OK {symbol} {timeframe}: {len(candles)} closed candles; "
                f"latest close={latest.close}; age={age:.0f}s"
            )


if __name__ == "__main__":
    main()
