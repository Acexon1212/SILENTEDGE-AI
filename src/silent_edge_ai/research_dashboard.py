"""Read-only tabular view over persisted strategy experiment records."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from silent_edge_ai.experiment_registry import ExperimentRegistry


@dataclass(frozen=True)
class ExperimentDashboardRow:
    """One strategy variant as a compact research dashboard row."""

    experiment_id: str
    created_at: datetime
    symbol: str
    category: str
    variant: str
    sample_status: str
    trades: int
    net_pnl: float
    win_rate: float
    profit_factor: float | None
    positive_folds: int
    fold_count: int
    max_fold_drawdown: float


def build_experiment_dashboard(
    registry: ExperimentRegistry,
    *,
    limit: int = 50,
) -> tuple[ExperimentDashboardRow, ...]:
    """Return recent persisted experiment variants, newest experiment first.

    Rows are not ranked: the dashboard is a comparison surface, not an
    automatic strategy selector. Empty registries return an empty tuple.
    """
    rows: list[ExperimentDashboardRow] = []
    for record in registry.list_recent(limit=limit):
        report = record.payload["report"]
        for variant in report["variants"]:
            fold_drawdowns = [
                fold["max_drawdown"] for fold in variant["folds"]
            ]
            rows.append(ExperimentDashboardRow(
                experiment_id=record.experiment_id,
                created_at=record.created_at,
                symbol=record.symbol,
                category=record.category,
                variant=variant["name"],
                sample_status=variant["sample_status"],
                trades=variant["total_trades"],
                net_pnl=variant["total_net_pnl"],
                win_rate=variant["aggregate_win_rate"],
                profit_factor=variant["profit_factor"],
                positive_folds=variant["positive_folds"],
                fold_count=variant["fold_count"],
                max_fold_drawdown=max(fold_drawdowns, default=0.0),
            ))
    return tuple(rows)
