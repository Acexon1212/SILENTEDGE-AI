# SILENT EDGE AI market-data coverage

## Verified live data

| Instruments | Provider | Status |
|---|---|---|
| BTC/USDT, ETH/USDT, SOL/USDT | OKX public spot trades | Live smoke test passed |
| BTC/USD, ETH/USD, SOL/USD | Kraken public OHLC | REST history/current closed candles only; not live WebSocket |

## Additional provider adapter

Twelve Data is the initial candidate for EUR/USD, GBP/USD, USD/JPY, XAU/USD and XAG/USD. Its public price WebSocket supports mixed symbol subscriptions, price events, and heartbeat messages. This repository now contains a read-only adapter that normalizes these price updates into the common live candle engine.

Important distinctions:
- Twelve Data requires an API key.
- Full WebSocket access is listed for Pro (individual) and Venture (business) plans; Basic/Grow testing is limited to trial symbols and up to eight subscriptions.
- A price event is not a trade print. The adapter assigns zero trade volume; volume-based signals must remain unavailable/neutral unless a true volume source is separately verified.
- The adapter is not live-verified until a real key is configured and each symbol receives a successful subscription acknowledgement and price updates.
- US100, US500 and US30 are deliberately not mapped to ETF proxies or similarly named CFDs. Direct index/contract symbols, session calendars, and provider terms must be verified before enabling them.

## Credentials

Set `TWELVE_DATA_API_KEY` in the deployment environment or GitHub Actions secret store. Never commit the key or place it in source code. The current code does not automatically read secrets or start a stream.

## Data integrity

Every provider/instrument pair keeps its own price history. USD and USDT crypto pairs remain distinct. Missing intervals are reported, not fabricated. Intrabar price updates may update provisional chart candles; confirmed analysis must use closed candles only. No broker credentials or order-placement APIs are used.
