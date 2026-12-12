# Research exit management

The backtest engine supports an optional breakeven-stop overlay through
`BacktestConfig.breakeven_trigger_r`.

- `None` (default) preserves the original fixed-stop behaviour.
- A positive R multiple arms a stop-to-entry move after that favourable
  excursion is reached.
- The updated stop is active from the **next candle**, not the trigger candle.
  OHLC candles do not reveal intrabar high/low ordering, so applying a newly
  armed stop inside the same candle would introduce path assumptions.
- The feature applies symmetrically to BUY and SELL paper simulations.
- A breakeven exit is not necessarily net-flat: spread, slippage and
  commissions can still produce a loss.
- Gap-through execution is modelled at the candle open with the configured
  spread and slippage.

The BTC/USD comparison script runs this as a separate 1R exit-management
challenger against the same signal rules, entries, stop levels, data folds and
cost assumptions. The baseline remains included. This is a research comparison,
not an automatic change to the live signal policy and not evidence of a
profitable edge.

No order execution, broker connection, or live trading action is added.
