# SILENT EDGE AI

**Precision. Silence. Execution.**

SILENT EDGE AI is a multi-market research and paper-trading project. Its purpose is to evaluate market conditions systematically, test strategies honestly, and keep risk controls explicit.

## Current status

The repository contains an initial Python foundation:
- validated OHLCV candle model and read-only Kraken public OHLC adapter
- EMA, RSI, Bollinger Bands, and candle-to-indicator analysis
- initial research instrument registry for crypto, forex, metals, and indices
- separate indicator parameter profiles for each market category
- conservative position-sizing helper, daily drawdown check, and paper-order validation
- starter automated tests (written; execution/CI verification is still pending)

This is a foundation, not a finished trading system. It does not yet contain a complete indicator suite, all-market data coverage, a complete backtester, AI decision agent, dashboard, or broker connection.

## Initial research instruments

- Crypto: BTC/USD, ETH/USD, SOL/USD
- Forex: EUR/USD, GBP/USD, USD/JPY
- Metals: XAU/USD, XAG/USD
- Indices: US100, US500, US30

These are initial research targets. Provider availability and symbol naming must be verified before data is requested. Crypto, forex, metals, and indices use separate market configurations; a strategy is not automatically shared between categories.

Spreads, contract sizes, leverage, commissions, slippage, swaps/funding, and exact trading hours are provider- or broker-specific. Those values are intentionally unset until verified. The project must not invent them.

## Analytical feature specification

- Trend: EMA 20/50/200; MACD (12, 26, 9)
- Momentum: RSI 14; Stochastic RSI; Rate of Change
- Volatility: Bollinger Bands (20, 2); ATR 14; average range
- Volume/liquidity: VWAP; relative volume; volume spikes; liquidity sweeps
- Structure: BOS; CHoCH; Fair Value Gaps; order blocks; displacement candles; support/resistance

These are research features, not standalone trade instructions. Volume availability and meaning vary across markets and providers.

## Safety mode

The foundation is paper-only. It does not submit real orders, connect to a broker, or require exchange API credentials. Default simulation guardrails:
- maximum planned risk per simulated trade: 1% of paper equity
- daily drawdown threshold: 2%
- maximum concurrent positions: 2

These are code-level simulation limits, not guarantees of safety or profitability.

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
3. Include instrument-specific fees, spread, contract multipliers, and slippage in backtests.
4. Separate in-sample development from out-of-sample validation.
5. Tune and validate strategies independently for each market category.
6. Strategy changes require tests and explicit review.
7. Do not claim profitability without robust, reproducible evidence.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the system design.
