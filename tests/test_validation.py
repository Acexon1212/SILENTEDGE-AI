from datetime import UTC, datetime, timedelta

import pytest

from silent_edge_ai.models import Candle
from silent_edge_ai.validation import chronological_walk_forward_splits


def make_candles(count):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    return tuple(
        Candle(
            timestamp=start + timedelta(minutes=i),
            open=100 + i, high=102 + i, low=99 + i,
            close=101 + i, volume=100,
        )
        for i in range(count)
    )


def test_expanding_folds_are_chronological_and_test_blocks_do_not_overlap():
    data = make_candles(12)
    folds = chronological_walk_forward_splits(
        data, initial_train_size=4, test_size=3
    )
    assert len(folds) == 3
    assert folds[0].training == data[:4]
    assert folds[0].testing == data[4:7]
    assert folds[1].training == data[:7]
    assert folds[1].testing == data[7:10]
    assert folds[2].testing == data[10:12] or folds[2].testing == ()


def test_incomplete_final_test_block_is_omitted():
    folds = chronological_walk_forward_splits(
        make_candles(9), initial_train_size=4, test_size=3
    )
    assert len(folds) == 1
    assert folds[0].testing == make_candles(9)[4:7]


def test_invalid_sizes_and_order_are_rejected():
    with pytest.raises(ValueError, match="initial_train_size"):
        chronological_walk_forward_splits(make_candles(5), initial_train_size=1, test_size=2)
    with pytest.raises(ValueError, match="test_size"):
        chronological_walk_forward_splits(make_candles(5), initial_train_size=2, test_size=0)
    with pytest.raises(ValueError, match="chronological"):
        chronological_walk_forward_splits(
            tuple(reversed(make_candles(5))), initial_train_size=2, test_size=2
        )
