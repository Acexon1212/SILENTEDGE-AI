"""Short, read-only multi-market OKX public-feed smoke test and candle preview."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import Counter

from silent_edge_ai.okx_market_data import OKXPublicTradesClient


async def run(symbols: tuple[str, ...], duration_seconds: int) -> dict[str, int]:
    client = OKXPublicTradesClient(
        status_callback=lambda message: print(
            f"[OKX] {message}", file=sys.stderr, flush=True
        )
    )
    updates_by_symbol: Counter[str] = Counter()
    try:
        async with asyncio.timeout(duration_seconds):
            async for update in client.stream_candles(symbols):
                updates_by_symbol[update.symbol] += 1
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
    return dict(updates_by_symbol)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--symbols", default="BTC/USDT,ETH/USDT,SOL/USDT",
        help="Comma-separated supported OKX spot symbols",
    )
    parser.add_argument("--duration-seconds", type=int, default=45)
    args = parser.parse_args()
    if args.duration_seconds < 10:
        parser.error("--duration-seconds must be at least 10")
    symbols = tuple(
        part.strip().upper() for part in args.symbols.split(",") if part.strip()
    )
    if not symbols:
        parser.error("At least one symbol is required")
    if len(set(symbols)) != len(symbols):
        parser.error("Duplicate symbols are not allowed")

    updates = asyncio.run(run(symbols, args.duration_seconds))
    missing = sorted(set(symbols) - set(updates))
    if missing:
        raise SystemExit(
            "No live candle updates received for: " + ", ".join(missing)
        )
    print(
        "OKX multi-market smoke test passed: "
        + ", ".join(f"{symbol}={updates[symbol]} updates" for symbol in symbols),
        flush=True,
    )


if __name__ == "__main__":
    main()
