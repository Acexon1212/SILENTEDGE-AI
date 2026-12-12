# Signal Builder (research-only)

The Signal Builder evaluates user-defined conditions against one immutable
closed-candle `MarketAnalysis` snapshot. It is separate from the default
production signal policy and does not place orders or alter the official
BUY/SELL/WAIT result.

## Version 1 configuration

A configuration contains one or more rules. Each rule has a unique `id`,
a display `name`, a `direction` (`BUY` or `SELL`), and a nested condition
`group`.

Groups combine children using:

- `ALL`: every child must match (AND).
- `ANY`: at least one child must match (OR).

A child can be another group, an indicator condition, or a structure-event
condition. Nested groups let a user express combinations such as:
higher-timeframe trend AND (RSI confirmation OR a BOS event).

### Supported indicator fields

`latest_close`, `ema_20`, `ema_50`, `ema_200`, `rsi`,
`macd_histogram`, `roc`, `atr`, `average_range`,
`bollinger_width`, `relative_volume`, `session_vwap`, and `direction`.

Supported timeframes are `4h`, `1h`, `15m`, and `5m`.
Numeric operators are `gt`, `gte`, `lt`, `lte`, `eq`, and `ne`.
An unavailable indicator value never matches a condition.

### Supported structure events

`BOS`, `CHOCH`, `LIQUIDITY_SWEEP`, and `DISPLACEMENT`, each with
`BULLISH` or `BEARISH` direction. Operators are `present` and `absent`.
These are mechanical closed-candle event detections, not proof of institutional
order flow.

## Example

```json
{
  "version": 1,
  "name": "Multi-timeframe continuation",
  "rules": [
    {
      "id": "bullish-continuation",
      "name": "Bullish continuation",
      "direction": "BUY",
      "group": {
        "logic": "ALL",
        "conditions": [
          {"source":"indicator","timeframe":"4h","field":"direction","operator":"eq","value":1},
          {"source":"indicator","timeframe":"1h","field":"direction","operator":"eq","value":1},
          {
            "logic": "ANY",
            "conditions": [
              {"source":"indicator","timeframe":"5m","field":"rsi","operator":"gte","value":50},
              {"source":"structure_event","timeframe":"5m","event":"BOS","direction":"BULLISH","operator":"present"}
            ]
          }
        ]
      }
    },
    {
      "id": "bearish-continuation",
      "name": "Bearish continuation",
      "direction": "SELL",
      "group": {
        "logic": "ALL",
        "conditions": [
          {"source":"indicator","timeframe":"4h","field":"direction","operator":"eq","value":-1},
          {"source":"indicator","timeframe":"1h","field":"direction","operator":"eq","value":-1},
          {
            "logic": "ANY",
            "conditions": [
              {"source":"indicator","timeframe":"5m","field":"rsi","operator":"lte","value":50},
              {"source":"structure_event","timeframe":"5m","event":"BOS","direction":"BEARISH","operator":"present"}
            ]
          }
        ]
      }
    }
  ]
}
```

If matching rules contain both directions, the result is `WAIT` rather than
arbitrarily selecting one side. A matched rule is a research condition only:
it does not generate entry, stop-loss, target prices, or an executable order.
