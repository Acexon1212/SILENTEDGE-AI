# SILENT EDGE AI — Architecture

## Purpose
A research and paper-trading platform for multi-market analysis. The initial release is deliberately non-executing: it does not connect to brokers, submit live orders, or store trading credentials.

## Design principles
- Deterministic calculations for indicators, risk checks, and simulated order validation.
- AI may explain results and propose experiments; it must not silently alter production rules.
- Missing, stale, malformed, or conflicting data must lead to WAIT rather than a forced signal.
- Every strategy change must be tested against historical and out-of-sample data before adoption.
- Never describe simulated results as live performance or evidence of future profit.

## Initial package layout
- config.py: paper-mode and risk configuration.
- models.py: validated market candles and analysis data structures.
- indicators.py: deterministic technical indicators.
- risk.py: position sizing and exposure guardrails.
- paper.py: paper-order validation and simulation primitives.

## Planned layers
1. Data adapters: begin with public market data (Kraken for supported crypto pairs); add other providers only after validating coverage, terms, limits, and timestamps.
2. Normalization: common OHLCV format, UTC timestamps, duplicate/out-of-order detection, missing-candle checks.
3. Analysis: trend, momentum, volatility, volume, and market-structure features.
4. Multi-timeframe decision layer: 4H context, 1H confirmation, 15M setup, 5M confirmation. Conflicts or insufficient data produce WAIT.
5. Backtesting: fees, spread, slippage, funding where relevant, no look-ahead bias, walk-forward and out-of-sample evaluation.
6. Paper execution: simulated fills, balances, positions, and an auditable journal.
7. Research assistant: produces explanations and experiment proposals; all proposals require tests and explicit approval.

## Initial risk defaults
- Maximum planned risk per trade: 1% of paper equity.
- Daily drawdown stop: 2% of start-of-day paper equity.
- Maximum concurrent positions: 2.
These are software guardrails for simulation, not guarantees against loss and not a recommendation to trade.

## Safety boundary
Live broker execution, exchange API keys, withdrawal permissions, and real-money order placement are out of scope for this foundation. Any future change to that boundary requires a separate security and risk review.
