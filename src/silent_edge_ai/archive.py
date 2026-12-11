"""Offline CSV ingestion for historical OHLCV/OHLCVT archives.

The importer reads local files only. It does not download archives, infer
provider fees, fill missing candles, or modify the source data.
"""
from __future__ import annotations

import csv
import hashlib
import io
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import TextIO

from silent_edge_ai.models import Candle

TIMEFRAME_MINUTES = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
    "1w": 10080,
}
_HEADER_NAMES = {"time", "timestamp", "unix", "unix_time"}


@dataclass(frozen=True)
class ArchiveImportReport:
    """Validated candles and an auditable summary of one imported CSV file."""

    symbol: str
    timeframe: str
    source_file: str
    source_sha256: str
    candles: tuple[Candle, ...]
    gap_count: int
    missing_candle_count: int
    first_timestamp: datetime
    last_timestamp: datetime

    @property
    def candle_count(self) -> int:
        return len(self.candles)


def _read_rows(stream: TextIO) -> tuple[list[list[str]], int]:
    rows = list(csv.reader(stream))
    if not rows:
        raise ValueError("OHLCV archive is empty")
    first_value = rows[0][0].strip().lower() if rows[0] else ""
    if first_value in _HEADER_NAMES:
        rows = rows[1:]
        first_line = 2
    else:
        first_line = 1
    return rows, first_line


def import_ohlcvt_csv(
    file_path: str | Path,
    *,
    symbol: str,
    timeframe: str,
) -> ArchiveImportReport:
    """Import a CSV with timestamp, OHLC, volume and optional trade count.

    Headerless seven-column OHLCVT rows and equivalent headed CSV files are
    accepted. Six-column OHLCV rows are also supported. Timestamps are Unix
    seconds marking candle interval opens. Missing intervals are reported,
    never synthesized or forward-filled.
    """
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("symbol must be non-empty")
    if timeframe not in TIMEFRAME_MINUTES:
        raise ValueError(f"unsupported timeframe: {timeframe}")

    path = Path(file_path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("archive must be UTF-8 CSV") from exc

    rows, first_line = _read_rows(io.StringIO(text))
    if not rows:
        raise ValueError("OHLCV archive contains a header but no data rows")

    candles: list[Candle] = []
    interval = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
    for offset, row in enumerate(rows):
        line_number = first_line + offset
        if len(row) < 6:
            raise ValueError(f"line {line_number}: expected timestamp and five OHLCV fields")
        try:
            timestamp = float(row[0])
            if not math.isfinite(timestamp):
                raise ValueError("timestamp must be finite")
            candle = Candle.from_epoch(
                timestamp,
                open=float(row[1]),
                high=float(row[2]),
                low=float(row[3]),
                close=float(row[4]),
                volume=float(row[5]),
            )
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"line {line_number}: invalid OHLCVT row: {exc}") from exc

        if candles:
            previous = candles[-1]
            delta = candle.timestamp - previous.timestamp
            if delta <= timedelta(0):
                reason = "duplicate timestamp" if delta == timedelta(0) else "timestamps are out of order"
                raise ValueError(f"line {line_number}: {reason}")
            if delta.total_seconds() % interval.total_seconds() != 0:
                raise ValueError(
                    f"line {line_number}: timestamp spacing is not a whole number of {timeframe} intervals"
                )
        candles.append(candle)

    gap_count = 0
    missing_count = 0
    for previous, current in pairwise(candles):
        steps = int((current.timestamp - previous.timestamp) / interval)
        if steps > 1:
            gap_count += 1
            missing_count += steps - 1

    return ArchiveImportReport(
        symbol=normalized_symbol,
        timeframe=timeframe,
        source_file=path.name,
        source_sha256=digest,
        candles=tuple(candles),
        gap_count=gap_count,
        missing_candle_count=missing_count,
        first_timestamp=candles[0].timestamp.astimezone(UTC),
        last_timestamp=candles[-1].timestamp.astimezone(UTC),
    )
