"""Combine validated single-file archive imports into immutable datasets."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from collections.abc import Iterable
from datetime import UTC, timedelta
from itertools import pairwise

from silent_edge_ai.archive import TIMEFRAME_MINUTES, ArchiveImportReport
from silent_edge_ai.models import Candle


@dataclass(frozen=True)
class HistoricalDataset:
    """A chronologically assembled dataset with reproducible source identity."""

    symbol: str
    timeframe: str
    candles: tuple[Candle, ...]
    source_files: tuple[str, ...]
    source_sha256: tuple[str, ...]
    combined_sha256: str
    gap_count: int
    missing_candle_count: int

    @property
    def candle_count(self) -> int:
        return len(self.candles)

    @property
    def first_timestamp(self):
        return self.candles[0].timestamp.astimezone(UTC)

    @property
    def last_timestamp(self):
        return self.candles[-1].timestamp.astimezone(UTC)


def combine_archive_reports(
    reports: Iterable[ArchiveImportReport],
) -> HistoricalDataset:
    """Combine non-overlapping reports for exactly one symbol/timeframe.

    Reports may be supplied in any order. They are ordered by their first
    candle, but overlapping or duplicate timestamps are rejected rather than
    silently deduplicated. Gaps across file boundaries are counted.
    """
    items = tuple(reports)
    if not items:
        raise ValueError("at least one archive report is required")

    symbol = items[0].symbol
    timeframe = items[0].timeframe
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError(f"unsupported timeframe: {timeframe}")
    for report in items:
        if report.symbol != symbol:
            raise ValueError("all archive reports must use the same symbol")
        if report.timeframe != timeframe:
            raise ValueError("all archive reports must use the same timeframe")
        if not report.candles:
            raise ValueError("archive reports must contain candles")
        if len(report.source_sha256) != 64:
            raise ValueError("archive report has an invalid source SHA-256 digest")

    ordered = tuple(sorted(items, key=lambda item: item.first_timestamp))
    candles: list[Candle] = []
    for report in ordered:
        if candles and report.candles[0].timestamp <= candles[-1].timestamp:
            raise ValueError("archive files overlap or contain duplicate timestamps")
        candles.extend(report.candles)

    interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    gap_count = 0
    missing_count = 0
    for previous, current in pairwise(candles):
        delta = current.timestamp - previous.timestamp
        if delta.total_seconds() % interval.total_seconds() != 0:
            raise ValueError("combined archive has misaligned timestamp spacing")
        steps = int(delta / interval)
        if steps > 1:
            gap_count += 1
            missing_count += steps - 1

    digests = tuple(report.source_sha256 for report in ordered)
    combined_digest = hashlib.sha256("\n".join(digests).encode("ascii")).hexdigest()
    return HistoricalDataset(
        symbol=symbol,
        timeframe=timeframe,
        candles=tuple(candles),
        source_files=tuple(report.source_file for report in ordered),
        source_sha256=digests,
        combined_sha256=combined_digest,
        gap_count=gap_count,
        missing_candle_count=missing_count,
    )
