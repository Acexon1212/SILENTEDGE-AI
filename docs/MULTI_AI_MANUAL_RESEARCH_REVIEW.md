# Manual multi-AI research review

## Purpose

This is an optional, manual review layer for the existing SILENT EDGE AI research engine. It prepares one immutable evidence packet for GPT, Claude and Gemini, accepts their independently completed JSON reviews, and produces a transparent comparison.

It does not call model APIs, require API keys, place orders, create BUY/SELL signals, rank strategies, or modify strategy/risk configuration.

## Fixed scope

The review scope is limited to the three existing strategies:

1. Trend Pullback Continuation
2. Liquidity Sweep Reversal
3. Range Rejection

The packet records the existing controls: 1% maximum equity risk per trade and a 2% daily drawdown limit. Reviewers may flag a possible implementation conflict, but they cannot modify controls. The deterministic strategy engine remains authoritative.

## Workflow

1. Prepare a JSON input containing `symbol`, `as_of`, `evidence`, and optional `source_metadata`.
2. Run `python scripts/manual_multi_ai_review.py prepare --input research/review_input.json --out research/manual_review`.
3. Give each provider its own prompt file: `gpt_prompt.md`, `claude_prompt.md`, or `gemini_prompt.md`. All three prompts embed the exact same packet ID and evidence.
4. Paste each model's JSON-only response into its matching `*_review.json` template. Keep the packet ID unchanged.
5. Compare the responses:
   `python scripts/manual_multi_ai_review.py compare --packet research/manual_review/review_packet.json --reviews research/manual_review/gpt_review.json research/manual_review/claude_review.json research/manual_review/gemini_review.json --out research/manual_review/result`.

The compare step validates reviewer identity, packet identity, allowed assessment values, strategy names, confidence bounds and the absence of unsupported fields. Partial sets are clearly marked. Duplicate reviewers are rejected.

## Interpretation

- There is no majority vote and no weighted consensus score.
- Disagreement is displayed, not hidden.
- Agreement is not proof of correctness or profitability.
- Review confidence is a reviewer-supplied opinion, not a calibrated probability.
- Falsifiable checks should be run against data that was not used to formulate the hypothesis.
- Do not tune against a reserved holdout.
- Any strategy or code change requires a separate hypothesis, tests, cost-aware out-of-sample validation and explicit human approval.

## Data handling

Do not include API keys, passwords, tokens, private keys or account credentials in evidence. The packet builder rejects common secret-like field names. Review packets may still contain commercially sensitive market research; share them only with providers and accounts you trust. Manual mode does not transmit anything itself.

## Example input

```json
{
  "symbol": "BTC/USD",
  "as_of": "2026-12-12T12:00:00Z",
  "source_metadata": {
    "feed": "example-public-feed",
    "closed_candles_only": true,
    "timeframes": ["4h", "1h", "15m", "5m"]
  },
  "evidence": {
    "engine_signal": {
      "action": "WAIT",
      "reason": "higher-timeframe alignment unavailable"
    },
    "backtest_summary": {
      "sample_status": "INSUFFICIENT_SAMPLE",
      "note": "Illustrative only; replace with a real saved report"
    }
  }
}
```
