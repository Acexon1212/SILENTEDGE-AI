"""Authenticated SiftingIO WebSocket smoke test; read-only and time-bounded."""
from __future__ import annotations

import asyncio
import json

from silent_edge_ai.siftingio_live_market_data import SiftingIOLiveClient, SiftingIOLiveError

EXPECTED = {"EUR/USD", "GBP/USD", "USD/JPY", "XAU/USD", "XAG/USD"}


async def main() -> int:
    client = SiftingIOLiveClient(status_callback=lambda message: print('SIFTINGIO_WS_STATUS=' + message, flush=True))
    received = {}

    async def collect() -> None:
        async for tick in client.stream_ticks():
            received.setdefault(tick.symbol, tick)
            if received.keys() >= EXPECTED:
                return

    try:
        await asyncio.wait_for(collect(), timeout=35)
    except TimeoutError:
        print("SIFTINGIO_WS_TIMEOUT=35s")
    except SiftingIOLiveError as exc:
        print(f"SIFTINGIO_WS_ERROR={type(exc).__name__}: {exc}")
        return 1

    report = {
        symbol: {
            "mid": tick.price,
            "timestamp": tick.timestamp.isoformat(),
            "volume": "not supplied for FX/commodities quote stream",
        }
        for symbol, tick in sorted(received.items())
    }
    print(json.dumps({"provider": "SiftingIO", "symbols": report}, indent=2))
    missing = sorted(EXPECTED - received.keys())
    if missing:
        print("SIFTINGIO_WS_MISSING=" + ",".join(missing))
        return 1
    print("SIFTINGIO_WS_SNAPSHOT=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
