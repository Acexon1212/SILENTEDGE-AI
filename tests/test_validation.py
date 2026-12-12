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
    assert len(folds) == 2
    assert folds[0].training == data[:4]
    assert folds[0].testing == data[4:7]
    assert folds[1].training == data[:7]
    assert folds[1].testing == data[7:10]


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


def test_chronological_holdout_keeps_final_block_separate_with_embargo():
    from silent_edge_ai.validation import chronological_holdout_split

    data = make_candles(12)
    development, embargo, holdout = chronological_holdout_split(
        data, holdout_size=3, embargo_size=2
    )
    assert development == data[:7]
    assert embargo == data[7:9]
    assert holdout == data[9:]
    assert development[-1].timestamp < embargo[0].timestamp
    assert embargo[-1].timestamp < holdout[0].timestamp


def test_chronological_holdout_rejects_invalid_sizes():
    from silent_edge_ai.validation import chronological_holdout_split

    with pytest.raises(ValueError, match="holdout_size"):
        chronological_holdout_split(make_candles(5), holdout_size=0)
    with pytest.raises(ValueError, match="Insufficient"):
        chronological_holdout_split(make_candles(4), holdout_size=3, embargo_size=1)


def test_cscv_probability_of_backtest_overfitting_is_reproducible():
    from silent_edge_ai.validation import probability_of_backtest_overfitting

    returns = {
        "stable": [0.01, 0.02, 0.015, 0.01, 0.012, 0.018, 0.01, 0.02],
        "noisy": [0.20, -0.15, 0.18, -0.14, 0.17, -0.13, 0.19, -0.16],
        "weak": [-0.01, -0.02, -0.015, -0.01, -0.012, -0.018, -0.01, -0.02],
    }
    result = probability_of_backtest_overfitting(returns, number_of_slices=4)

    assert result["splits_evaluated"] == 6
    assert result["strategy_count"] == 3
    assert 0 <= result["probability_of_backtest_overfitting"] <= 1
    assert result == probability_of_backtest_overfitting(
        returns, number_of_slices=4
    )


def test_cscv_rejects_misaligned_or_nonfinite_strategy_returns():
    from math import nan

    from silent_edge_ai.validation import probability_of_backtest_overfitting

    with pytest.raises(ValueError, match="equal lengths"):
        probability_of_backtest_overfitting({"a": [1, 2], "b": [1]})
    with pytest.raises(ValueError, match="finite"):
        probability_of_backtest_overfitting(
            {"a": [1, nan], "b": [1, 2]}, number_of_slices=2
        )
