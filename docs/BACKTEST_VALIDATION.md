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


## Trend Pullback Continuation entry sequence

The development candidate now applies these closed-candle conditions:

1. The 4H EMA20/EMA50/EMA200 stack must agree with price position relative to
   EMA20 and the recent EMA20 slope. Confirmed 4H swing highs and lows must
   also form higher highs/higher lows for longs, or lower highs/lower lows for
   shorts.
2. The 1H EMA stack, price position and EMA20 slope must align with the 4H
   direction. The 4H trend vote and 1H alignment vote are separate evidence
   contributions rather than two copies of the same vote.
3. A recent 15m candle must pull back to the EMA20 area within 0.25 ATR and
   close back on the trend side of both EMA20 and EMA50 with a directional
   body. This is unchanged in the current experiment.
4. The latest closed 5m candle must close beyond a confirmed local swing in
   the trend direction after the 15m pullback. A BOS/CHoCH from an earlier
   candle is not accepted as a delayed entry.
5. Entry is evaluated at the next available 5m candle, after the break
   candle has closed. The proposed stop is placed beyond that 5m break
   candle's extreme with a 0.10 ATR buffer. Existing stop-distance validation
   and 1R/2R research targets still apply.
6. A strict retest-and-reclaim mode remains available inside the strategy
   helper as a unit-tested control, but is not the default development
   candidate in this revision.

This is a research candidate informed by discretionary EMA-pullback and
structure-break practices. It is not a proven edge. ADX/DMI, volume,
liquidity sweeps, displacement, FVG and premium/discount remain context and
are not mandatory gates for this strategy.

The signal alignment score is a configured confluence score, not a win
probability. A score of 90/100 does not mean a 90% chance of winning. Higher
timeframe trend and multi-timeframe alignment are related market evidence,
not statistically independent predictors.

## Remaining validation work

- Add a lower-timeframe execution mode for reconstructing more of the price
  path where suitable granular data is available. Do not infer intrabar order
  from a single OHLC candle.
- Use `chronological_holdout_split` to reserve a final chronological test
  block, with an optional embargo, before strategy selection. The helper is
  implemented; the BTC comparison now reserves the final 30 days by default,
  separated by a one-day embargo, and excludes that data from all variant
  scoring and CSCV selection.
- The comparison now applies the simplified CSCV Probability of
  Backtest Overfitting diagnostic to aligned policy-variant daily-fold returns.
  The previous seven-variant study reported a high PBO estimate (about 95.7%),
  which is a selection-bias warning, not a probability that the market strategy
  will lose. The diagnostic uses mean fold return as its selection metric;
  Deflated Sharpe Ratio and a complete experiment registry remain future work.
- The final 30-day chronological holdout is reserved with a one-day embargo
  and remains untouched. It must not be evaluated until a candidate rule set
  is frozen. The new retest candidate is still under development-window review.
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

The previous comparison completed and its PBO result is available for review.
The newly reserved final holdout was not used and has not yet been evaluated.
The PBO estimate is only as meaningful as the return series and experiment
history supplied to it. A Deflated Sharpe Ratio implementation is not included yet.
