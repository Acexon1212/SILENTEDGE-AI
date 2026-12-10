# SILENT EDGE AI

**Precision. Silence. Execution.**

SILENT EDGE AI is a multi-market research and paper-trading project. Its purpose is to evaluate market conditions systematically, test strategies honestly, and keep risk controls explicit.

## Current status

This repository contains the initial Python foundation:
- validated OHLCV candle model
- EMA, RSI, and Bollinger Bands calculations
- conservative position-sizing helper
- daily drawdown check
- paper-order validation
- starter automated tests

This is a scaffold, not a finished trading system. It currently has no live market-data adapter, complete backtester, AI decision agent, dashboard, or broker connection.

## Safety mode

The foundation is paper-only. It does not submit real orders, connect to a broker, or require exchange API credentials. The default guardrails are:
- maximum planned risk per simulated trade: 1% of paper equity
- daily drawdown threshold: 2%
- maximum concurrent positions: 2

These are code-level simulation limits, not guarantees of safety or profitability.

## Project structure

```
src/silent_edge_ai/
  config.py
  indicators.py
  models.py
  paper.py
  risk.py
tests/
  test_indicators.py
  test_safety.py
ARCHITECTURE.md
pyproject.toml
```

## Setup

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
pytest
```

On Windows, activate the environment with `.venv\\Scripts\\activate`.

## Development rules

1. Missing, stale, or conflicting data must produce WAIT.
2. Never use future candle information in a historical test.
3. Include fees, spread, and slippage in backtests.
4. Separate in-sample development from out-of-sample validation.
5. Strategy changes require tests and explicit review.
6. Do not claim profitability without robust, reproducible evidence.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the planned system design.
