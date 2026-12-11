"""Tests for combining independently validated archive files."""
from dataclasses import replace
from pathlib import Path

import pytest

from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports


def make_report(tmp_path: Path, name: str, rows: str, symbol="BTC/USD", timeframe="5m"):
    path = tmp_path / name
    path.write_text(rows, encoding="utf-8")
    return import_ohlcvt_csv(path, symbol=symbol, timeframe=timeframe)


def test_combines_sequential_files_and_sorts_them(tmp_path):
    later = make_report(
        tmp_path,
        "later.csv",
        "1765455000,102,104,101,103,10\\n1765455300,103,105,102,104,11\\n",
    )
    earlier = make_report(
        tmp_path,
        "earlier.csv",
        "1765454400,100,102,99,101,8\\n1765454700,101,103,100,102,9\\n",
    )
    dataset = combine_archive_reports((later, earlier))
    assert dataset.candle_count == 4
    assert dataset.source_files == ("earlier.csv", "later.csv")
    assert dataset.gap_count == 0
    assert dataset.missing_candle_count == 0
    assert len(dataset.combined_sha256) == 64


def test_counts_gap_across_file_boundary(tmp_path):
    first = make_report(tmp_path, "a.csv", "1765454400,100,102,99,101,8\\n")
    second = make_report(tmp_path, "b.csv", "1765455300,103,105,102,104,11\\n")
    dataset = combine_archive_reports((first, second))
    assert dataset.gap_count == 1
    assert dataset.missing_candle_count == 2


def test_rejects_overlapping_files(tmp_path):
    first = make_report(tmp_path, "a.csv", "1765454400,100,102,99,101,8\\n")
    second = make_report(
        tmp_path, "b.csv", "1765454400,101,103,100,102,9\\n"
    )
    with pytest.raises(ValueError, match="overlap"):
        combine_archive_reports((first, second))


def test_rejects_symbol_and_timeframe_mismatch(tmp_path):
    base = make_report(tmp_path, "a.csv", "1765454400,100,102,99,101,8\\n")
    other_symbol = make_report(
        tmp_path, "b.csv", "1765454700,101,103,100,102,9\\n", symbol="ETH/USD"
    )
    other_timeframe = make_report(
        tmp_path,
        "c.csv",
        "1765454400,100,102,99,101,8\\n",
        timeframe="1m",
    )
    with pytest.raises(ValueError, match="same symbol"):
        combine_archive_reports((base, other_symbol))
    with pytest.raises(ValueError, match="same timeframe"):
        combine_archive_reports((base, other_timeframe))


def test_rejects_empty_input_and_invalid_digest(tmp_path):
    with pytest.raises(ValueError, match="at least one"):
        combine_archive_reports(())
    report = make_report(tmp_path, "a.csv", "1765454400,100,102,99,101,8\\n")
    with pytest.raises(ValueError, match="SHA-256"):
        combine_archive_reports((replace(report, source_sha256="bad"),))
