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


## Confirmation freshness

Trend Pullback Continuation accepts a 5m BOS/CHoCH only when the event is on
the latest fully closed 5m candle. Entry is evaluated at the next available
candle, so an older trigger is discarded instead of being treated as a fresh
signal several candles later. This is an entry-timing integrity rule, not an
additional indicator filter and not a claim of positive expectancy. It must
be re-evaluated on the same walk-forward archive and execution-cost scenarios;
the final chronological holdout remains excluded.

## Remaining validation work

- Add a lower-timeframe execution mode for reconstructing more of the price
  path where suitable granular data is available. Do not infer intrabar order
  from a single OHLC candle.
- Use `chronological_holdout_split` to reserve a final chronological test
  block, with an optional embargo, before strategy selection. The helper is
  implemented; the BTC comparison now reserves the final 30 days by default,
  separated by a one-day embargo, and excludes that data from all variant
  scoring and CSCV selection.
- Use `probability_of_backtest_overfitting` on aligned strategy return series
  to estimate CSCV selection bias. This diagnostic is implemented and tested,
  but it has not yet been applied to the current strategy comparison. Deflated
  Sharpe Ratio and a full record of all tried variants remain future work.
- Use venue-specific spread, fee, funding and slippage evidence where available.
  Placeholder stress costs must remain labelled illustrative.

The engine remains research-only. It does not submit orders or manage a live
account.


## Optional lower-timeframe execution

Walk-forward research can use an optional 1-minute archive for trade
execution while retaining the 5-minute archive for signal decisions and
fold boundaries. Each fold receives only 1-minute candles inside its own
test window; the strategy still sees the same fully closed 5m/15m/1h/4h
decision context. This reduces, but does not eliminate, intrabar path
uncertainty.

The current verified comparison archive contains no 1-minute dataset, so this
mode has not yet been used for performance claims. It must be supplied and
validated before selecting `execution_timeframe="1m"`. If the 1-minute
coverage does not span a fold, the evaluator fails rather than silently
falling back to 5-minute candles.


## Holdout and strategy-selection diagnostics

The validation module provides a chronological final-holdout splitter with an
optional embargo interval and a combinatorially symmetric cross-validation
(CSCV) Probability of Backtest Overfitting diagnostic. CSCV requires aligned
return series for every strategy and evaluates whether the strategy selected
in-sample tends to rank below the median out of sample across combinatorial
splits. The comparison script now reports this diagnostic across its policy
variants and breakeven challengers using independent daily-fold net returns.

The current comparison must still finish before its PBO values can be reviewed.
The newly reserved holdout is not used by this comparison and has not yet been
evaluated. The PBO estimate is only as meaningful as the return series and
experiment history supplied to it. A Deflated Sharpe Ratio implementation is
not included yet.
