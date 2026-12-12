# BTC/USD Research Reconciliation Audit

**Status:** historical report arithmetic reconciled; setup-to-trade attribution pending the instrumented 90-day rerun.  
**Scope:** research only. No strategy thresholds, entries, exits, risk limits, live connections, or execution behavior are changed.  
**Data boundary:** the archived final 30-day holdout and one-day embargo remain reserved and are not passed to the selection/backtest workflow.

## Source run and reproducibility boundary

The source report is GitHub Actions run [48968645428](https://github.com/Acexon1212/SILENTEDGE-AI/actions/runs/48968645428), created 2026-12-12. It used the verified Bitfinex BTC/USD archive, 90 daily walk-forward folds and 25,920 5-minute test candles. The source artifact contains the comparison and fold-level metrics, but not a per-setup skip ledger or full trade ledger.

The audit branch retains the same strategy and walk-forward implementation used for that run. The changes in this branch are research instrumentation: per-setup outcomes, risk-budget/cash-cap metadata, and reporting checks. The 4H gate fields added after the source run are diagnostics only.

## What the source report establishes

For the $10 starting-balance, frictionless-reference, long-only spot comparison:

| Measure | Source result |
|---|---:|
| Test folds | 90 |
| Test candles | 25,920 |
| Proposed setups | 36 |
| Recorded trades | 23 |
| Folds containing at least one setup | 19 |
| Folds containing at least one trade | 14 |
| Folds with zero trades | 76 |
| Mean of 90 fold expectancy values | -0.0096371352 R |
| Sum of trade R reconstructed from fold expectancy × trades-per-fold | -1.2581274437 R |
| Trade-weighted mean R | -0.0547011932 R |
| Sum of independent-fold net PnL | -$0.1261009074 |
| Profit factor | 0.6535189787 |
| Positive folds | 4 |

The reported mean fold expectancy is an **equal-weighted mean of fold-level expectancies**. Each fold's expectancy is that fold's mean trade R, or zero if the fold has no trades. It is therefore not the same statistic as the trade-weighted mean across 23 trades.

Consequently, multiplying -0.0096371352 R by 90 gives -0.8673421705 R, which is the sum of the 90 *fold-average* expectancy values. It is not total trade R. The trade-weighted result reconstructed from the fold means is -0.0547011932 R per trade, or -1.2581274437 R across the 23 trades. The dollar PnL is a separate sum of each fold's dollar outcomes, with capital reset between folds.

This resolves the apparent discrepancy raised in the manual review: the figures use different aggregation weights and denominators. The earlier conditional conversion based on a fixed $0.10 per R was not sufficient to prove an arithmetic error.

## Reconciliation of 38 confirmed sequence states versus 36 signals

The same source artifact reports:

- `TREND_PULLBACK_BREAK_CONFIRMED`: 38
- BUY signals: 25
- SELL signals: 11
- Total directional signals / proposed setups: 36
- Two WAIT reasons after sequence confirmation:
  - structural stop distance 3.034 ATR, above the 3.000 ATR maximum;
  - structural stop distance 4.609 ATR, above the 3.000 ATR maximum.

Thus the 38 confirmed sequence states reduce to 36 directional signals because two fail the structural stop-distance validation. The difference is not evidence of a lost or duplicated setup.

The setup-sequence counters sum to 25,921, while the test window contains 25,920 candles. The generation helper admits a decision at exactly `test_start` (`decision_time < decision_start_time` is the skip condition), but the walk-forward fold later excludes a setup at exactly that boundary (`test_start < setup.signal_time`). The cached analysis diagnostics can therefore include one leading boundary snapshot that is not part of the fold's candidate/trade sample. This explains the one-count offset; it does not imply 37 missing candles.

## What remains open: 36 proposed setups versus 23 trades

The old report does not record why each setup failed to become a trade. The 13-count difference must not be assigned to specific causes without evidence. Plausible simulator outcomes include short setups being skipped in spot-only mode, a position already occupying the entry candle, missing entry candles, or invalid entry relative to stop/target. The new audit records an explicit reason for each submitted setup so the rerun can determine the actual breakdown.

The simulator also sizes from a nominal risk budget, then caps quantity at available cash in spot-only mode. The trade's legacy `r_multiple` is net PnL divided by the nominal risk budget. The new audit additionally records the modeled stop risk after the cash cap and an effective R based on that adjusted risk. These are explanatory fields only; the risk limit remains 1% per trade and the daily drawdown limit remains 2%.

## Next validation gate

The isolated audit branch runs the exact 90-day source comparison against the same archived dataset, with the final holdout and embargo still excluded. The output must satisfy:

1. One audit row for every proposed setup.
2. Executed setup audit rows equal recorded trades.
3. Trade-ledger net PnL equals fold equity changes within floating-point tolerance.
4. Per-trade nominal and cash-cap-adjusted stop risk are both visible.
5. The frictionless $10 setup/trade/performance metrics reproduce the source run within small numeric tolerance.

Only after that rerun completes can the 13 unexecuted setups be attributed conclusively. No strategy change is supported by this audit.
