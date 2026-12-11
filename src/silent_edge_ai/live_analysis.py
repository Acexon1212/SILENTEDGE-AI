"""Fetch closed BiQuote candles and pass them to the existing analysis pipeline."""
from __future__ import annotations
from collections.abc import Mapping
from silent_edge_ai.biquote_market_data import BiQuotePublicClient
from silent_edge_ai.instruments import get_instrument
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import MarketAnalysis, REQUIRED_TIMEFRAMES, analyze_market

TIMEFRAME_INTERVALS = {"4h": "4h", "1h": "1h", "15m": "15m", "5m": "5m"}


def closed_candles_by_timeframe(
    client: BiQuotePublicClient, symbol: str, *, limit: int = 220
) -> dict[str, list[Candle]]:
    """Load only provider-confirmed closed candles; never infer/fill missing bars."""
    instrument = get_instrument(symbol)
    symbol = instrument.symbol
    if not 200 <= limit <= 1000:
        raise ValueError("limit must be between 200 and 1000 for full EMA200 context")
    result: dict[str, list[Candle]] = {}
    for timeframe in REQUIRED_TIMEFRAMES:
        rows = client.candles(symbol, TIMEFRAME_INTERVALS[timeframe], limit)
        closed = [row.candle for row in rows if not row.is_open]
        if len(closed) < 200:
            raise ValueError(f"{symbol} {timeframe}: need at least 200 closed candles; received {len(closed)}")
        for previous, current in zip(closed, closed[1:]):
            if current.timestamp <= previous.timestamp:
                raise ValueError(f"{symbol} {timeframe}: candles are not strictly chronological")
        result[timeframe] = closed
    return result


def analyze_biquote_market(
    client: BiQuotePublicClient, symbol: str, *, limit: int = 220
) -> MarketAnalysis:
    """Fetch 4h/1h/15m/5m closed bars and run BOS/CHoCH/FVG/MTF analysis.

    BiQuote FX/CFD tick volume is not exchange-traded volume. The normalized
    Candle.volume is therefore retained only as provider-reported volume; a
    zero value remains zero and no synthetic volume is fabricated.
    """
    instrument = get_instrument(symbol)
    candles = closed_candles_by_timeframe(client, instrument.symbol, limit=limit)
    return analyze_market(symbol=instrument.symbol, category=instrument.category,
                          candles_by_timeframe=candles)
