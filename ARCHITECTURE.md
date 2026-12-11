# SILENT EDGE AI — Architecture

## Purpose
A research and paper-trading platform for multi-market analysis. The initial release is deliberately non-executing: it does not connect to brokers, submit live orders, or store trading credentials.

## Design principles
- Deterministic calculations for indicators, risk checks, and simulated order validation.
- AI may explain results and propose experiments; it must not silently alter strategy rules.
- Crypto, forex, metals, and indices have separate instrument and indicator configurations. A strategy must never be transferred between categories without independent validation.
- Missing, stale, malformed, or conflicting data must lead to WAIT rather than a forced signal.
- Every strategy change must be tested against historical and out-of-sample data before adoption.
- Never describe simulated results as live performance or evidence of future profit.

## Initial research instruments
- Crypto: BTC/USD, ETH/USD, SOL/USD.
- Forex: EUR/USD, GBP/USD, USD/JPY.
- Metals: XAU/USD, XAG/USD.
- Indices: US100, US500, US30.

These are research targets, not guaranteed provider symbols or proof of instrument availability. The instrument registry keeps provider-specific spread, contract size, leverage, commission, slippage, and swap/funding assumptions unset until verified. Session models are broad classifications; exact trading calendars must come from the selected data provider or broker.

## Analytical feature specification
- Trend: EMA 20/50/200; MACD (12, 26, 9).
- Momentum: RSI 14; Stochastic RSI; Rate of Change.
- Volatility: Bollinger Bands (20, 2); ATR 14; average range.
- Volume/liquidity: VWAP; relative volume; volume spikes; liquidity sweeps.
- Structure: BOS; CHoCH; Fair Value Gaps; order blocks; displacement candles; support/resistance.

Indicator parameters are research defaults, not entry rules. Each market category has its own immutable profile and must be tuned and validated separately. Some volume-derived features may be unavailable or have different meanings in decentralized/OTC markets; the system must label data limitations rather than fabricate exchange-wide volume.

## Initial package layout
- config.py: paper-mode and risk configuration.
- instruments.py: initial market registry and provider-specific execution metadata.
- indicator_profiles.py: independent feature parameter profiles by market category.
- signals.py: weighted BUY/SELL/WAIT alignment scoring and proposed risk levels; no order execution.
- models.py: validated market candles and analysis data structures.
- market_data.py: read-only public Kraken OHLC adapter.
- indicators.py and analysis.py: deterministic technical indicators and snapshots.
- risk.py: position sizing and exposure guardrails.
- paper.py: paper-order validation and simulation primitives.

## Planned layers
1. Data adapters: Kraken first for supported crypto pairs; add forex, metals, and indices providers only after validating coverage, terms, limits, symbol mapping, and timestamps.
2. Normalization: common OHLCV format, UTC timestamps, duplicate/out-of-order detection, missing-candle checks, and stale-data detection.
3. Analysis: trend, momentum, volatility, volume, liquidity, and market-structure features.
4. Evidence scoring: trend (25), momentum (15), volatility (10), volume/liquidity (10), market structure (20), and multi-timeframe confirmation (20). A 60–69 score is WATCH; 70+ may produce a research BUY/SELL signal only when required evidence and coverage checks pass. The score is an alignment index, not a win probability.
5. Sequential decision layer: 4H/1H establish context; a fresh 15M liquidity sweep defines the setup; 5M displacement must occur after that sweep; a subsequent 5M BOS/CHoCH confirms structure; an active FVG reaction and candle evidence may support the entry. Stale, out-of-order, conflicting, or incomplete events produce WAIT. This is a mechanical OHLCV model, not proof of institutional activity.
6. Evidence scoring: the weighted alignment score is a quality summary, not a probability. Correlated features (trend, MTF and Smart Money) are not independent observations; weights remain provisional until ablation and walk-forward comparisons show incremental out-of-sample value.
7. Risk validation: fallback stop 1.5 ATR; structural stop must be on the correct side and no farther than 3 ATR; TP1 1R and TP2 2R remain research defaults.
8. Backtesting: the existing simulator accepts explicit spread, slippage and commission assumptions, uses next-candle entries and pessimistic stop-first same-candle handling. Walk-forward folds are available; assumptions must be instrument-specific and include funding/swap where relevant before performance is interpreted.
7. Paper execution: simulated fills, balances, positions, and an auditable journal.
8. Research assistant: produces explanations and experiment proposals; all proposals require tests and explicit approval.

## Signal risk levels
A proposed signal uses a structure-based stop when a valid one is supplied; otherwise its initial fallback stop is 1.5 ATR from entry. Structural stops farther than 3 ATR are rejected and force WAIT. TP1 is initially 1R and TP2 2R. These are unvalidated research defaults. Signal generation is separate from execution and never places an order.

## Initial risk defaults
- Maximum planned risk per trade: 1% of paper equity.
- Daily drawdown stop: 2% of start-of-day paper equity.
- Maximum concurrent positions: 2.
These are software guardrails for simulation, not guarantees against loss and not a recommendation to trade.

## Safety boundary
Live broker execution, exchange API keys, withdrawal permissions, and real-money order placement are out of scope for this foundation. Any future change to that boundary requires a separate security and risk review.
