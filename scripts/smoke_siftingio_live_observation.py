"""Observe a real SiftingIO 5m close and verify live analyzer synchronization.

Read-only: waits for provider ticks, never places orders, and fails closed on
missing updates or misaligned candle timestamps.
"""
from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveAnalyzer

OBSERVATION_TIMEOUT_SECONDS = 12 * 60


def aligned(timestamp: datetime, timeframe: str) -> bool:
    stamp = timestamp.astimezone(UTC)
    if timeframe == "5m":
        return stamp.second == 0 and stamp.microsecond == 0 and stamp.minute % 5 == 0
    if timeframe == "15m":
        return stamp.second == 0 and stamp.microsecond == 0 and stamp.minute % 15 == 0
    if timeframe == "1h":
        return stamp.minute == 0 and stamp.second == 0 and stamp.microsecond == 0
    if timeframe == "4h":
        return (
            stamp.minute == 0
            and stamp.second == 0
            and stamp.microsecond == 0
            and stamp.hour % 4 == 0
        )
    return False


async def main() -> int:
    status_events: list[str] = []

    def status(message: str) -> None:
        status_events.append(message)
        print("SIFTINGIO_OBSERVATION_STATUS=" + message, flush=True)

    analyzer = SiftingIOLiveAnalyzer(status_callback=status)
    stream = analyzer.stream_analyses()
    initial_markets: set[str] = set()
    live_updates: list[dict[str, object]] = []
    started = datetime.now(UTC)

    async def observe() -> None:
        async for update in stream:
            if update.initial:
                initial_markets.add(update.symbol)
                print(
                    f"INITIAL_ANALYSIS market={update.symbol} "
                    f"bar={update.candle_timestamp.isoformat()} "
                    f"action={update.analysis.signal.action.value}",
                    flush=True,
                )
                continue

            rows = analyzer._history[update.symbol]
            timestamps = {
                timeframe: candles[-1].timestamp.isoformat()
                for timeframe, candles in rows.items()
                if candles
            }
            checks = {
                timeframe: aligned(candles[-1].timestamp, timeframe)
                for timeframe, candles in rows.items()
                if candles
            }
            latest_5m = rows["5m"][-1].timestamp
            not_ahead = all(
                candles[-1].timestamp <= latest_5m
                for candles in rows.values()
                if candles
            )
            record = {
                "market": update.symbol,
                "closed_5m_timestamp": update.candle_timestamp.isoformat(),
                "action": update.analysis.signal.action.value,
                "buy_score": update.analysis.signal.buy_score,
                "sell_score": update.analysis.signal.sell_score,
                "coverage": update.analysis.signal.data_coverage,
                "timeframe_timestamps": timestamps,
                "timeframe_alignment": checks,
                "no_timeframe_ahead_of_5m": not_ahead,
            }
            live_updates.append(record)
            print("LIVE_5M_ANALYSIS=" + json.dumps(record, sort_keys=True), flush=True)
            return

    try:
        await asyncio.wait_for(observe(), timeout=OBSERVATION_TIMEOUT_SECONDS)
    except TimeoutError:
        print(
            f"OBSERVATION_TIMEOUT_SECONDS={OBSERVATION_TIMEOUT_SECONDS}",
            flush=True,
        )
        return 1
    finally:
        await stream.aclose()

    elapsed = (datetime.now(UTC) - started).total_seconds()
    report = {
        "provider": "SiftingIO",
        "read_only": True,
        "elapsed_seconds": round(elapsed, 1),
        "initial_markets": sorted(initial_markets),
        "live_closed_5m_updates": live_updates,
        "gap_events": [
            event for event in status_events
            if "Gap detected" in event or "reloading REST history" in event
        ],
    }
    print(json.dumps(report, indent=2, sort_keys=True), flush=True)

    if initial_markets != set(analyzer.symbols):
        print("LIVE_OBSERVATION_INITIAL_MARKETS=FAIL", flush=True)
        return 1
    if not live_updates:
        print("LIVE_OBSERVATION_5M_CLOSE=FAIL", flush=True)
        return 1

    result = live_updates[0]
    if not result["no_timeframe_ahead_of_5m"]:
        print("LIVE_OBSERVATION_TIMEFRAME_ORDER=FAIL", flush=True)
        return 1
    if not all(result["timeframe_alignment"].values()):
        print("LIVE_OBSERVATION_TIMEFRAME_ALIGNMENT=FAIL", flush=True)
        return 1

    print("LIVE_OBSERVATION_5M_CLOSE=PASS", flush=True)
    print("LIVE_OBSERVATION_TIMEFRAME_ALIGNMENT=PASS", flush=True)
    print(
        "LIVE_OBSERVATION_GAP_RECOVERY="
        + ("OBSERVED" if report["gap_events"] else "NOT_TRIGGERED"),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
