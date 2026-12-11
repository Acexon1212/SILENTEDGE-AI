# SILENT EDGE AI market-data coverage

## Dashboard instrument coverage

| Instruments | Provider | Feed mode | Status |
|---|---|---|---|
| BTC/USD, ETH/USD, SOL/USD | Kraken public OHLC | REST polling; closed 5m candle triggers refreshed 5m/15m/1h/4h history | Integrated; live history smoke test required |
| BTC/USDT, ETH/USDT, SOL/USDT | OKX public spot trades + REST history | WebSocket trades with confirmed REST candle bootstrap | Live WebSocket smoke test passed |
| EUR/USD, GBP/USD, USD/JPY, XAU/USD, XAG/USD | SiftingIO | Authenticated WebSocket quotes plus REST candle history | Live observation workflow passed |

## Provider distinctions and limitations

- Kraken USD crypto pairs use Kraken public OHLC REST, not a WebSocket. The analyzer polls the 5m interval and refreshes all four closed-candle timeframes when a new 5m candle appears. It is not a tick-by-tick quote feed.
- OKX USDT pairs use public spot trade WebSocket events and confirmed REST history candles.
- FX/metals use SiftingIO quote midpoint updates. The provider stream does not supply consolidated traded volume; volume-based conditions remain unavailable for these instruments.
- USD and USDT crypto pairs are separate markets and are never treated as interchangeable.
- All signal calculations use closed candles. The forming Kraken candle is excluded by the public-data adapter.
- No private exchange credentials, account access, or order-placement endpoints are used.
- A passing unit test does not prove provider uptime. The provider smoke workflows separately verify public feed availability.

## Remaining operational requirements

The combined dashboard code is not proof of a deployed service. It still requires a persistent host, server-side SiftingIO key, dashboard credentials, HTTPS, and live runtime verification for each provider.
