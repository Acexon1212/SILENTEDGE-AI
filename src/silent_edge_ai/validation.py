"""Chronological validation partitions for historical market research."""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Sequence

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
