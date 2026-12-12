"""Chronological validation partitions for historical market research."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from math import isfinite, log

from silent_edge_ai.models import Candle


@dataclass(frozen=True)
class WalkForwardFold:
    fold_number: int
    training: tuple[Candle, ...]
    testing: tuple[Candle, ...]


def chronological_walk_forward_splits(
    candles: Sequence[Candle],
    *,
    initial_train_size: int,
    test_size: int,
) -> tuple[WalkForwardFold, ...]:
    """Create expanding-window folds with non-overlapping future test blocks.

    No shuffling is performed. Every fold's training timestamps precede all
    timestamps in its test block. The final incomplete test block is omitted.
    This function partitions data; it does not optimize parameters or run a
    backtest by itself.
    """
    if initial_train_size < 2:
        raise ValueError("initial_train_size must be at least 2")
    if test_size < 1:
        raise ValueError("test_size must be positive")
    if any(
        candles[index].timestamp >= candles[index + 1].timestamp
        for index in range(len(candles) - 1)
    ):
        raise ValueError("Candles must be strictly chronological")
    if len(candles) < initial_train_size + test_size:
        return ()

    folds: list[WalkForwardFold] = []
    test_start = initial_train_size
    fold_number = 1
    while test_start + test_size <= len(candles):
        folds.append(WalkForwardFold(
            fold_number=fold_number,
            training=tuple(candles[:test_start]),
            testing=tuple(candles[test_start:test_start + test_size]),
        ))
        test_start += test_size
        fold_number += 1
    return tuple(folds)



def chronological_holdout_split(
    candles: Sequence[Candle],
    *,
    holdout_size: int,
    embargo_size: int = 0,
) -> tuple[tuple[Candle, ...], tuple[Candle, ...], tuple[Candle, ...]]:
    """Reserve a final chronological holdout, separated by an optional embargo.

    Returns development, embargo, and final-holdout candles. The holdout is
    always the final block and must not be used for parameter selection.
    """
    if holdout_size < 1:
        raise ValueError("holdout_size must be positive")
    if embargo_size < 0:
        raise ValueError("embargo_size cannot be negative")
    if any(
        candles[index].timestamp >= candles[index + 1].timestamp
        for index in range(len(candles) - 1)
    ):
        raise ValueError("Candles must be strictly chronological")
    development_end = len(candles) - holdout_size - embargo_size
    if development_end < 2:
        raise ValueError("Insufficient candles for development, embargo, and holdout")
    return (
        tuple(candles[:development_end]),
        tuple(candles[development_end:len(candles) - holdout_size]),
        tuple(candles[-holdout_size:]),
    )


def probability_of_backtest_overfitting(
    returns_by_strategy: Mapping[str, Sequence[float]],
    *,
    number_of_slices: int = 8,
) -> dict:
    """Estimate CSCV Probability of Backtest Overfitting from aligned returns.

    This implementation partitions each strategy's aligned return series into
    contiguous slices, selects the best mean-return strategy in each in-sample
    combination, and checks whether that selected strategy ranks below the
    median out of sample. It is a diagnostic, not a substitute for an untouched
    final holdout or a complete Deflated Sharpe Ratio analysis.
    """
    if len(returns_by_strategy) < 2:
        raise ValueError("At least two strategy return series are required")
    if number_of_slices < 2 or number_of_slices % 2:
        raise ValueError("number_of_slices must be an even integer of at least 2")
    names = tuple(sorted(returns_by_strategy))
    lengths = {len(returns_by_strategy[name]) for name in names}
    if len(lengths) != 1:
        raise ValueError("Strategy return series must have equal lengths")
    observation_count = lengths.pop()
    if observation_count < number_of_slices:
        raise ValueError("At least one observation per slice is required")
    for name in names:
        if not name.strip():
            raise ValueError("Strategy names cannot be blank")
        if not all(isfinite(value) for value in returns_by_strategy[name]):
            raise ValueError("Strategy returns must be finite")

    slices = []
    for index in range(number_of_slices):
        start = index * observation_count // number_of_slices
        end = (index + 1) * observation_count // number_of_slices
        slices.append(tuple(range(start, end)))

    below_median = 0
    selected_counts = {name: 0 for name in names}
    logits = []
    split_count = 0
    in_sample_slice_count = number_of_slices // 2
    for in_sample_slices in combinations(range(number_of_slices), in_sample_slice_count):
        in_sample_indices = tuple(
            item for slice_index in in_sample_slices for item in slices[slice_index]
        )
        out_sample_indices = tuple(
            item
            for slice_index in range(number_of_slices)
            if slice_index not in in_sample_slices
            for item in slices[slice_index]
        )
        in_sample_scores = {
            name: sum(returns_by_strategy[name][i] for i in in_sample_indices)
            / len(in_sample_indices)
            for name in names
        }
        selected = max(names, key=lambda name: in_sample_scores[name])
        selected_counts[selected] += 1
        out_scores = {
            name: sum(returns_by_strategy[name][i] for i in out_sample_indices)
            / len(out_sample_indices)
            for name in names
        }
        selected_score = out_scores[selected]
        lower = sum(score < selected_score for score in out_scores.values())
        tied = sum(score == selected_score for score in out_scores.values())
        average_rank = lower + (tied + 1) / 2
        omega = average_rank / (len(names) + 1)
        logit = log(omega / (1 - omega))
        logits.append(logit)
        below_median += logit <= 0
        split_count += 1

    return {
        "method": "Combinatorially symmetric cross-validation (CSCV)",
        "probability_of_backtest_overfitting": below_median / split_count,
        "splits_evaluated": split_count,
        "strategy_count": len(names),
        "observation_count": observation_count,
        "number_of_slices": number_of_slices,
        "in_sample_slices_per_split": in_sample_slice_count,
        "selected_strategy_counts": selected_counts,
        "median_out_of_sample_rank_logit": sorted(logits)[len(logits) // 2],
        "interpretation": (
            "Descriptive selection-bias diagnostic only. Use aligned, genuinely "
            "out-of-sample return observations; retain a separate untouched final holdout."
        ),
    }
