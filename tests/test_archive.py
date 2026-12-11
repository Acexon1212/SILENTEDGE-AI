"""Tests for offline OHLCVT archive ingestion."""
from pathlib import Path

import pytest

from silent_edge_ai.archive import import_ohlcvt_csv


def write_csv(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "BTCUSD_5.csv"
    path.write_text(content, encoding="utf-8")
    return path


def test_imports_headerless_kraken_ohlcvt_and_reports_integrity(tmp_path):
    path = write_csv(
        tmp_path,
        "1765454400,100,102,99,101,12.5,42\n"
        "1765454700,101,103,100,102,15.0,51\n"
        "1765455300,102,104,101,103,17.0,63\n",
    )
    report = import_ohlcvt_csv(path, symbol="btc/usd", timeframe="5m")
    assert report.symbol == "BTC/USD"
    assert report.timeframe == "5m"
    assert report.candle_count == 3
    assert report.gap_count == 1
    assert report.missing_candle_count == 1
    assert len(report.source_sha256) == 64
    assert report.candles[0].open == 100
    assert report.candles[-1].close == 103


def test_imports_headered_csv(tmp_path):
    path = write_csv(
        tmp_path,
        "time,open,high,low,close,volume,count\n"
        "1765454400,100,102,99,101,12.5,42\n",
    )
    report = import_ohlcvt_csv(path, symbol="ETH/USD", timeframe="1h")
    assert report.candle_count == 1
    assert report.candles[0].volume == 12.5


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("", "empty"),
        ("1765454400,100,99,99,101,12,42\n", "invalid OHLCVT row"),
        (
            (
                "1765454400,100,102,99,101,12,42\n"
                "1765454400,101,103,100,102,15,51\n"
            ),
            "duplicate timestamp",
        ),
        (
            (
                "1765454700,100,102,99,101,12,42\n"
                "1765454400,101,103,100,102,15,51\n"
            ),
            "out of order",
        ),
    ],
)
def test_rejects_invalid_archive_rows(tmp_path, content, message):
    path = write_csv(tmp_path, content)
    with pytest.raises(ValueError, match=message):
        import_ohlcvt_csv(path, symbol="BTC/USD", timeframe="5m")


def test_rejects_unsupported_timeframe(tmp_path):
    path = write_csv(tmp_path, "1765454400,100,102,99,101,12,42\n")
    with pytest.raises(ValueError, match="unsupported timeframe"):
        import_ohlcvt_csv(path, symbol="BTC/USD", timeframe="2h")


def test_imports_bitfinex_six_column_ohlcv_csv_without_fake_trade_count(tmp_path):
    path = write_csv(
        tmp_path,
        "timestamp,open,high,low,close,volume\\n"
        "1765454400,100,102,99,101,12.5\\n"
        "1765454700,101,103,100,102,15.0\\n",
    )
    report = import_ohlcvt_csv(path, symbol="BTC/USD", timeframe="5m")
    assert report.candle_count == 2
    assert report.candles[0].open == 100
    assert report.candles[0].high == 102
    assert report.candles[0].low == 99
    assert report.candles[0].close == 101
    assert report.candles[0].volume == 12.5
    assert report.source_file == "BTCUSD_5.csv"
