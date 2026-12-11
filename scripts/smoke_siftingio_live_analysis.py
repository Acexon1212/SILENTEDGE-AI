"""Bootstrap SiftingIO history into the live analyzer and run five initial analyses."""
from __future__ import annotations

import asyncio
import json

from silent_edge_ai.siftingio_live_analysis import SiftingIOLiveAnalyzer


async def main() -> int:
    analyzer = SiftingIOLiveAnalyzer(
        status_callback=lambda message: print(
            "SIFTINGIO_LIVE_ANALYSIS_STATUS=" + message, flush=True
        )
    )
    report = {"provider": "SiftingIO", "read_only": True, "markets": {}, "bootstrap_errors": {}}
    count = 0
    stream = analyzer.stream_analyses()
    try:
        async for update in stream:
            if not update.initial:
                continue
            signal = update.analysis.signal
            report["markets"][update.symbol] = {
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
                "volume_evidence": "UNAVAILABLE for live FX/metals quote stream",
            }
            count += 1
            if count == len(analyzer._history):
                break
    finally:
        await stream.aclose()

    report["bootstrap_errors"] = analyzer.bootstrap_errors
    print(json.dumps(report, indent=2, sort_keys=True))
    if count != len(analyzer.symbols):
        print(f"SIFTINGIO_LIVE_ANALYSIS_COUNT={count}")
        return 1
    print("SIFTINGIO_LIVE_ANALYSIS_BOOTSTRAP=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
