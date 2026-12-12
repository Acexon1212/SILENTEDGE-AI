# Backtest risk and validation controls

This document describes the research simulator's controls. They are not a claim
that historical fills or live execution will match the model.

## Daily drawdown

The simulator tracks a UTC-day equity baseline. For an open position, it marks
the position at each candle's adverse OHLC extreme and includes estimated
round-trip spread, slippage and commission when checking the configured daily
drawdown threshold. If the threshold is crossed before the protective stop is
hit, the position is closed at that conservative adverse reference and new
entries are blocked for the remainder of that UTC date.

A position carried across a UTC date boundary receives a new daily baseline
from the preceding available candle close, marked to market with estimated
closing costs. This means an overnight gap is counted against the new day's
drawdown. If the protective stop is also crossed, the simulator uses its
existing stop/gap execution rule; the realized loss is then checked against
the current day's baseline.

OHLC data cannot establish the intrabar path. The adverse-extreme check is
intentionally conservative and may assume a price excursion occurred before
a favourable move in the same candle. Missing candles also mean the preceding
available close is only an approximation of the UTC boundary mark.

The daily limit is a research guard, not a guaranteed live loss cap. Gaps,
liquidity, partial fills, venue outages and execution latency can produce
larger losses.

## Lookahead regression

The causal candle builder exposes only candles whose close time is at or
before the decision timestamp. A regression test now compares all earlier
decision histories generated from an archive with those generated after
appending additional future candles. Earlier histories must remain identical.

This is a targeted regression check, not a complete proof against all forms of
lookahead or data leakage. Strategy-specific indicators, feature engineering,
parameter selection and external data joins still require review.

## Remaining validation work

- Add a lower-timeframe execution mode for reconstructing more of the price
  path where suitable granular data is available. Do not infer intrabar order
  from a single OHLC candle.
- Keep a final chronological test period untouched during strategy selection.
- Track the number of strategy variants tried and apply multiple-testing
  controls such as Probability of Backtest Overfitting or Deflated Sharpe Ratio
  before interpreting a selected result.
- Use venue-specific spread, fee, funding and slippage evidence where available.
  Placeholder stress costs must remain labelled illustrative.

The engine remains research-only. It does not submit orders or manage a live
account.
