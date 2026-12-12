"""Deterministic, single-instrument historical simulation.

Signals are supplied with their decision timestamp and levels. Entries occur
only on the next available candle. Costs are explicit caller inputs; this
module never invents broker or exchange execution conditions.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import isfinite

from silent_edge_ai.models import Candle


@dataclass(frozen=True)
class BacktestSetup:
    signal_time: datetime
    direction: int
    stop_price: float
    target_price: float


@dataclass(frozen=True)
class BacktestConfig:
    initial_equity: float
    risk_fraction: float
    spread_price: float
    slippage_fraction: float
    commission_fraction_per_side: float
    daily_drawdown_limit: float = 0.02
    spot_only_cash: bool = False
    # Optional research exit rule: after this many initial R of favourable
    # excursion, move the protective stop to entry for subsequent candles.
    # None preserves the original fixed-stop behaviour.
    breakeven_trigger_r: float | None = None

    def __post_init__(self) -> None:
        values = (
            self.initial_equity, self.risk_fraction, self.spread_price,
            self.slippage_fraction, self.commission_fraction_per_side,
            self.daily_drawdown_limit,
        )
        if not all(isfinite(value) for value in values):
            raise ValueError("Backtest configuration values must be finite")
        if self.initial_equity <= 0:
            raise ValueError("initial_equity must be positive")
        if not 0 < self.risk_fraction <= 0.01:
            raise ValueError("risk_fraction must be in (0, 0.01]")
        if min(self.spread_price, self.slippage_fraction, self.commission_fraction_per_side) < 0:
            raise ValueError("Execution costs cannot be negative")
        if not 0 < self.daily_drawdown_limit <= 1:
            raise ValueError("daily_drawdown_limit must be in (0, 1]")
        if self.breakeven_trigger_r is not None and (
            not isfinite(self.breakeven_trigger_r) or self.breakeven_trigger_r <= 0
        ):
            raise ValueError("breakeven_trigger_r must be a finite positive R multiple or None")


@dataclass(frozen=True)
class BacktestSetupAudit:
    """Research-only outcome record for one proposed setup."""

    signal_time: datetime
    direction: int
    outcome: str
    reason: str
    entry_time: datetime | None = None
    risk_budget_usd: float | None = None
    modeled_stop_risk_usd: float | None = None
    cash_capped: bool = False
    trade_index: int | None = None


@dataclass(frozen=True)
class BacktestTrade:
    direction: int
    signal_time: datetime
    entry_time: datetime
    exit_time: datetime
    entry_price: float
    exit_price: float
    stop_price: float
    target_price: float
    quantity: float
    gross_pnl: float
    costs: float
    net_pnl: float
    r_multiple: float
    exit_reason: str
    risk_budget_usd: float = 0.0
    modeled_stop_risk_usd: float = 0.0
    cash_capped: bool = False
    effective_r_multiple: float = 0.0


@dataclass(frozen=True)
class BacktestResult:
    initial_equity: float
    final_equity: float
    trades: tuple[BacktestTrade, ...]
    win_rate: float
    expectancy: float
    profit_factor: float | None
    max_drawdown: float
    daily_drawdown_halts: int
    setup_audit: tuple[BacktestSetupAudit, ...] = ()


def run_backtest(
    candles: list[Candle] | tuple[Candle, ...],
    setups: list[BacktestSetup] | tuple[BacktestSetup, ...],
    config: BacktestConfig,
) -> BacktestResult:
    """Run a conservative next-candle-entry backtest for one instrument.

    If stop and target are both touched in one candle, stop is assumed first.
    An open position is closed at the final candle close. One position at a
    time is simulated. Spread is a full quoted spread in price units.
    """
    if len(candles) < 2:
        raise ValueError("At least two candles are required")
    if any(candles[i].timestamp >= candles[i + 1].timestamp for i in range(len(candles) - 1)):
        raise ValueError("Candles must be strictly chronological")
    ordered_setups = sorted(setups, key=lambda setup: setup.signal_time)
    if any(ordered_setups[i].signal_time >= ordered_setups[i + 1].signal_time for i in range(len(ordered_setups) - 1)):
        raise ValueError("Setup timestamps must be unique and chronological")
    if any(setup.signal_time.tzinfo is None for setup in ordered_setups):
        raise ValueError("Setup timestamps must be timezone-aware")
    if any(setup.direction not in (-1, 1) for setup in ordered_setups):
        raise ValueError("Setup direction must be +1 or -1")
    if any(not isfinite(value) or value <= 0 for setup in ordered_setups for value in (setup.stop_price, setup.target_price)):
        raise ValueError("Stop and target prices must be finite and positive")

    equity = config.initial_equity
    peak_equity = equity
    max_drawdown = 0.0
    trades: list[BacktestTrade] = []
    setup_audit: list[BacktestSetupAudit] = []
    daily_halts = 0
    blocked_dates: set[date] = set()
    daily_start_equity: dict[date, float] = {}
    last_exit_index = -1

    for setup in ordered_setups:
        entry_index = next(
            (i for i, candle in enumerate(candles) if candle.timestamp >= setup.signal_time),
            None,
        )
        if entry_index is None:
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "NO_ENTRY_CANDLE",
            ))
            continue
        if entry_index <= last_exit_index:
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "POSITION_ALREADY_OPEN",
                entry_time=candles[entry_index].timestamp,
            ))
            continue
        entry_candle = candles[entry_index]
        if config.spot_only_cash and setup.direction != 1:
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "SHORT_SKIPPED_SPOT_ONLY",
                entry_time=entry_candle.timestamp,
            ))
            continue
        day = entry_candle.timestamp.astimezone(UTC).date()
        if day in blocked_dates:
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "DAILY_DRAWDOWN_BLOCKED",
                entry_time=entry_candle.timestamp,
            ))
            continue
        day_start_equity = daily_start_equity.setdefault(day, equity)
        half_spread = config.spread_price / 2
        entry_slippage = entry_candle.open * config.slippage_fraction
        entry = (
            entry_candle.open + half_spread + entry_slippage
            if setup.direction == 1
            else entry_candle.open - half_spread - entry_slippage
        )
        if entry <= 0:
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "NON_POSITIVE_ENTRY_PRICE",
                entry_time=entry_candle.timestamp,
            ))
            continue
        if setup.direction == 1 and not (setup.stop_price < entry < setup.target_price):
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "ENTRY_OUTSIDE_STOP_TARGET",
                entry_time=entry_candle.timestamp,
            ))
            continue
        if setup.direction == -1 and not (setup.target_price < entry < setup.stop_price):
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "ENTRY_OUTSIDE_STOP_TARGET",
                entry_time=entry_candle.timestamp,
            ))
            continue

        stop_slippage = setup.stop_price * config.slippage_fraction
        stop_exit_estimate = (
            setup.stop_price - half_spread - stop_slippage
            if setup.direction == 1
            else setup.stop_price + half_spread + stop_slippage
        )
        stop_cost_per_unit = abs(entry - stop_exit_estimate)
        estimated_commission_per_unit = (
            entry + abs(stop_exit_estimate)
        ) * config.commission_fraction_per_side
        risk_per_unit = stop_cost_per_unit + estimated_commission_per_unit
        if risk_per_unit <= 0:
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "NON_POSITIVE_STOP_RISK",
                entry_time=entry_candle.timestamp,
            ))
            continue
        risk_budget = equity * config.risk_fraction
        quantity = risk_budget / risk_per_unit
        uncapped_quantity = quantity
        if config.spot_only_cash:
            # Spot-only simulation: never borrow cash or increase risk to meet
            # an exchange minimum. Cap quantity at the available cash balance.
            quantity = min(quantity, max(equity, 0.0) / entry)
        cash_capped = quantity < uncapped_quantity
        if quantity <= 0 or not isfinite(quantity):
            setup_audit.append(BacktestSetupAudit(
                setup.signal_time, setup.direction, "SKIPPED", "INVALID_POSITION_SIZE",
                entry_time=entry_candle.timestamp,
                risk_budget_usd=risk_budget,
                cash_capped=cash_capped,
            ))
            continue
        modeled_stop_risk_usd = risk_per_unit * quantity

        exit_price = None
        exit_time = None
        exit_reason = ""
        exit_index = entry_index
        initial_price_risk = abs(entry - setup.stop_price)
        active_stop = setup.stop_price
        breakeven_armed = False
        for index in range(entry_index, len(candles)):
            candle = candles[index]
            candle_day = candle.timestamp.astimezone(UTC).date()
            if candle_day not in daily_start_equity:
                if index == entry_index:
                    # The day's risk budget starts from account equity before
                    # this position is opened.
                    daily_start_equity[candle_day] = equity
                else:
                    # For a position carried into a new UTC day, reset the
                    # baseline to its mark-to-market value at this candle open.
                    prior_close = candles[index - 1].close
                    close_mark = (
                        (prior_close - entry) * quantity * setup.direction
                    )
                    close_exit_cost = (
                        config.spread_price * quantity
                        + prior_close * quantity * config.slippage_fraction
                        + (entry + prior_close) * quantity
                        * config.commission_fraction_per_side
                    )
                    daily_start_equity[candle_day] = max(
                        equity + close_mark - close_exit_cost, 0.0
                    )

            if setup.direction == 1:
                stop_hit = candle.low <= active_stop
                target_hit = candle.high >= setup.target_price
                stop_reference = min(candle.open, active_stop)
                stop_gap = candle.open < active_stop
                adverse_reference = min(candle.open, candle.low)
            else:
                stop_hit = candle.high >= active_stop
                target_hit = candle.low <= setup.target_price
                stop_reference = max(candle.open, active_stop)
                stop_gap = candle.open > active_stop
                adverse_reference = max(candle.open, candle.high)

            # Intraday account protection: mark the open position at the
            # candle's adverse extreme, including estimated round-trip costs.
            # If the daily limit is crossed before the normal stop, close at
            # that conservative adverse price and block new entries for the
            # breached UTC date. OHLC cannot reveal the exact intrabar path.
            day_equity = daily_start_equity[candle_day]
            adverse_slippage = adverse_reference * config.slippage_fraction
            adverse_fill = (
                adverse_reference - half_spread - adverse_slippage
                if setup.direction == 1
                else adverse_reference + half_spread + adverse_slippage
            )
            adverse_gross = (
                (adverse_fill - entry) * quantity * setup.direction
            )
            adverse_costs = (
                entry * quantity * config.commission_fraction_per_side
                + abs(adverse_fill) * quantity
                * config.commission_fraction_per_side
            )
            adverse_equity = equity + adverse_gross - adverse_costs
            daily_breach = (
                day_equity > 0
                and (day_equity - adverse_equity) / day_equity
                >= config.daily_drawdown_limit
            )
            if daily_breach and not stop_hit:
                exit_price = adverse_fill
                exit_time = candle.timestamp
                exit_index = index
                exit_reason = "DAILY_DRAWDOWN_HALT"
                blocked_dates.add(candle_day)
                daily_halts += 1
                break

            if stop_hit:
                adverse = stop_reference * config.slippage_fraction
                exit_price = (
                    stop_reference - half_spread - adverse
                    if setup.direction == 1
                    else stop_reference + half_spread + adverse
                )
                if breakeven_armed:
                    exit_reason = "BREAKEVEN_GAP" if stop_gap else "BREAKEVEN_STOP"
                else:
                    exit_reason = (
                        "STOP_GAP" if stop_gap
                        else "STOP (pessimistic same-candle ordering)"
                    )
            elif target_hit:
                adverse = setup.target_price * config.slippage_fraction
                exit_price = (
                    setup.target_price - half_spread - adverse
                    if setup.direction == 1
                    else setup.target_price + half_spread + adverse
                )
                exit_reason = "TARGET"
            if exit_price is not None:
                exit_time = candle.timestamp
                exit_index = index
                break

            # OHLC cannot reveal whether the high or low came first. A newly
            # armed breakeven stop therefore becomes active only next candle.
            trigger_r = config.breakeven_trigger_r
            if trigger_r is not None and not breakeven_armed:
                trigger_price = entry + setup.direction * initial_price_risk * trigger_r
                reached_trigger = (
                    candle.high >= trigger_price
                    if setup.direction == 1
                    else candle.low <= trigger_price
                )
                if reached_trigger:
                    active_stop = entry
                    breakeven_armed = True

        if exit_price is None:
            final_candle = candles[-1]
            adverse = final_candle.close * config.slippage_fraction
            exit_price = (
                final_candle.close - half_spread - adverse
                if setup.direction == 1
                else final_candle.close + half_spread + adverse
            )
            exit_time = final_candle.timestamp
            exit_reason = "END_OF_DATA"
            exit_index = len(candles) - 1

        gross_pnl = (exit_price - entry) * quantity * setup.direction
        entry_commission = entry * quantity * config.commission_fraction_per_side
        exit_commission = abs(exit_price) * quantity * config.commission_fraction_per_side
        costs = entry_commission + exit_commission
        net_pnl = gross_pnl - costs
        equity += net_pnl
        initial_risk = risk_budget
        trades.append(BacktestTrade(
            direction=setup.direction,
            signal_time=setup.signal_time,
            entry_time=entry_candle.timestamp,
            exit_time=exit_time,
            entry_price=entry,
            exit_price=exit_price,
            stop_price=setup.stop_price,
            target_price=setup.target_price,
            quantity=quantity,
            gross_pnl=gross_pnl,
            costs=costs,
            net_pnl=net_pnl,
            r_multiple=net_pnl / initial_risk,
            exit_reason=exit_reason,
            risk_budget_usd=risk_budget,
            modeled_stop_risk_usd=modeled_stop_risk_usd,
            cash_capped=cash_capped,
            effective_r_multiple=(
                net_pnl / modeled_stop_risk_usd
                if modeled_stop_risk_usd > 0 else 0.0
            ),
        ))
        setup_audit.append(BacktestSetupAudit(
            setup.signal_time,
            setup.direction,
            "EXECUTED",
            "TRADE_RECORDED",
            entry_time=entry_candle.timestamp,
            risk_budget_usd=risk_budget,
            modeled_stop_risk_usd=modeled_stop_risk_usd,
            cash_capped=cash_capped,
            trade_index=len(trades) - 1,
        ))
        last_exit_index = exit_index
        peak_equity = max(peak_equity, equity)
        if peak_equity > 0:
            max_drawdown = max(max_drawdown, (peak_equity - equity) / peak_equity)
        exit_day = exit_time.astimezone(UTC).date()
        exit_day_start = daily_start_equity.get(exit_day, day_start_equity)
        if (
            exit_day not in blocked_dates
            and exit_day_start > 0
            and (exit_day_start - equity) / exit_day_start
            >= config.daily_drawdown_limit
        ):
            blocked_dates.add(exit_day)
            daily_halts += 1

    wins = sum(trade.net_pnl > 0 for trade in trades)
    gross_profit = sum(trade.net_pnl for trade in trades if trade.net_pnl > 0)
    gross_loss = -sum(trade.net_pnl for trade in trades if trade.net_pnl < 0)
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else None
    expectancy = sum(trade.r_multiple for trade in trades) / len(trades) if trades else 0.0
    return BacktestResult(
        initial_equity=config.initial_equity,
        final_equity=equity,
        trades=tuple(trades),
        win_rate=wins / len(trades) if trades else 0.0,
        expectancy=expectancy,
        profit_factor=profit_factor,
        max_drawdown=max_drawdown,
        daily_drawdown_halts=daily_halts,
        setup_audit=tuple(setup_audit),
    )
