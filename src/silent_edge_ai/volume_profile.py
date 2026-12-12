"""Trade-level volume-at-price aggregation for public exchange trades.

Volumes are base-asset quantities. Rows aggregate observed executions into
equal-width price bins; they are not order-book depth or inferred candle volume.
The retained window is bounded and its coverage begins at process start.
"""
from __future__ import annotations

from collections import OrderedDict, deque
from datetime import UTC, date
from threading import RLock
from typing import Any

from silent_edge_ai.live_market import TradeTick


class TradeVolumeProfile:
    """Bounded, thread-safe profile built only from observed trade ticks."""

    def __init__(self, *, source: str = "EXCHANGE_PUBLIC_TRADES", max_trades: int = 20_000, deduplication_limit: int = 40_000) -> None:
        if max_trades < 1 or deduplication_limit < max_trades:
            raise ValueError("deduplication_limit must be >= max_trades >= 1")
        if not source or not source.strip():
            raise ValueError("source must be a non-empty provider label")
        self.source = source
        self.max_trades = max_trades
        self.deduplication_limit = deduplication_limit
        self._trades: dict[str, deque[TradeTick]] = {}
        self._seen: dict[str, OrderedDict[str, None]] = {}
        self._lock = RLock()

    def add(self, tick: TradeTick) -> bool:
        """Store one observed trade; return False for duplicate or late IDs."""
        if tick.quantity <= 0:
            return False
        with self._lock:
            if tick.trade_id is not None:
                seen = self._seen.setdefault(tick.symbol, OrderedDict())
                if tick.trade_id in seen:
                    return False
            rows = self._trades.setdefault(tick.symbol, deque(maxlen=self.max_trades))
            if rows and tick.timestamp < rows[-1].timestamp:
                return False
            if tick.trade_id is not None:
                seen[tick.trade_id] = None
                while len(seen) > self.deduplication_limit:
                    seen.popitem(last=False)
            rows.append(tick)
            return True

    def snapshot(
        self,
        symbol: str,
        *,
        bins: int = 40,
        limit: int | None = None,
        session_date: date | None = None,
        value_area_percent: float = 70.0,
    ) -> dict[str, Any]:
        """Return profile levels and provenance for the selected retained trades."""
        if bins < 1 or bins > 200:
            raise ValueError("bins must be between 1 and 200")
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")
        if not 0 < value_area_percent <= 100:
            raise ValueError("value_area_percent must be in (0, 100]")
        with self._lock:
            rows = list(self._trades.get(symbol, ()))
        if limit is not None:
            rows = rows[-limit:]
        if session_date is not None:
            rows = [tick for tick in rows if tick.timestamp.astimezone(UTC).date() == session_date]
        if not rows:
            return {
                "status": "COLLECTING", "source": self.source,
                "symbol": symbol, "trade_count": 0, "volume_unit": "base_asset",
                "rows": [], "poc": None, "vah": None, "val": None,
                "buy_volume": 0.0, "sell_volume": 0.0, "unclassified_volume": 0.0,
                "window_start": None, "window_end": None,
                "coverage": "NO_TRADES_RECEIVED", "value_area_percent": value_area_percent,
            }
        low = min(tick.price for tick in rows)
        high = max(tick.price for tick in rows)
        width = (high - low) / bins if high > low else 0.0
        profile = [
            {"low": low + i * width if width else low,
             "high": low + (i + 1) * width if width else high,
             "volume": 0.0, "buy_volume": 0.0, "sell_volume": 0.0,
             "unclassified_volume": 0.0}
            for i in range(bins if width else 1)
        ]
        for tick in rows:
            index = min(len(profile) - 1, int((tick.price - low) / width) if width else 0)
            row = profile[index]
            row["volume"] += tick.quantity
            if tick.aggressor_side == "buy":
                row["buy_volume"] += tick.quantity
            elif tick.aggressor_side == "sell":
                row["sell_volume"] += tick.quantity
            else:
                row["unclassified_volume"] += tick.quantity
        total = sum(row["volume"] for row in profile)
        poc_index = max(range(len(profile)), key=lambda i: profile[i]["volume"])
        first = last = poc_index
        accumulated = profile[poc_index]["volume"]
        target = total * value_area_percent / 100.0
        while accumulated < target and (first > 0 or last < len(profile) - 1):
            below = profile[first - 1]["volume"] if first > 0 else -1.0
            above = profile[last + 1]["volume"] if last < len(profile) - 1 else -1.0
            if above > below:
                last += 1
                accumulated += profile[last]["volume"]
            else:
                first -= 1
                accumulated += profile[first]["volume"]
        return {
            "status": "READY", "source": self.source, "symbol": symbol,
            "trade_count": len(rows), "volume_unit": "base_asset", "total_volume": total,
            "buy_volume": sum(row["buy_volume"] for row in profile),
            "sell_volume": sum(row["sell_volume"] for row in profile),
            "unclassified_volume": sum(row["unclassified_volume"] for row in profile),
            "poc": (profile[poc_index]["low"] + profile[poc_index]["high"]) / 2.0,
            "vah": profile[last]["high"], "val": profile[first]["low"],
            "poc_volume": profile[poc_index]["volume"], "rows": profile,
            "window_start": rows[0].timestamp.astimezone(UTC).isoformat(),
            "window_end": rows[-1].timestamp.astimezone(UTC).isoformat(),
            "coverage": "RETAINED_TRADES_SINCE_PROCESS_START_OR_WINDOW_LIMIT",
            "value_area_percent": value_area_percent,
        }
