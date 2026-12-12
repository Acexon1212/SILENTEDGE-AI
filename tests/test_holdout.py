from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.models import Candle
from silent_edge_ai.holdout import partition_final_holdout


CUTOFF = datetime(2026, 12, 1, 8, tzinfo=UTC)
INTERVALS = {"4h": 240, "1h": 60, "15m": 15, "5m": 5}


def datasets():
    result = {}
    for timeframe, minutes in INTERVALS.items():
        interval = timedelta(minutes=minutes)
        start = CUTOFF - 2 * interval
        candles = tuple(
            Candle(
                timestamp=start + index * interval,
                open=100 + index,
                high=102 + index,
                low=99 + index,
                close=101 + index,
                volume=10,
            )
            for index in range(4)
        )
        result[timeframe] = HistoricalDataset(
            symbol="BTC/USD",
            timeframe=timeframe,
            candles=candles,
            source_files=(f"{timeframe}.csv",),
            source_sha256=("a" * 64,),
            combined_sha256="b" * 64,
            gap_count=0,
            missing_candle_count=0,
        )
    return result


def test_final_holdout_is_hashed_and_not_returned_to_development():
    development, manifest = partition_final_holdout(
        datasets(),
        holdout_start=CUTOFF,
    )

    assert manifest["status"] == "SEALED_NOT_EVALUATED"
    assert manifest["cutoff_utc"] == CUTOFF.isoformat()
    for timeframe, dataset in development.items():
        interval = timedelta(minutes=INTERVALS[timeframe])
        frame = manifest["timeframes"][timeframe]
        assert len(dataset.candles) == 2
        assert dataset.candles[-1].timestamp + interval == CUTOFF
        assert frame["development_count"] == 2
        assert frame["holdout_count"] == 2
        assert len(frame["holdout_sha256"]) == 64
        assert "close" not in frame
        assert "candles" not in frame


def test_holdout_requires_utc_four_hour_boundary():
    with pytest.raises(ValueError, match="4-hour boundary"):
        partition_final_holdout(
            datasets(),
            holdout_start=CUTOFF + timedelta(minutes=5),
        )


def test_holdout_rejects_naive_cutoff():
    with pytest.raises(ValueError, match="timezone-aware"):
        partition_final_holdout(
            datasets(),
            holdout_start=datetime(2026, 12, 1, 8),
        )


def test_holdout_rejects_missing_holdout_history():
    data = datasets()
    data["5m"] = HistoricalDataset(
        symbol="BTC/USD",
        timeframe="5m",
        candles=data["5m"].candles[:2],
        source_files=("5m.csv",),
        source_sha256=("a" * 64,),
        combined_sha256="b" * 64,
        gap_count=0,
        missing_candle_count=0,
    )
    with pytest.raises(ValueError, match="both sides"):
        partition_final_holdout(data, holdout_start=CUTOFF)


def test_holdout_rejects_a_candle_that_straddles_cutoff():
    data = datasets()
    rows = list(data["5m"].candles)
    rows[1] = Candle(
        timestamp=CUTOFF - timedelta(minutes=2),
        open=101,
        high=102,
        low=100,
        close=101,
        volume=10,
    )
    data["5m"] = HistoricalDataset(
        symbol="BTC/USD",
        timeframe="5m",
        candles=tuple(rows),
        source_files=("5m.csv",),
        source_sha256=("a" * 64,),
        combined_sha256="b" * 64,
        gap_count=0,
        missing_candle_count=0,
    )
    with pytest.raises(ValueError, match="straddles"):
        partition_final_holdout(data, holdout_start=CUTOFF)
