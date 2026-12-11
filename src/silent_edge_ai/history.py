"""Bounded historical-data orchestration for Kraken-supported crypto markets.

Kraken's public OHLC endpoint returns at most the most recent 720 candles per
request. This module makes that limit explicit and never fabricates older data.
It is read-only and has no credential or order-placement capability.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from types import MappingProxyType

from silent_edge_ai.backtest import BacktestConfig, BacktestResult, run_backtest
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.market_data import KrakenPublicDataClient
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline_adapter import build_pipeline_setups

KRAKEN_RESEARCH_PAIRS = {
    "BTC/USD": "XBTUSD",
    "ETH/USD": "ETHUSD",
    "SOL/USD": "SOLUSD",
}
KRAKEN_TIMEFRAME_INTERVALS = {
    "4h": 240,
    "1h": 60,
    "15m": 15,
    "5m": 5,
}
KRAKEN_OHLC_MAX_CANDLES = 720


@dataclass(frozen=True)
class HistoricalMarketData:
    """One bounded, closed-candle snapshot from Kraken."""

    symbol: str
    provider_pair: str
    fetched_at: datetime
    candles_by_timeframe: Mapping[str, tuple[Candle, ...]]

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")
        object.__setattr__(
            self,
            "candles_by_timeframe",
            MappingProxyType({
                timeframe: tuple(candles)
                for timeframe, candles in self.candles_by_timeframe.items()
            }),
        )


@dataclass(frozen=True)
class KrakenResearchBacktest:
    """Data, generated setups, and simulation result kept together."""

    market_data: HistoricalMarketData
    setups_count: int
    result: BacktestResult


def _validate_closed_history(
    candles: list[Candle], timeframe: str, fetched_at: datetime
) -> tuple[Candle, ...]:
    duration = timedelta(minutes=KRAKEN_TIMEFRAME_INTERVALS[timeframe])
    if not candles:
        raise ValueError(f"Kraken returned no closed candles for {timeframe}")
    if len(candles) > KRAKEN_OHLC_MAX_CANDLES:
        raise ValueError(
            f"Kraken returned more than {KRAKEN_OHLC_MAX_CANDLES} candles for {timeframe}"
        )
    for previous, current in pairwise(candles):
        if current.timestamp <= previous.timestamp:
            raise ValueError(f"{timeframe} candles are not strictly chronological")
    if any(candle.timestamp + duration > fetched_at for candle in candles):
        raise ValueError(f"{timeframe} history contains a candle not yet closed")
    return tuple(candles)


def fetch_kraken_multi_timeframe_history(
    symbol: str,
    *,
    client: KrakenPublicDataClient | None = None,
    as_of: datetime | None = None,
) -> HistoricalMarketData:
    """Fetch the latest closed 4h/1h/15m/5m candles for a supported crypto pair.

    The public OHLC endpoint is bounded to the latest 720 candles per
    timeframe. It is not a full-history downloader. Calls are deliberately
    sequential to avoid unnecessary request bursts.
    """
    normalized_symbol = symbol.strip().upper()
    if normalized_symbol not in KRAKEN_RESEARCH_PAIRS:
        raise ValueError(
            "Kraken historical integration currently supports BTC/USD, ETH/USD, and SOL/USD only"
        )
    fetched_at = as_of or datetime.now(UTC)
    if fetched_at.tzinfo is None:
        raise ValueError("as_of must be timezone-aware")
    fetched_at = fetched_at.astimezone(UTC)
    data_client = client or KrakenPublicDataClient()
    pair = KRAKEN_RESEARCH_PAIRS[normalized_symbol]
    histories: dict[str, tuple[Candle, ...]] = {}

    for timeframe, interval in KRAKEN_TIMEFRAME_INTERVALS.items():
        candles = data_client.get_ohlc(pair=pair, interval=interval)
        histories[timeframe] = _validate_closed_history(
            candles, timeframe, fetched_at
        )

    return HistoricalMarketData(
        symbol=normalized_symbol,
        provider_pair=pair,
        fetched_at=fetched_at,
        candles_by_timeframe=histories,
    )


def run_kraken_research_backtest(
    symbol: str,
    *,
    config: BacktestConfig,
    client: KrakenPublicDataClient | None = None,
    as_of: datetime | None = None,
) -> KrakenResearchBacktest:
    """Fetch bounded Kraken candles, create causal pipeline setups, and simulate.

    The caller must supply explicit spread, slippage, and commission values in
    BacktestConfig. These are not inferred from Kraken OHLC candles.
    """
    market_data = fetch_kraken_multi_timeframe_history(
        symbol, client=client, as_of=as_of
    )
    setups = build_pipeline_setups(
        symbol=market_data.symbol,
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=market_data.candles_by_timeframe,
    )
    result = run_backtest(
        candles=market_data.candles_by_timeframe["5m"],
        setups=setups,
        config=config,
    )
    return KrakenResearchBacktest(
        market_data=market_data,
        setups_count=len(setups),
        result=result,
    )
