from datetime import UTC, datetime, timedelta

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.models import Candle
from scripts.compare_btcusd_signal_policies import _reserve_final_holdout


def test_comparison_holdout_reservation_removes_final_period_from_policy_dataset():
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = tuple(
        Candle(
            start + timedelta(minutes=5 * index),
            100,
            102,
            99,
            101,
            100,
        )
        for index in range(20)
    )
    dataset = HistoricalDataset(
        symbol="BTC/USD",
        timeframe="5m",
        candles=candles,
        source_files=("BTCUSD_5m.csv",),
        source_sha256=("a" * 64,),
        combined_sha256="b" * 64,
        gap_count=0,
        missing_candle_count=0,
    )

    development, embargo, holdout = _reserve_final_holdout(
        dataset,
        holdout_size=5,
        embargo_size=2,
    )

    assert development.candles == candles[:13]
    assert embargo == candles[13:15]
    assert holdout == candles[15:]
    assert development.candles[-1].timestamp < embargo[0].timestamp
    assert embargo[-1].timestamp < holdout[0].timestamp
    assert not set(holdout).intersection(development.candles)
