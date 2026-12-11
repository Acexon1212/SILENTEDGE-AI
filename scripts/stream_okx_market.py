"""Short, read-only OKX public-feed smoke test and live candle preview."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from silent_edge_ai.okx_market_data import OKXPublicTradesClient


async def run(symbols: tuple[str, ...], duration_seconds: int) -> int:
    client = OKXPublicTradesClient(
        status_callback=lambda message: print(f"[OKX] {message}", file=sys.stderr, flush=True)
    )
    updates_seen = 0
    try:
        async with asyncio.timeout(duration_seconds):
            async for update in client.stream_candles(symbols):
                updates_seen += 1
                candle = update.candle
                print(
                    json.dumps(
                        {
                            "symbol": update.symbol,
                            "timeframe_minutes": update.interval_minutes,
                            "timestamp": candle.timestamp.isoformat(),
                            "open": candle.open,
                            "high": candle.high,
                            "low": candle.low,
                            "close": candle.close,
                            "volume": candle.volume,
                            "closed": update.closed,
                            "missing_intervals_before": update.missing_intervals_before,
                            "source": "OKX_PUBLIC_TRADES",
                        },
                        separators=(",", ":"),
                    ),
                    flush=True,
                )
    except TimeoutError:
        pass
    return updates_seen


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", default="BTC/USDT")
    parser.add_argument("--duration-seconds", type=int, default=45)
    args = parser.parse_args()
    if args.duration_seconds < 10:
        parser.error("--duration-seconds must be at least 10")
    symbols = tuple(
        part.strip().upper() for part in args.symbols.split(",") if part.strip()
    )
    updates = asyncio.run(run(symbols, args.duration_seconds))
    if updates == 0:
        raise SystemExit("No live candle updates received from OKX during the test window")
    print(f"OKX smoke test received {updates} live candle updates.", flush=True)


if __name__ == "__main__":
    main()
