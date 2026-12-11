"""Fetch real Bitfinex BTC/USD candles on a cloud runner and export research CSVs.

No account or API key is required. Data is fetched in bounded 10,000-candle
pages. The 4h series is aggregated from complete UTC groups of four 1h candles.
"""
from __future__ import annotations

import argparse
import csv
import json
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

API = "https://api-pub.bitfinex.com/v2/candles"
INTERVALS = {"5m": ("5m", 300), "15m": ("15m", 900), "1h": ("1h", 3600)}


def to_epoch_ms(value: str) -> int:
    parsed = date.fromisoformat(value)
    return int(datetime(parsed.year, parsed.month, parsed.day, tzinfo=UTC).timestamp() * 1000)


def fetch_candles(timeframe: str, start_ms: int, end_ms: int) -> list[list[float]]:
    api_interval, seconds = INTERVALS[timeframe]
    cursor = start_ms
    result: list[list[float]] = []
    seen: set[int] = set()
    while cursor < end_ms:
        params = urllib.parse.urlencode(
            {"start": cursor, "end": end_ms, "limit": 10000, "sort": 1}
        )
        url = f"{API}/trade:{api_interval}:tBTCUSD/hist?{params}"
        request = urllib.request.Request(url, headers={"User-Agent": "SILENT-EDGE-AI/1.0"})
        with urllib.request.urlopen(request, timeout=45) as response:
            payload = json.loads(response.read())
        if not isinstance(payload, list):
            raise ValueError(f"Unexpected Bitfinex response for {timeframe}: {payload!r}")
        if not payload:
            break
        payload.sort(key=lambda row: int(row[0]))
        added = 0
        for row in payload:
            if len(row) < 6:
                raise ValueError("Bitfinex returned a malformed candle")
            stamp = int(row[0])
            if stamp < start_ms or stamp > end_ms or stamp in seen:
                continue
            seen.add(stamp)
            # Bitfinex order: MTS, OPEN, CLOSE, HIGH, LOW, VOLUME.
            result.append([stamp / 1000, row[1], row[3], row[4], row[2], row[5]])
            added += 1
        last_stamp = int(payload[-1][0])
        if last_stamp < cursor or added == 0:
            break
        cursor = last_stamp + seconds * 1000
        print(f"{timeframe}: fetched {len(result):,} candles", flush=True)
        if len(payload) < 10000:
            break
        time.sleep(2.1)  # Public API limit: 30 requests/minute.
    result.sort(key=lambda row: row[0])
    return result


def aggregate_4h(hourly: list[list[float]]) -> list[list[float]]:
    groups: dict[int, list[list[float]]] = defaultdict(list)
    for row in hourly:
        bucket = int(row[0] // 14400) * 14400
        groups[bucket].append(row)
    output = []
    for bucket, rows in sorted(groups.items()):
        rows.sort(key=lambda row: row[0])
        if len(rows) != 4 or [int(row[0]) for row in rows] != [
            bucket, bucket + 3600, bucket + 7200, bucket + 10800
        ]:
            continue
        output.append([
            bucket, rows[0][1], max(row[2] for row in rows),
            min(row[3] for row in rows), rows[-1][4],
            sum(row[5] for row in rows),
        ])
    return output


def write_csv(path: Path, rows: list[list[float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2020-01-01", help="UTC start date (YYYY-MM-DD)")
    parser.add_argument("--end", default=datetime.now(UTC).date().isoformat(),
                        help="UTC end date, exclusive (YYYY-MM-DD)")
    parser.add_argument("--output", type=Path, default=Path("data/archives/bitfinex"))
    args = parser.parse_args()
    start_ms, end_ms = to_epoch_ms(args.start), to_epoch_ms(args.end) - 1
    if start_ms >= end_ms:
        raise SystemExit("--start must be earlier than --end")

    summaries = {}
    fetched = {}
    for timeframe in ("5m", "15m", "1h"):
        rows = fetch_candles(timeframe, start_ms, end_ms)
        if not rows:
            raise SystemExit(f"No Bitfinex BTC/USD candles returned for {timeframe}")
        fetched[timeframe] = rows
        write_csv(args.output / f"BTCUSD_{timeframe}.csv", rows)
        summaries[timeframe] = {
            "candles": len(rows), "first_utc": datetime.fromtimestamp(rows[0][0], UTC).isoformat(),
            "last_utc": datetime.fromtimestamp(rows[-1][0], UTC).isoformat(),
        }

    four_hour = aggregate_4h(fetched["1h"])
    if not four_hour:
        raise SystemExit("Not enough complete hourly candles to construct 4h candles")
    write_csv(args.output / "BTCUSD_4h.csv", four_hour)
    summaries["4h"] = {
        "candles": len(four_hour),
        "first_utc": datetime.fromtimestamp(four_hour[0][0], UTC).isoformat(),
        "last_utc": datetime.fromtimestamp(four_hour[-1][0], UTC).isoformat(),
        "derived_from": "four consecutive UTC 1h candles",
    }
    manifest = {
        "provider": "Bitfinex public REST API",
        "market": "BTC/USD spot (tBTCUSD)",
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "start_date_utc_inclusive": args.start,
        "end_date_utc_exclusive": args.end,
        "timeframes": summaries,
        "note": "Real exchange candles; no missing intervals are fabricated. "
                "4h bars are aggregated only from complete groups of four 1h bars.",
    }
    (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps(manifest, indent=2), flush=True)


if __name__ == "__main__":
    main()
