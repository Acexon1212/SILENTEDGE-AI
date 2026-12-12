# Frozen BTC/USD manual review kit

Packet ID: `ba9ee44a262b82c126ba59e992189edb2c5b6b0fc954b0fb770a7b6c530fa5da`

This packet contains the historical 90-fold BTC/USD experiment record for the Trend Pullback Continuation retest-removal experiment. It is historical evidence, not live market data. The final 30-day holdout plus one-day embargo remains reserved and is not included.

Give each reviewer only its matching prompt:
- `gpt_prompt.md`
- `claude_prompt.md`
- `gemini_prompt.md`

Save each model's JSON-only answer in the matching `*_review.json` file, preserving the packet ID and required schema. Then run:

```bash
python scripts/manual_multi_ai_review.py compare \
  --packet research/manual_review/review_packet.json \
  --reviews research/manual_review/gpt_review.json research/manual_review/claude_review.json research/manual_review/gemini_review.json \
  --out research/manual_review/result
```

No API calls are made. Do not add live account data, secrets, or credentials. No majority vote, signal generation, strategy changes, risk changes or execution.
