from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.kraken_live_analysis import KrakenLiveAnalyzer
from silent_edge_ai.models import Candle


class FakeKraken:
    def get_ohlc(self, pair, interval):
        now = datetime.now(UTC)
        minutes = interval
        return [
            Candle(now - timedelta(minutes=minutes * (i + 2)),
                   100, 102, 99, 101, 10)
            for i in range(200)
        ]


def test_kraken_live_analyzer_bootstraps_all_four_timeframes():
    analyzer = KrakenLiveAnalyzer(
        data_client=FakeKraken(), symbols=("BTC/USD",), history_limit=200
    )
    analyzer.bootstrap()
    snapshot = analyzer.history_snapshot("BTC/USD")
    assert set(snapshot) == {"5m", "15m", "1h", "4h"}
    assert all(len(rows) == 200 for rows in snapshot.values())
    assert isinstance(snapshot["5m"], tuple)


def test_kraken_live_analyzer_rejects_unknown_pair():
    with pytest.raises(ValueError, match="Unsupported Kraken USD pair"):
        KrakenLiveAnalyzer(data_client=FakeKraken(), symbols=("DOGE/USD",))


def test_kraken_live_analyzer_requires_minimum_history():
    class ShortKraken:
        def get_ohlc(self, pair, interval):
            return []

    analyzer = KrakenLiveAnalyzer(
        data_client=ShortKraken(), symbols=("BTC/USD",), history_limit=200
    )
    with pytest.raises(RuntimeError, match="insufficient closed Kraken history"):
        analyzer.bootstrap()
