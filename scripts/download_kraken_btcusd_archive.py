"""Download and extract Kraken's official BTC/USD historical OHLCVT archive.

The full Kraken archive is large (five approximately 2 GB parts). This script
keeps the downloaded ZIP outside Git, verifies Kraken's published SHA-256, and
extracts only the BTC/USD 5m, 15m, 1h and 4h source CSVs.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import urllib.request
import zipfile
from pathlib import Path

from silent_edge_ai.archive import import_ohlcvt_csv

BASE_URL = "https://assets.kraken.com/marketing/institutions/"
PARTS = tuple(f"Kraken_OHLCVT_Full.zip.part{i:02d}" for i in range(5))
PART_SHA256 = {
    PARTS[0]: "12ce809a0cc12c421f9bb871434f71eca8b3c258cb194efae258318a683b9491",
    PARTS[1]: "7086e1915e79b5157fae05978ca9603da7f918a091652b5fdedda7d7a53d03ee",
    PARTS[2]: "880fcf84e177e50ca946f3f5cb6d57c721a4950853ca1bf6bdde526896013cc1",
    PARTS[3]: "3fa1fdfbb94c5a3cc861068a11b5c309502a8ac8da0f4c6f091c5a2968451157",
    PARTS[4]: "db2c8b80c92a2e09b3f71f464b0b55574bd56c645d2560169dbbe4887b9c00eb",
}
EXPECTED_ZIP_SHA256 = (
    "bc273e9027470b07d790a7fa4df9bb43f0dfc527c20c6ecae48402e123e7b1c7"
)
TARGETS = {"5": "BTCUSD_5m.csv", "15": "BTCUSD_15m.csv",
           "60": "BTCUSD_1h.csv", "240": "BTCUSD_4h.csv"}
PAIR_FILE = re.compile(r"(?:^|/)XBTUSD_(5|15|60|240)\.csv$", re.IGNORECASE)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_archive(work_dir: Path) -> Path:
    work_dir.mkdir(parents=True, exist_ok=True)
    archive = work_dir / "Kraken_OHLCVT_Full.zip"
    if archive.exists():
        actual = sha256_file(archive)
        if actual == EXPECTED_ZIP_SHA256:
            return archive
        raise ValueError(
            f"Existing archive checksum mismatch: {actual}. "
            "Remove the damaged ZIP and its parts, then retry."
        )

    part_paths = []
    for filename in PARTS:
        destination = work_dir / filename
        if destination.exists() and sha256_file(destination) != PART_SHA256[filename]:
            destination.unlink()
        if not destination.exists():
            url = BASE_URL + filename
            print(f"Downloading {filename} (about 2 GB) ...")
            urllib.request.urlretrieve(url, destination)
        actual_part_hash = sha256_file(destination)
        if actual_part_hash != PART_SHA256[filename]:
            destination.unlink(missing_ok=True)
            raise ValueError(
                f"Checksum failed for {filename}; the incomplete file was removed. "
                "Run the command again to retry."
            )
        part_paths.append(destination)

    print("Joining five archive parts ...")
    with archive.open("wb") as output:
        for part in part_paths:
            with part.open("rb") as source:
                shutil.copyfileobj(source, output, length=1024 * 1024)

    actual = sha256_file(archive)
    if actual != EXPECTED_ZIP_SHA256:
        archive.unlink(missing_ok=True)
        raise ValueError(
            "Kraken archive SHA-256 verification failed: "
            f"expected {EXPECTED_ZIP_SHA256}, received {actual}"
        )
    return archive


def extract_btcusd(archive: Path, output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    extracted: dict[str, Path] = {}
    with zipfile.ZipFile(archive) as zipped:
        matches: dict[str, str] = {}
        for member in zipped.namelist():
            match = PAIR_FILE.search(member)
            if match:
                interval = match.group(1)
                if interval in matches:
                    raise ValueError(
                        f"Archive contains multiple BTC/USD files for {interval}m"
                    )
                matches[interval] = member

        missing = set(TARGETS) - set(matches)
        if missing:
            raise ValueError(
                "Could not locate expected Kraken XBTUSD files for minute "
                f"intervals: {', '.join(sorted(missing))}. "
                "Inspect the archive manifest before changing the matcher."
            )

        for interval, member in matches.items():
            destination = output_dir / TARGETS[interval]
            with zipped.open(member) as source, destination.open("wb") as target:
                shutil.copyfileobj(source, target, length=1024 * 1024)
            extracted[interval] = destination
    return extracted


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--work-dir", type=Path, default=Path("data/kraken_download"),
        help="Temporary directory for the large ZIP and its five parts.",
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("data/archives/kraken"),
        help="Directory for the four extracted BTC/USD CSV files.",
    )
    parser.add_argument(
        "--keep-download", action="store_true",
        help="Keep the large ZIP and five parts after extraction.",
    )
    args = parser.parse_args()

    archive = download_archive(args.work_dir)
    extracted = extract_btcusd(archive, args.output_dir)
    print("Verified BTC/USD historical files:")
    timeframe_by_interval = {"240": "4h", "60": "1h", "15": "15m", "5": "5m"}
    for interval in ("240", "60", "15", "5"):
        path = extracted[interval]
        report = import_ohlcvt_csv(
            path, symbol="BTC/USD", timeframe=timeframe_by_interval[interval]
        )
        print(
            f"  {path}: {report.candle_count:,} candles; "
            f"{report.first_timestamp.isoformat()} to "
            f"{report.last_timestamp.isoformat()}; "
            f"{report.missing_candle_count:,} missing intervals; "
            f"SHA-256 {report.source_sha256}"
        )
    print("Source: Kraken OHLCVT; full-history archive through 2026-09-30.")
    print("Rows are native Kraken OHLCVT; gaps are not filled.")
    if not args.keep_download:
        for part in PARTS:
            (args.work_dir / part).unlink(missing_ok=True)
        archive.unlink(missing_ok=True)
        print("Removed large download parts and assembled ZIP.")


if __name__ == "__main__":
    main()
