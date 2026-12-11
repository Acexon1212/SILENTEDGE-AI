"""Initial research instruments and market-specific execution metadata.

Provider/broker-specific fields intentionally remain unset until verified.
This prevents the research engine from inventing spreads, contract sizes,
leverage, or trading sessions.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class MarketCategory(str, Enum):
    CRYPTO = "crypto"
    FOREX = "forex"
    METALS = "metals"
    INDICES = "indices"


class SessionModel(str, Enum):
    CONTINUOUS_24_7 = "continuous_24_7"
    GLOBAL_WEEKDAY = "global_weekday"
    EXCHANGE_DEFINED = "exchange_defined"


@dataclass(frozen=True)
class ExecutionSpec:
    """Execution facts that must be supplied by a verified provider/broker."""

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


def _instrument(
    symbol: str, category: MarketCategory, session: SessionModel
) -> InstrumentSpec:
    return InstrumentSpec(symbol=symbol, category=category, session_model=session)


INSTRUMENTS: tuple[InstrumentSpec, ...] = (
    _instrument("BTC/USD", MarketCategory.CRYPTO, SessionModel.CONTINUOUS_24_7),
    _instrument("ETH/USD", MarketCategory.CRYPTO, SessionModel.CONTINUOUS_24_7),
    _instrument("SOL/USD", MarketCategory.CRYPTO, SessionModel.CONTINUOUS_24_7),
    _instrument("BTC/USDT", MarketCategory.CRYPTO, SessionModel.CONTINUOUS_24_7),
    _instrument("ETH/USDT", MarketCategory.CRYPTO, SessionModel.CONTINUOUS_24_7),
    _instrument("SOL/USDT", MarketCategory.CRYPTO, SessionModel.CONTINUOUS_24_7),
    _instrument("EUR/USD", MarketCategory.FOREX, SessionModel.GLOBAL_WEEKDAY),
    _instrument("GBP/USD", MarketCategory.FOREX, SessionModel.GLOBAL_WEEKDAY),
    _instrument("USD/JPY", MarketCategory.FOREX, SessionModel.GLOBAL_WEEKDAY),
    _instrument("XAU/USD", MarketCategory.METALS, SessionModel.GLOBAL_WEEKDAY),
    _instrument("XAG/USD", MarketCategory.METALS, SessionModel.GLOBAL_WEEKDAY),
    _instrument("US100", MarketCategory.INDICES, SessionModel.EXCHANGE_DEFINED),
    _instrument("US500", MarketCategory.INDICES, SessionModel.EXCHANGE_DEFINED),
    _instrument("US30", MarketCategory.INDICES, SessionModel.EXCHANGE_DEFINED),
)

INSTRUMENT_BY_SYMBOL = {item.symbol: item for item in INSTRUMENTS}


def get_instrument(symbol: str) -> InstrumentSpec:
    """Look up a configured research instrument by its exact symbol."""
    try:
        return INSTRUMENT_BY_SYMBOL[symbol.upper()]
    except KeyError as exc:
        raise ValueError(f"Unknown research instrument: {symbol}") from exc


def instruments_for(category: MarketCategory) -> tuple[InstrumentSpec, ...]:
    """Return instruments belonging to one market category."""
    return tuple(item for item in INSTRUMENTS if item.category == category)
