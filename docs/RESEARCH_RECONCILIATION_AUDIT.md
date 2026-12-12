# BTC/USD Research Reconciliation Audit

**Status:** setup-to-trade and trade-ledger reconciliations completed; long-only and synthetic bidirectional results reviewed. No repeatable edge established.  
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

## Completed setup-to-trade reconciliation

The completed audit workflow is [run 48975850135](https://github.com/Acexon1212/SILENTEDGE-AI/actions/runs/48975850135). It used the same Bitfinex archive and 90-day / 25,920-candle test window. In the frictionless $10 spot scenario, all 36 setup rows reconcile to 23 trades and 13 explicit skips:

| Outcome | Count | Explanation |
|---|---:|---|
| `TRADE_RECORDED` | 23 | Executed trades |
| `SHORT_SKIPPED_SPOT_ONLY` | 11 | Short setups are intentionally not executed in the long-only spot simulator |
| `POSITION_ALREADY_OPEN` | 1 | A prior position occupied the next entry candle |
| `NO_ENTRY_CANDLE` | 1 | The signal formed at the final candle close of its daily test fold; its next 5m entry candle lies outside that fold's execution slice |
| **Total** | **36** | **36 audit rows; 23 executed + 13 skipped** |

No setup rows are missing. In the high-cost stress case, one additional BUY setup was blocked by the existing daily drawdown guard; that is a different scenario, not part of the frictionless 13-skip breakdown.

## Completed trade-ledger reconciliation

For the frictionless $10 scenario:

| Measure | Result |
|---|---:|
| Net PnL from trade ledger | -$0.1261009074 |
| Net PnL from fold equity changes | -$0.1261009074 |
| Reconciliation delta | approximately -$2.55e-15 |
| Sum of nominal R | -1.2581274437 R |
| Mean nominal R per trade | -0.0547011932 R |
| Mean fold expectancy across 90 folds | -0.0096371352 R |
| Sum of effective R using cash-adjusted stop risk | -9.8069092533 R |

The PnL ledger reconciles to fold equity changes within floating-point tolerance. The mean fold expectancy and mean trade expectancy differ because the former weights each fold equally and includes zero-trade folds, while the latter weights each executed trade equally.

### Important risk-denominator finding

All 23 frictionless $10 trades were cash-capped by the long-only spot simulator. Their nominal risk budgets summed to $2.29797, while the modeled stop risk after the cash cap summed to only $0.51337 (about 22.3% of the nominal budget). The existing `r_multiple` denominator is the nominal risk budget, not the smaller modeled stop risk after cash capping.

This does not change the recorded dollar PnL or indicate that the 1% risk ceiling was exceeded; the cash cap reduced position size. It does mean that the old R statistics are **nominal-budget R**, not realized modeled-stop-risk R. Both are now reported separately. For future comparisons, do not describe the nominal R figure as actual stop-risk-normalized performance.

## Cost sensitivity and evidence status

For the same $10 initial balance and 23-trade baseline policy:

| Scenario | Net PnL | Profit factor | Win rate |
|---|---:|---:|---:|
| Frictionless reference | -$0.1261 | 0.6535 | 21.74% |
| Low-cost stress | -$0.4761 | 0.2620 | 17.39% |
| Medium-cost stress | -$0.8786 | 0.1056 | 13.04% |
| High-cost stress | -$1.2687 | 0.0083 | 8.70% |

Cost inputs are illustrative stress assumptions, not verified Bitfinex fees, spreads or fills. The candidate remains `INSUFFICIENT_SAMPLE`; this is not evidence of a repeatable profitable edge.

## Complete directional price-path evaluation

The same completed comparison artifact also contains a separate bidirectional research pass. It runs the existing BUY and SELL setup paths symmetrically with `spot_only_cash=False`, so the 11 short setups are no longer silently omitted from this *price-path* evaluation. This is not merged into the long-only spot results above.

For the baseline policy, frictionless reference:

| Measure | Result |
|---|---:|
| Executed directional trades | 34 |
| BUY trades | 23 |
| SELL trades | 11 |
| Win rate | 20.59% |
| R profit factor | 0.4786 |
| Mean R per trade | -0.39955 R |
| Sum of R | -13.5847 R |
| Positive folds | 4 / 90 |
| BUY expectancy | -0.49313 R across 23 trades |
| SELL expectancy | -0.20387 R across 11 trades |

The directional pass therefore does not reveal a hidden short-side edge. SELL results are less negative than BUY results in this small sample, but 11 trades are not enough to establish a separate short strategy.

The same baseline directional policy under the illustrative cost stresses produced:

| Scenario | Trades | Mean R/trade | R profit factor | Positive folds |
|---|---:|---:|---:|---:|
| Frictionless | 34 | -0.3995 | 0.4786 | 4 / 90 |
| Low cost | 33 | -0.7013 | 0.0984 | 1 / 90 |
| Medium cost | 32 | -0.8098 | 0.0238 | 0 / 90 |
| High cost | 31 | -0.8429 | 0.0059 | 0 / 90 |

An exit-only challenger that moved the stop to breakeven after +1R improved the frictionless mean from -0.3995R to -0.3726R, but remained negative and did not change the trade count. Under the nonzero cost scenarios it did not improve the aggregate result.

**Execution boundary:** this bidirectional pass is explicitly labelled synthetic price-path R research. It does not model borrow availability, margin requirements, funding, liquidation, venue-specific short constraints, or verified live execution. The cost scenarios remain illustrative. It must not be described as a futures or margin backtest.

**Research conclusion:** the 11 omitted SELL setups were not the reason the long-only candidate looked weak. When both directions are evaluated, the baseline remains negative before costs and deteriorates sharply under cost stress. No current evidence supports relaxing filters, enabling live trading, or claiming a repeatable edge.

**Strategy coverage boundary:** this artifact evaluates the Trend Pullback Continuation setup generator only. It does not establish results for Liquidity Sweep Reversal or Range Rejection. Those two strategies still require separate, independently specified causal setup generators, exits, and same-fold backtests before the three-strategy system can be judged as a whole.

## Validation and reserved data

- The audit comparison workflow completed successfully, including the identical archive download, research-audit run, unchanged foundation run and artifact upload.
- The audit branch's Python tests and Ruff check passed in [CI run 48976027263](https://github.com/Acexon1212/SILENTEDGE-AI/actions/runs/48976027263).
- The final 30-day holdout (8,640 five-minute candles) and one-day embargo (288 five-minute candles) remain `RESERVED_UNTOUCHED_NOT_EVALUATED`.
- No strategy thresholds, entries, exits, risk controls or production behavior were changed.

The setup and PnL reconciliation questions are answered, and the separate bidirectional price-path pass has also been reviewed. The evidence is negative but still limited: 34 directional trades are insufficient to establish a durable edge, and the holdout must remain untouched until the research protocol authorizes a final evaluation.
