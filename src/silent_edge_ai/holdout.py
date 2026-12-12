"""Quarantine a final chronological holdout from development research.

The holdout candles are hashed and summarized but are never returned to the
development workflow. This is an accidental-use guard, not cryptographic
access control: the original archive files must still be stored securely.
"""
from __future__ import annotations

import hashlib
from itertools import pairwise
import json
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from silent_edge_ai.archive import TIMEFRAME_MINUTES
from silent_edge_ai.archive_manager import HistoricalDataset

REQUIRED_TIMEFRAMES = ("4h", "1h", "15m", "5m")


def _digest_candles(candles) -> str:
    rows = [
        [
            candle.timestamp.astimezone(UTC).isoformat(),
            candle.open,
            candle.high,
            candle.low,
            candle.close,
            candle.volume,
        ]
        for candle in candles
    ]
    encoded = json.dumps(rows, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _gap_summary(candles, interval: timedelta) -> tuple[int, int]:
    gaps = 0
    missing = 0
    for previous, current in pairwise(candles):
        delta = current.timestamp - previous.timestamp
        if delta.total_seconds() % interval.total_seconds():
            raise ValueError("candle spacing is not aligned to its timeframe")
        steps = int(delta / interval)
        if steps > 1:
            gaps += 1
            missing += steps - 1
    return gaps, missing


def partition_final_holdout(
    datasets_by_timeframe: Mapping[str, HistoricalDataset],
    *,
    holdout_start: datetime,
) -> tuple[dict[str, HistoricalDataset], dict[str, object]]:
    """Return development-only datasets and a price-free holdout manifest.

    The cutoff must be a UTC 4-hour boundary, so it also aligns with every
    lower timeframe. Bars ending at the cutoff belong to development; bars
    opening at or after the cutoff belong to the sealed holdout. Any bar
    straddling the cutoff is rejected rather than silently assigned.
    """
    if set(datasets_by_timeframe) != set(REQUIRED_TIMEFRAMES):
        raise ValueError(
            "datasets_by_timeframe must contain exactly 4h, 1h, 15m, and 5m"
        )
    if holdout_start.tzinfo is None or holdout_start.utcoffset() is None:
        raise ValueError("holdout_start must be timezone-aware")
    cutoff = holdout_start.astimezone(UTC)
    if int(cutoff.timestamp()) % 14400:
        raise ValueError("holdout_start must align to a UTC 4-hour boundary")

    symbols = {dataset.symbol for dataset in datasets_by_timeframe.values()}
    if len(symbols) != 1:
        raise ValueError("All timeframe datasets must use the same symbol")

    development: dict[str, HistoricalDataset] = {}
    manifest_frames: dict[str, object] = {}

    for timeframe in REQUIRED_TIMEFRAMES:
        dataset = datasets_by_timeframe[timeframe]
        if dataset.timeframe != timeframe:
            raise ValueError(f"Dataset key {timeframe} does not match its timeframe")
        candles = dataset.candles
        if not candles:
            raise ValueError(f"{timeframe} dataset is empty")
        if any(
            current.timestamp <= previous.timestamp
            for previous, current in pairwise(candles)
        ):
            raise ValueError(f"{timeframe} candles must be strictly chronological")

        interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
        dev_rows = []
        holdout_rows = []
        for candle in candles:
            opened = candle.timestamp.astimezone(UTC)
            closed = opened + interval
            if opened < cutoff < closed:
                raise ValueError(
                    f"{timeframe} candle straddles the final holdout boundary"
                )
            if closed <= cutoff:
                dev_rows.append(candle)
            elif opened >= cutoff:
                holdout_rows.append(candle)
            else:
                raise ValueError(f"{timeframe} candle cannot be safely partitioned")

        if not dev_rows or not holdout_rows:
            raise ValueError(
                f"{timeframe} requires candles on both sides of the holdout boundary"
            )

        dev_gaps, dev_missing = _gap_summary(dev_rows, interval)
        development[timeframe] = HistoricalDataset(
            symbol=dataset.symbol,
            timeframe=timeframe,
            candles=tuple(dev_rows),
            source_files=tuple(
                f"{name} [development prefix before {cutoff.isoformat()}]"
                for name in dataset.source_files
            ),
            source_sha256=dataset.source_sha256,
            combined_sha256=_digest_candles(dev_rows),
            gap_count=dev_gaps,
            missing_candle_count=dev_missing,
        )
        manifest_frames[timeframe] = {
            "development_count": len(dev_rows),
            "development_first": dev_rows[0].timestamp.astimezone(UTC).isoformat(),
            "development_last": dev_rows[-1].timestamp.astimezone(UTC).isoformat(),
            "development_sha256": _digest_candles(dev_rows),
            "holdout_count": len(holdout_rows),
            "holdout_first": holdout_rows[0].timestamp.astimezone(UTC).isoformat(),
            "holdout_last": holdout_rows[-1].timestamp.astimezone(UTC).isoformat(),
            "holdout_sha256": _digest_candles(holdout_rows),
            "source_sha256": list(dataset.source_sha256),
        }

    manifest: dict[str, object] = {
        "status": "SEALED_NOT_EVALUATED",
        "cutoff_utc": cutoff.isoformat(),
        "symbol": next(iter(symbols)),
        "timeframes": manifest_frames,
        "note": (
            "Holdout candles were excluded from development walk-forward runs. "
            "Only hashes, counts and timestamps are retained here; no holdout "
            "prices or candles are exposed to the development workflow."
        ),
    }
    return development, manifest
