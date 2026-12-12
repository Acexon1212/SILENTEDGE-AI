from datetime import UTC, datetime, timedelta

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.models import Candle
from scripts.run_focused_btcusd_research import reserve_development_datasets


def _dataset(timeframe: str, minutes: int, days: int = 4) -> HistoricalDataset:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    count = days * 24 * 60 // minutes
    candles = tuple(
        Candle(
            start + timedelta(minutes=minutes * index),
            100.0, 101.0, 99.0, 100.0, 1.0,
        )
        for index in range(count)
    )
    return HistoricalDataset(
        symbol="BTC/USD",
        timeframe=timeframe,
        candles=candles,
        source_files=(),
        source_sha256=(),
        combined_sha256="0" * 64,
        gap_count=0,
        missing_candle_count=0,
    )


def test_focused_research_excludes_final_holdout_and_embargo_from_every_timeframe():
    datasets = {
        "5m": _dataset("5m", 5),
        "15m": _dataset("15m", 15),
        "1h": _dataset("1h", 60),
        "4h": _dataset("4h", 240),
    }

    development, reservation = reserve_development_datasets(
        datasets, holdout_days=2, embargo_days=1
    )

    assert len(development["5m"].candles) == 288
    assert len(development["15m"].candles) == 96
    assert len(development["1h"].candles) == 24
    assert len(development["4h"].candles) == 6
    assert development["5m"].last_timestamp == datetime(2026, 1, 1, 23, 55, tzinfo=UTC)
    assert reservation["development_end_utc"] == "2026-01-02T00:00:00+00:00"
    assert reservation["embargo_start_utc"] == "2026-01-02T00:00:00+00:00"
    assert reservation["holdout_start_utc"] == "2026-01-03T00:00:00+00:00"
    assert reservation["holdout_end_utc"] == "2026-01-05T00:00:00+00:00"
    assert reservation["status"] == "QUARANTINED_PREVIOUSLY_EXPOSED_NOT_USED_IN_THIS_RUN"
