# SILENT EDGE AI market-data coverage

## Verified live data

| Instruments | Provider | Status |
|---|---|---|
| BTC/USDT, ETH/USDT, SOL/USDT | OKX public spot trades | Live smoke test passed |
| BTC/USD, ETH/USD, SOL/USD | Kraken public OHLC | REST history/current closed candles only; not live WebSocket |

## Free alternative provider under validation

BiQuote is being evaluated as a no-key source for FX, metals and index CFDs. Its public API documents REST quotes, OHLC candles and a SignalR live stream. The feed is sourced from MT5/broker quotes and is indicative, not an exchange-authoritative price.

Initial integration:
- biquote_market_data.py provides read-only latest quote, active-symbol discovery and OHLC retrieval.
- Canonical FX/metals mapping: EUR/USD, GBP/USD, USD/JPY, XAU/USD and XAG/USD.
- Index aliases are not enabled by assumption. The live symbol catalogue must confirm exact US100/US500/US30 instruments before mapping them.
- OHLC bars are a rolling window, not a deep historical archive: documented limits include 288 M5, 192 M15, 168 H1 and 180 H4 bars.
- FX/CFD volume is zero, not exchange-traded volume. tickVolume is retained separately and must not be treated as traded volume.
- The provider quote timestamp, source, spread, market state and staleness fields are preserved.
- Live WebSocket/SignalR streaming has not yet been integrated; the first workflow validates REST availability and data quality.

## Twelve Data fallback

Twelve Data remains an optional candidate for EUR/USD, GBP/USD, USD/JPY, XAU/USD and XAG/USD. Its public price WebSocket adapter is credential-gated and not live-verified until a real key is configured and symbols receive successful subscription acknowledgements and updates.

Important distinctions:
- Twelve Data requires an API key.
- Full WebSocket access is listed for Pro (individual) and Venture (business) plans; Basic/Grow testing is limited to trial symbols and up to eight subscriptions.
- A price event is not a trade print. The adapter assigns zero trade volume; volume-based signals must remain unavailable/neutral unless a true volume source is separately verified.

## Index coverage

US100, US500 and US30 are not mapped to ETF proxies or similarly named CFDs. A direct provider symbol, contract specification, session calendar and data terms must be verified before enabling them.

## Data integrity and safety

Every provider/instrument pair keeps its own price history. USD and USDT crypto pairs remain distinct. Missing intervals are reported, not fabricated. Intrabar updates may update provisional chart candles; confirmed analysis must use closed candles only. No broker credentials or order-placement APIs are used.

Validation note: adapter unit tests are maintained separately from provider uptime checks; a green unit suite does not imply live-feed availability.
