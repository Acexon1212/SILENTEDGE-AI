# SILENT EDGE AI — manual multi-AI research review

- Frozen packet: `ba9ee44a262b82c126ba59e992189edb2c5b6b0fc954b0fb770a7b6c530fa5da`
- Status: **REVIEW_SET_COMPLETE**
- Assessment agreement: **all three reviewers flag a research issue**
- Missing reviewers: none

> Advisory research only. No voting, signal generation, strategy promotion, risk-control changes or execution.

## Common findings

1. The no-retest candidate does not demonstrate an edge: 23 trades, 21.74% win rate, PF 0.6535, mean daily fold expectancy -0.009637R, and 4/90 positive folds. Sample status remains `INSUFFICIENT_SAMPLE`.
2. The foundation baseline has only one trade and cannot support a reliable comparison.
3. The combined 4H EMA + swing rejection count does not isolate the responsible gate. Independent pass/reject and joint counts are needed.
4. Higher-timeframe candle-close alignment, confirmed pivot lag, BOS/CHoCH causality and next-candle entry semantics require code-level verification.
5. Reconcile 38 confirmed setup events against 36 candidate setups, and explain the 13 setups that did not become trades.
6. No evidence supports relaxing 15m EMA50. Preserve all three approved strategies and the existing 1% per-trade / 2% daily drawdown controls.
7. Keep the final 30-day holdout and one-day embargo untouched.

## Reviewer-specific additions

- **Claude:** raised a conditional expectancy-to-dollar-PnL reconciliation question. The 90-fold mean expectancy sums to approximately -0.86733R. If, and only if, one R were $0.10, that would imply about -$0.0867 rather than -$0.1261. The packet does not state the actual R-to-dollar sizing conversion, so this is not yet a proven arithmetic error. Claude also noted that the three listed wait reasons total 25,883, leaving 37 of 25,920 candles outside those categories.
- **Gemini:** emphasized candidate/baseline fold, timestamp and warm-up parity; proposed MAE/MFE, cost-sensitivity and block-bootstrap checks.
- **GPT:** emphasized event-to-setup deduplication, separate gate counters, and pivot occurrence-versus-confirmation timestamps.

## Normalization notes

Claude noted that the required review template was not included in the material it received. Its findings were mapped into the repository's existing schema. Claude and Gemini did not provide confidence scores; `0.0` is a schema placeholder only, not an inferred confidence rating. GPT's source review marked control integrity `not_assessed`; Claude and Gemini marked it `intact` based on packet declarations, not independent implementation verification.

## Decision boundary

- No majority vote or reviewer winner is calculated.
- The deterministic SILENT EDGE engine remains authoritative.
- No strategy definition, risk control, or execution behavior is changed.
- No merge or deployment is authorized.
- Next research priority: reconcile the trade ledger and event counts; verify fold/timestamp parity and causality; complete split 4H gate diagnostics; only then design a pre-registered, isolated follow-up experiment.


## Post-review correction — historical holdout exposure

A separate focused-strategy workflow (run `48896514480`) evaluated the 30 daily folds from **2026-11-11 through 2026-12-10**. Those dates exactly match the 30-day block later described in the sequential comparison as the reserved final holdout. Therefore, that block has already been exposed to strategy evaluation and **must not be treated as an untouched final validation set**. Its prior results are quarantined from further selection, and future final validation requires a new forward paper-only period or a separately verified historical block that has not been inspected.

The research-only branch `holdout-protection-research` now excludes that exposed block and the preceding one-day embargo before focused-strategy, pilot, and signal-gate analysis. The branch does not change production strategy definitions, risk settings, deployment, or merge state.
