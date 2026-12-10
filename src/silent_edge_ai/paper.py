"""Paper-only order validation. No broker or exchange execution exists here."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class PaperOrder:
    symbol: str
    side: Literal["buy", "sell"]
    quantity: float
    entry_price: float
    stop_price: float


def validate_paper_order(order: PaperOrder) -> tuple[bool, str]:
    if not order.symbol.strip():
        return False, "Symbol is required"
    if order.side not in ("buy", "sell"):
        return False, "Side must be buy or sell"
    if order.quantity <= 0 or order.entry_price <= 0 or order.stop_price <= 0:
        return False, "Quantity and prices must be positive"
    if order.side == "buy" and order.stop_price >= order.entry_price:
        return False, "A buy order requires its stop below entry"
    if order.side == "sell" and order.stop_price <= order.entry_price:
        return False, "A sell order requires its stop above entry"
    return True, "Paper order passes basic validation"
