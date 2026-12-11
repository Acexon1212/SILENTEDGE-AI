"""Research instruments and market-specific execution metadata."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class MarketCategory(str, Enum):
    CRYPTO = "crypto"
    FOREX = "forex"
    METALS = "metals"

class SessionModel(str, Enum):
    CONTINUOUS_24_7 = "continuous_24_7"
    GLOBAL_WEEKDAY = "global_weekday"

@dataclass(frozen=True)
class ExecutionSpec:
    typical_spread: float | None = None
    spread_unit: str | None = None
    contract_size: float | None = None
    contract_unit: str | None = None
    leverage_assumption: float | None = None
    commission_per_unit: float | None = None
    commission_currency: str | None = None
    slippage_assumption: float | None = None
    funding_or_swap_assumption: float | None = None
    trading_hours_note: str = "UNVERIFIED: configure from selected provider"

@dataclass(frozen=True)
class InstrumentSpec:
    symbol: str
    category: MarketCategory
    session_model: SessionModel
    execution: ExecutionSpec = ExecutionSpec()

def _instrument(symbol: str, category: MarketCategory, session: SessionModel) -> InstrumentSpec:
    return InstrumentSpec(symbol=symbol, category=category, session_model=session)

INSTRUMENTS: tuple[InstrumentSpec, ...] = (
    *(_instrument(s, MarketCategory.CRYPTO, SessionModel.CONTINUOUS_24_7) for s in
      ("BTC/USD", "ETH/USD", "SOL/USD", "BTC/USDT", "ETH/USDT", "SOL/USDT")),
    *(_instrument(s, MarketCategory.FOREX, SessionModel.GLOBAL_WEEKDAY) for s in
      ("EUR/USD", "GBP/USD", "USD/JPY")),
    *(_instrument(s, MarketCategory.METALS, SessionModel.GLOBAL_WEEKDAY) for s in
      ("XAU/USD", "XAG/USD")),
)
INSTRUMENT_BY_SYMBOL = {item.symbol: item for item in INSTRUMENTS}

def get_instrument(symbol: str) -> InstrumentSpec:
    try:
        return INSTRUMENT_BY_SYMBOL[symbol.upper()]
    except KeyError as exc:
        raise ValueError(f"Unknown research instrument: {symbol}") from exc

def instruments_for(category: MarketCategory) -> tuple[InstrumentSpec, ...]:
    return tuple(item for item in INSTRUMENTS if item.category == category)
