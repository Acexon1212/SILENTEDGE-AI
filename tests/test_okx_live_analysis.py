from datetime import UTC, datetime

import pytest

from silent_edge_ai.models import Candle
from silent_edge_ai.okx_live_analysis import OKXLiveAnalyzer


class FakeHistory:
    def candles_by_timeframe(self, symbol, *, minimum, limit):
        now = datetime.now(UTC)
        from datetime import timedelta
        result = {}
        for tf, minutes in (("5m", 5), ("15m", 15), ("1h", 60), ("4h", 240)):
            result[tf] = [
                Candle(now - timedelta(minutes=minutes * (i + 2)),
                       100, 102, 99, 101, 10)
                for i in range(200)
            ]
            result[tf].sort(key=lambda c: c.timestamp)
        return result


def test_okx_live_analyzer_bootstraps_closed_history_and_returns_copy():
    analyzer = OKXLiveAnalyzer(
        history_client=FakeHistory(), stream_client=object(), symbols=("BTC/USDT",)
    )
    analyzer.bootstrap()
    snapshot = analyzer.history_snapshot("BTC/USDT")
    assert set(snapshot) == {"5m", "15m", "1h", "4h"}
    assert all(len(rows) == 200 for rows in snapshot.values())
    assert isinstance(snapshot["5m"], tuple)


def test_okx_live_analyzer_rejects_too_few_history_bars():
    class ShortHistory:
        def candles_by_timeframe(self, symbol, *, minimum, limit):
            return {tf: [] for tf in ("5m", "15m", "1h", "4h")}

    analyzer = OKXLiveAnalyzer(
        history_client=ShortHistory(), stream_client=object(), symbols=("BTC/USDT",)
    )
    with pytest.raises(RuntimeError, match="insufficient closed history"):
        analyzer.bootstrap()
