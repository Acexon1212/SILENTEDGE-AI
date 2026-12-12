"""SQLite-backed, append-only registry for reproducible strategy experiments."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from silent_edge_ai.archive_manager import HistoricalDataset
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.strategy_experiments import StrategyExperimentReport


@dataclass(frozen=True)
class StoredExperiment:
    """Verified registry record and its decoded research payload."""

    experiment_id: str
    created_at: datetime
    symbol: str
    category: str
    payload_sha256: str
    payload: dict[str, Any]


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _dataset_provenance(datasets: dict[str, HistoricalDataset]) -> dict[str, Any]:
    return {
        timeframe: {
            "symbol": dataset.symbol,
            "timeframe": dataset.timeframe,
            "candle_count": dataset.candle_count,
            "first_timestamp": dataset.first_timestamp.isoformat(),
            "last_timestamp": dataset.last_timestamp.isoformat(),
            "source_files": list(dataset.source_files),
            "source_sha256": list(dataset.source_sha256),
            "combined_sha256": dataset.combined_sha256,
            "gap_count": dataset.gap_count,
            "missing_candle_count": dataset.missing_candle_count,
        }
        for timeframe, dataset in sorted(datasets.items())
    }


def _report_payload(report: StrategyExperimentReport) -> dict[str, Any]:
    variants = []
    for item in report.variants:
        folds = []
        for fold in item.report.folds:
            result = fold.result
            folds.append({
                "fold_number": fold.fold_number,
                "training_start": fold.training_start.isoformat(),
                "training_end": fold.training_end.isoformat(),
                "testing_start": fold.testing_start.isoformat(),
                "testing_end": fold.testing_end.isoformat(),
                "setups_count": fold.setups_count,
                "initial_equity": result.initial_equity,
                "final_equity": result.final_equity,
                "trade_count": len(result.trades),
                "win_rate": result.win_rate,
                "expectancy_r": result.expectancy,
                "profit_factor": result.profit_factor,
                "max_drawdown": result.max_drawdown,
                "daily_drawdown_halts": result.daily_drawdown_halts,
                "trades": [
                    {
                        key: value.isoformat() if isinstance(value, datetime) else value
                        for key, value in asdict(trade).items()
                    }
                    for trade in result.trades
                ],
            })
        variants.append({
            "name": item.name,
            "configuration_fingerprint": item.configuration_fingerprint,
            "profit_factor": item.profit_factor,
            "positive_folds": item.positive_folds,
            "fold_count": item.fold_count,
            "sample_status": item.sample_status,
            "total_trades": item.report.total_trades,
            "total_net_pnl": item.report.total_net_pnl,
            "aggregate_win_rate": item.report.aggregate_win_rate,
            "mean_fold_expectancy_r": item.report.mean_fold_expectancy,
            "folds": folds,
        })
    return {
        "symbol": report.symbol,
        "note": report.note,
        "variants": variants,
    }


class ExperimentRegistry:
    """Small local SQLite registry; records are immutable after insertion."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = str(database_path)
        if self.database_path != ":memory:":
            Path(self.database_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS experiments (
                    experiment_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    category TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    payload_sha256 TEXT NOT NULL
                )
            """)
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_experiments_created "
                "ON experiments(created_at DESC)"
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def save(
        self,
        report: StrategyExperimentReport,
        *,
        datasets_by_timeframe: dict[str, HistoricalDataset],
        category: MarketCategory,
        backtest_config: BacktestConfig,
        holdout_manifest: dict[str, Any] | None = None,
        experiment_id: str | None = None,
    ) -> StoredExperiment:
        """Persist a report with dataset hashes and every explicit cost input."""
        if not datasets_by_timeframe:
            raise ValueError("Dataset provenance is required")
        symbols = {dataset.symbol for dataset in datasets_by_timeframe.values()}
        if symbols != {report.symbol}:
            raise ValueError("Report and archive datasets must use the same symbol")
        identifier = experiment_id or str(uuid.uuid4())
        try:
            uuid.UUID(identifier)
        except (ValueError, AttributeError) as exc:
            raise ValueError("experiment_id must be a UUID") from exc

        created = datetime.now(UTC)
        payload = {
            "schema_version": 1,
            "report": _report_payload(report),
            "dataset_provenance": _dataset_provenance(datasets_by_timeframe),
            "backtest_config": asdict(backtest_config),
            "category": category.value,
            "final_holdout": holdout_manifest,
        }
        encoded = _canonical_json(payload)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO experiments "
                "(experiment_id, created_at, symbol, category, payload_json, payload_sha256) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (identifier, created.isoformat(), report.symbol, category.value, encoded, digest),
            )
        return StoredExperiment(identifier, created, report.symbol, category.value, digest, payload)

    def get(self, experiment_id: str) -> StoredExperiment:
        """Load one record and verify its content digest before returning it."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM experiments WHERE experiment_id = ?", (experiment_id,)
            ).fetchone()
        if row is None:
            raise KeyError(experiment_id)
        encoded = row["payload_json"]
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        if digest != row["payload_sha256"]:
            raise ValueError("Experiment registry integrity check failed")
        return StoredExperiment(
            experiment_id=row["experiment_id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            symbol=row["symbol"],
            category=row["category"],
            payload_sha256=digest,
            payload=json.loads(encoded),
        )

    def list_recent(self, limit: int = 50) -> tuple[StoredExperiment, ...]:
        """Return newest records first, verifying every returned payload."""
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        with self._connect() as connection:
            identifiers = connection.execute(
                "SELECT experiment_id FROM experiments "
                "ORDER BY created_at DESC, experiment_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return tuple(self.get(row["experiment_id"]) for row in identifiers)
