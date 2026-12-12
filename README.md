# SILENT EDGE AI

**Precision. Silence. Execution.**

SILENT EDGE AI is a multi-market research and paper-trading project. Its purpose is to evaluate market conditions systematically, test strategies honestly, and keep risk controls explicit.

## Current status

The repository currently contains:
- A read-only live dashboard covering 11 connected instruments across crypto, forex and metals.
- Provider-specific market-data adapters for Kraken, OKX and SiftingIO, with different quote/volume semantics documented.
- A closed-candle 4h/1h/15m/5m analysis pipeline with EMA, RSI, Bollinger Bands, MACD, Stochastic RSI, ROC, ATR, relative volume and session VWAP.
- Confirmed swing structure research: BOS/CHoCH, liquidity sweeps, fair-value gaps, displacement and support/resistance candidates.
- Deterministic evidence scoring plus explicit timeframe-conflict and missing-evidence diagnostics.
- A deterministic single-instrument backtester with explicit execution-cost assumptions, chronological walk-forward research and an append-only experiment registry.
- A one-call offline research workflow that requires a final holdout cutoff and excludes the sealed holdout from development experiments.
- Automated unit tests and GitHub Actions CI.

This is a foundation, not a finished trading system. No strategy has been established as profitable. The dashboard is read-only; there is no broker account connection or order-execution capability. The backtester does not yet model concurrent multi-instrument portfolio exposure, and the dashboard still requires a verified persistent deployment for continuous operation.

## Initial connected research instruments

- Crypto: BTC/USD, ETH/USD, SOL/USD, BTC/USDT, ETH/USDT, SOL/USDT
- Forex: EUR/USD, GBP/USD, USD/JPY
- Metals: XAU/USD, XAG/USD

Indices such as US100, US500 and US30 are not currently registered or connected to a live data provider. They remain possible future coverage, not supported dashboard instruments.

Spreads, contract sizes, leverage, commissions, slippage, swaps/funding, and exact trading hours are provider- or broker-specific. Those values are intentionally unset until verified. The project must not invent them.

## Analytical feature specification

- Trend: EMA 20/50/200; MACD (12, 26, 9)
- Momentum: RSI 14; Stochastic RSI; Rate of Change
- Volatility: Bollinger Bands (20, 2); ATR 14; average range
- Volume/liquidity: VWAP; relative volume; volume spikes; liquidity sweeps
- Structure: confirmed swings; BOS; CHoCH; liquidity sweeps; Fair Value Gaps; displacement candles; confirmed-swing support/resistance. Order-block detection is not currently implemented.

These are research features, not standalone trade instructions. Volume availability and meaning vary across markets and providers.

## Signal policy

The signal engine combines ten evidence groups using fixed weights: trend 16, momentum 8, volatility 4, volume/liquidity 8, market structure 13, multi-timeframe confirmation 13, session context 9, candlestick confirmation 10, chart-pattern confirmation 9, and smart-money context 10. A score of 60–69 is WATCH only; 70–79 is QUALIFIED; 80–89 STRONG; 90–99 VERY STRONG; and 100 FULL ALIGNMENT. The default minimum for a BUY/SELL research signal is 70/100. Missing evidence does not increase a score, required groups must be present, and minimum data coverage is enforced. The score is an alignment index, not a probability of profit.

The pipeline currently uses 4h for context, 1h for confirmation, 15m for setup, and 5m for confirmation. The smart-money context group combines an observable wick-rejection/relative-volume panic proxy, high-volume small-body absorption proxy near confirmed levels, nearest unbroken confirmed swing as a liquidity-magnet candidate, equal-swing inducement candidates, Asian-range sweep-and-reclaim session traps, displacement body/ATR velocity, four-timeframe directional agreement, and reward-to-risk distance to the nearest confirmed liquidity candidate in the prevailing multi-timeframe direction. The smart-money group is required for a directional signal and remains unavailable unless the evidence aligns and the estimated target offers at least 4R against the provisional 1.5 ATR stop. These are OHLCV proxies: they do not prove that traders were liquidated, identify institutions, or produce a win-probability estimate. The reward/risk figure is a geometric distance estimate using a provisional 1.5 ATR stop, not an execution-aware outcome forecast. It also tags UTC market sessions, tracks the Asian range without future candles, and uses detected 5m candlestick formations and confirmed chart-pattern breakouts as optional directional evidence. The 5m momentum filter treats RSI 50–70 as bullish and 30–50 as bearish; values outside those bands do not count as directional momentum confirmation. The volume/liquidity group compares close with UTC-day anchored VWAP only when relative volume is at least 1.0. The volatility group flags a directional candle only when its body is at least 1.2 times ATR. These thresholds are initial research parameters, not validated universal settings. Session windows are initial UTC conventions and do not yet apply exchange-specific daylight-saving calendars. Session evidence only becomes directional during the London/New York overlap when price has broken the tracked Asian range; this is a research filter, not a guaranteed high-liquidity or profitable period. It derives trend, momentum, volatility, volume/liquidity, structure, and multi-timeframe votes from closed candles. Missing indicator history or absent structure confirmation remains unavailable and forces WAIT where required. A qualified signal may include an indicative entry, stop-loss, TP1 at 1R, and TP2 at 2R. The initial fallback stop distance is 1.5 ATR; a valid structure-based stop may be supplied instead. These are provisional research parameters to be backtested. Signals are informational only: the system does not submit or execute orders.


## Historical backtesting (initial engine)

`silent_edge_ai.backtest` provides a deterministic single-instrument simulator. It accepts timestamped strategy setups (direction, stop, target) and historical candles. A setup can only enter at the next available candle open after its signal timestamp; it cannot fill on the candle that generated the signal. The engine applies caller-supplied full spread in price units, slippage fraction, and per-side commission fraction. These inputs must be explicitly supplied from verified venue data or clearly labeled research assumptions; the engine does not supply defaults for unknown costs.

The initial simulator supports one open position at a time for one instrument, uses a maximum 1% equity risk budget per trade, halts new entries for the UTC date after the configured daily drawdown threshold (default 2%), and records net P&L, costs, R-multiple, win rate, expectancy, profit factor, and peak-to-trough drawdown. If stop and target are both touched in one candle, the stop is assumed first. Stop gaps are filled at the worse opening price. Positions still open at the end of the dataset are closed at the final close with adverse spread/slippage. This is a conservative research approximation, not a broker-grade fill simulator.

The engine does not yet perform multi-instrument portfolio concurrency, walk-forward splitting, or automatically generate setups from the full multi-timeframe pipeline. Strategy signals must be generated causally and passed in with their actual decision timestamps. A historical study is not evidence of profitability until it has enough trades, realistic instrument-specific execution assumptions, and untouched out-of-sample validation.


### Causal multi-timeframe setup generation

`silent_edge_ai.causal.build_causal_setups` advances through the decision timeframe one candle at a time and calls a supplied strategy callback with a read-only history containing only candles whose interval has fully closed by that decision time. Candle timestamps are treated as interval-open timestamps; supported durations are 1m, 5m, 15m, 30m, 1h, 4h, 1d and 1w. A callback-generated setup must use the current decision candle's close timestamp. Pair these setups with `run_backtest` on the decision-timeframe candles; the simulator enters at the candle whose open timestamp is at or after the signal close. This is the causal bridge for connecting the existing 4h/1h/15m/5m analysis pipeline to historical simulation. It does not yet perform parameter optimization or walk-forward validation.


### Pipeline-driven historical setup generation

`build_pipeline_setups()` connects the causal multi-timeframe history builder
to the same `analyze_market()` function used for research signals. At each
5-minute decision close, it evaluates only fully closed 4H, 1H, 15M and 5M
candles. Missing timeframe history or a WAIT signal produces no backtest
setup. Qualified BUY/SELL signals are translated into timestamped setups
using the signal stop and TP2; the backtester then enters no earlier than the
next available candle open.

This adapter does not fetch historical data or supply spread, commission, or
slippage assumptions. Those execution-cost inputs remain explicit
`BacktestConfig` requirements. The backtest is single-instrument and
single-position; TP2 is the selected fixed target in this adapter.

## Walk-forward data partitions

`silent_edge_ai.validation.chronological_walk_forward_splits` creates expanding training windows followed by non-overlapping future test blocks. It never shuffles timestamps and drops an incomplete final test block. This is a partitioning primitive only: it does not tune indicators, train a model, or report strategy performance. Each fold still needs a causally generated setup stream, explicit execution costs and an untouched test evaluation before results can be interpreted.

## Safety mode

The foundation is paper-only. It does not submit real orders, connect to a broker, or require exchange API credentials. Default simulation guardrails:
- maximum planned risk per simulated trade: 1% of paper equity
- daily drawdown threshold: 2%
- maximum concurrent positions: 2

These are code-level simulation limits, not guarantees of safety or profitability.

## BTC/USD historical archive acquisition (phone-friendly)

The first research archive uses the **Bitfinex BTC/USD spot market** through its
public REST candles API. No account, API key, laptop, or large exchange-wide
ZIP download is required. The GitHub Actions runner fetches data in paginated
responses (up to 10,000 candles per request) and uploads the resulting files
as a downloadable workflow artifact.

On a phone, open the repository's **Actions** tab, choose **Build BTCUSD
historical archive**, tap **Run workflow**, keep branch `foundation`, and
choose the UTC date range. The default range starts at 2020-01-01. When the run
finishes, download the artifact named `BTCUSD-Bitfinex-Historical-CSV`.

The artifact contains:

- `BTCUSD_5m.csv`
- `BTCUSD_15m.csv`
- `BTCUSD_1h.csv`
- `BTCUSD_4h.csv`
- `manifest.json`

The 4-hour candles are aggregated from four consecutive UTC 1-hour candles
from the same Bitfinex feed. Incomplete 4-hour groups are omitted. Missing
intervals are not filled with fabricated prices. The manifest records the
provider, market, date range, retrieval time and candle counts.

This is **Bitfinex BTC/USD**, not Kraken BTC/USD. Keep provider identity attached
to every experiment; do not combine it with Kraken candles as if the feeds were
identical. The downloader creates CSVs in the cloud runner, and the artifact
can be retrieved on Android. It does not place orders or connect to a broker.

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


## Kraken historical-data integration (bounded research)

`silent_edge_ai.history.fetch_kraken_multi_timeframe_history()` fetches the
latest closed 4H, 1H, 15M and 5M candles from Kraken's public, read-only OHLC
endpoint for BTC/USD, ETH/USD and SOL/USD. The provider pair mapping is explicit
(BTC/USD to Kraken's XBTUSD, ETH/USD to ETHUSD, and SOL/USD to SOLUSD).
Unsupported instruments are rejected rather than silently mapped to a
different market.

**Important data limit:** Kraken's OHLC endpoint returns at most the latest
720 candles per requested interval. This integration is therefore a recent
history snapshot, not an unlimited historical archive or a source of deep
multi-year backtest data. It excludes the currently forming candle, checks
timestamps and closed-candle boundaries, and fetches timeframes sequentially.
A production research run should record the snapshot time and account for
possible gaps or provider outages.

`run_kraken_research_backtest()` connects that snapshot to the causal
4H/1H/15M/5M signal adapter and the existing single-instrument simulator.
The caller must explicitly provide `BacktestConfig`, including full spread
in price units, slippage fraction and per-side commission fraction. Kraken
OHLC candles do not establish a user's actual trading fees or executable
spread; no cost values are inferred. The result includes the fetched snapshot,
number of generated setups and backtest metrics.

This integration currently covers Kraken crypto pairs only. It does not
provide forex, metals or index data, does not create an unlimited archive,
does not perform portfolio-level simulation, and does not place orders.


## Offline OHLCVT archive importer

`silent_edge_ai.archive.import_ohlcvt_csv()` imports a local Kraken-style OHLCVT
CSV file for one explicitly supplied symbol and timeframe. It accepts headerless
seven-column rows (Unix interval-open time, open, high, low, close, volume,
trade count) and headed CSV files with a timestamp column named `time`,
`timestamp`, `unix`, or `unix_time`. The trade-count field is optional and
is not used in indicator calculations.

The importer validates OHLCV values through the shared `Candle` model,
rejects malformed rows, duplicate timestamps, out-of-order timestamps and
timestamp spacing that is not a whole number of the selected timeframe.
It reports missing intervals rather than fabricating candles, and records a
SHA-256 digest of the original file for reproducibility. Timestamps are Unix
seconds marking candle interval opens and are normalized to UTC in the report.

Example:

```python
from silent_edge_ai.archive import import_ohlcvt_csv

report = import_ohlcvt_csv(
    "data/BTCUSD_5.csv",
    symbol="BTC/USD",
    timeframe="5m",
)
print(report.candle_count, report.gap_count, report.missing_candle_count)
```

This is a local-file importer, not an archive downloader. Users must obtain
historical files from a legitimate data source and retain the original files.
The importer currently handles one CSV file per call; combining multiple
files, detecting overlaps across files, and building a multi-symbol archive
catalog are separate future steps. No missing candles are interpolated, no
provider execution costs are inferred, and imported data is not automatically
treated as verified broker-grade data.


### Multi-file historical archive assembly

`silent_edge_ai.archive_manager.combine_archive_reports()` combines independently
validated archive imports for one symbol and one timeframe. It sorts the source
reports by their first candle, preserves every original candle, rejects
overlapping/duplicate time ranges and mismatched symbols or timeframes, and
recomputes missing-interval counts across file boundaries. It records the
ordered source filenames, source SHA-256 digests, and a deterministic combined
digest derived from those source digests.

Example:

```python
from silent_edge_ai.archive import import_ohlcvt_csv
from silent_edge_ai.archive_manager import combine_archive_reports

parts = [
    import_ohlcvt_csv("data/BTCUSD_5_part1.csv", symbol="BTC/USD", timeframe="5m"),
    import_ohlcvt_csv("data/BTCUSD_5_part2.csv", symbol="BTC/USD", timeframe="5m"),
]
dataset = combine_archive_reports(parts)
print(dataset.candle_count, dataset.gap_count, dataset.missing_candle_count)
```

Files may be supplied in any order, but overlapping ranges are rejected
instead of silently deduplicated. Gaps are reported and never filled. The
combined dataset is an immutable in-memory research input; this stage does not
download data, merge different symbols/timeframes, infer execution costs, or
automatically run a backtest.


### Archive-driven causal backtesting

`silent_edge_ai.archive_backtest.run_archive_research_backtest()` connects the
assembled offline datasets to the existing causal multi-timeframe setup
generator and single-instrument simulator. Supply one assembled dataset for
each required timeframe (4H, 1H, 15M and 5M), all for the same symbol, plus an
explicit `MarketCategory` and `BacktestConfig`.

The adapter rejects missing or extra timeframes, mismatched symbols, and
dataset keys that do not match their declared timeframe. It reruns
`analyze_market()` through the causal adapter so only fully closed candles
are visible at each 5-minute decision. BUY/SELL research signals are passed
to the backtester; WAIT signals are ignored. Entries remain next-candle-open
only. The result retains the imported datasets and their source provenance
alongside the setup count and backtest metrics.

Example:

```python
from silent_edge_ai.archive_backtest import run_archive_research_backtest
from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.instruments import MarketCategory

result = run_archive_research_backtest(
    {
        "4h": btc_4h_dataset,
        "1h": btc_1h_dataset,
        "15m": btc_15m_dataset,
        "5m": btc_5m_dataset,
    },
    category=MarketCategory.CRYPTO,
    config=BacktestConfig(
        initial_equity=1000,
        risk_fraction=0.01,
        spread_price=0.0,  # Replace with verified or explicitly labeled assumptions.
        slippage_fraction=0.0,
        commission_fraction_per_side=0.0,
    ),
)
print(result.setups_count, result.result.expectancy)
```

The zero cost values above are illustrative placeholders only, not a claim
that trading is cost-free. Use verified instrument-specific costs or clearly
label assumptions; do not interpret results produced with incomplete costs as
realistic performance. This adapter is still single-instrument and does not
yet provide automated walk-forward performance reporting or portfolio-level
concurrency.


### Archive-driven walk-forward evaluation

`silent_edge_ai.walk_forward.run_archive_walk_forward()` evaluates the
strategy on successive, non-overlapping future 5-minute test blocks using an
expanding historical window. Each fold's signal generation is causal: the
existing multi-timeframe pipeline sees only candles fully closed by that
decision time. Only setups whose decision closes fall inside the fold's test
window are passed to the simulator.

Supply the same four assembled datasets (4H, 1H, 15M and 5M), the market
category, an explicit execution-cost `BacktestConfig`, an initial 5-minute
training-candle count, and a test-block size. The report provides each fold's
training/test date boundaries, setup count and independent backtest metrics,
plus combined out-of-sample trade count, net P&L, win rate and mean fold
expectancy.

Important interpretation limits:

- Each fold starts again from the configured initial equity. Fold P&L is
  summarized, not compounded into a continuous portfolio equity curve.
- The training partition is currently used as historical indicator context;
  this implementation does not fit a statistical model or optimize strategy
  parameters on training data.
- No fold is produced for an incomplete final test block.
- This remains a single-instrument simulation. It does not yet model
  cross-market portfolio exposure, broker-grade fills, or verified provider
  costs.
- A small number of trades or folds is not sufficient evidence of an edge.
  Evaluate sample size, regime coverage, costs, drawdown and stability before
  drawing conclusions.


### Strategy experiment comparison

`silent_edge_ai.strategy_experiments.run_strategy_experiments()` compares
named `SignalConfig` policy variants using the same archive datasets,
walk-forward folds and explicit backtest cost assumptions. Pass a mapping such
as `{"baseline": None, "alternative": alternative_policy}`; `None` means
the market category's current default signal policy.

Each result includes a SHA-256 fingerprint of the policy configuration,
out-of-sample fold report, combined net P&L, trade count, aggregate win rate,
profit factor, positive-fold count and a sample-status label. The default
sample-review label requires at least 30 trades and 3 folds; these are
minimum review thresholds, not statistical proof or a guarantee of adequate
sample size.

This engine deliberately does not:
- search parameter combinations automatically;
- select or promote a winning strategy;
- change the production signal configuration;
- claim that the highest observed result will persist.

Use it to compare predeclared hypotheses. The one-call workflow below now
requires an explicit final holdout boundary and excludes all candles at or
after that boundary from development walk-forward runs. The holdout is recorded
only as hashes, counts and timestamps; it is not evaluated or exposed to the
variant comparison. Do not inspect it until research choices are frozen.
Account for multiple-comparison bias when many variants are tested. A strong
result still requires broader market-regime coverage, realistic verified
execution costs and independent replication.


### Persistent experiment registry and research dashboard

`silent_edge_ai.experiment_registry.ExperimentRegistry` stores completed
strategy experiment reports in a local SQLite database. Each immutable record
contains the market category, full explicit backtest configuration (including
spread, slippage and commission assumptions), strategy configuration
fingerprints, per-fold and per-trade results, and per-timeframe archive
provenance (source filenames, source hashes, combined hashes, candle counts,
date ranges and reported gaps). A SHA-256 digest is checked whenever a record
is loaded. Duplicate experiment IDs are rejected; records are not silently
overwritten.

Example:

```python
from silent_edge_ai.experiment_registry import ExperimentRegistry

registry = ExperimentRegistry("research/experiments.sqlite3")
saved = registry.save(
    experiment_report,
    datasets_by_timeframe=archive_datasets,
    category=MarketCategory.CRYPTO,
    backtest_config=backtest_config,
)
print(saved.experiment_id, saved.payload_sha256)
```

`silent_edge_ai.research_dashboard.build_experiment_dashboard()` returns
read-only rows for recent experiments, including variant, sample status,
trade count, net P&L, win rate, profit factor, positive folds and maximum
fold drawdown. It intentionally does not rank or promote strategies. An empty
registry produces an empty dashboard; no sample results are fabricated.

The registry is a local research database, not a hosted dashboard or a
multi-user service. Back up the SQLite file and retain the original source
archives. Its digest detects accidental payload changes; it is not a digital
signature or protection against a malicious party who can rewrite both data
and digest. Dataset hashes establish file identity, not data accuracy.


#### Standalone visual research terminal

For a browser-viewable report without a web server or third-party frontend
dependencies, use `silent_edge_ai.dashboard_html.export_experiment_dashboard()`:

```python
from silent_edge_ai.dashboard_html import export_experiment_dashboard
from silent_edge_ai.experiment_registry import ExperimentRegistry

registry = ExperimentRegistry("research/experiments.sqlite3")
html_path = export_experiment_dashboard(
    registry,
    "research/dashboard/index.html",
    limit=100,
)
print(html_path)
```

Open the generated `index.html` file in a browser. The report includes saved
variant counts, trade counts, net P&L, mean variant win rate, a P&L comparison
chart, and searchable/filterable experiment rows. It is self-contained and
works offline after export. It is a snapshot: export it again after saving new
experiments. It does not stream prices, refresh automatically, or execute
trades. The dashboard shows only the most recent saved experiment records
requested by the limit; it does not select a best strategy.


### One-call offline research workflow

`silent_edge_ai.research_workflow.run_archive_experiment_workflow()` connects
the archive importer, multi-file assembler, strategy comparison engine,
SQLite registry and optional HTML dashboard export. Supply one or more local
CSV paths for each of the four required timeframes (4H, 1H, 15M and 5M), a
symbol and market category, explicitly configured backtest costs, named
strategy variants, walk-forward training/test sizes, an
`ExperimentRegistry`, and a timezone-aware `final_holdout_start`. The cutoff
must be aligned to a UTC 4-hour boundary.

The workflow validates and assembles each timeframe, partitions a final
chronological holdout before running any variants, and passes only the
development prefix into walk-forward research. It saves development-data
provenance and a price-free holdout manifest (cutoff, per-timeframe counts,
date ranges and SHA-256 hashes). The holdout remains
`SEALED_NOT_EVALUATED`; this workflow does not reveal or evaluate its candles.
It returns development-only datasets, the experiment report, verified
stored-record object, holdout manifest and dashboard path (when requested).

Example:

```python
from datetime import UTC, datetime

from silent_edge_ai.backtest import BacktestConfig
from silent_edge_ai.experiment_registry import ExperimentRegistry
from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.research_workflow import run_archive_experiment_workflow

registry = ExperimentRegistry("research/experiments.sqlite3")
result = run_archive_experiment_workflow(
    {
        "4h": ["data/BTCUSD_240_part1.csv", "data/BTCUSD_240_part2.csv"],
        "1h": ["data/BTCUSD_60.csv"],
        "15m": ["data/BTCUSD_15.csv"],
        "5m": ["data/BTCUSD_5.csv"],
    },
    symbol="BTC/USD",
    category=MarketCategory.CRYPTO,
    backtest_config=BacktestConfig(
        initial_equity=1000,
        risk_fraction=0.01,
        spread_price=0.0,  # Explicit placeholder; replace with verified costs.
        slippage_fraction=0.0,
        commission_fraction_per_side=0.0,
    ),
    variants={"baseline": None},
    initial_train_size=500,
    test_size=100,
    registry=registry,
    final_holdout_start=datetime(2026, 10, 1, 0, tzinfo=UTC),
    dashboard_path="research/dashboard/index.html",
)
print(result.stored_experiment.experiment_id)
print(result.holdout_manifest["status"])
print(result.dashboard_path)
```

The example's zero costs are placeholders, not realistic execution
assumptions. Replace them with verified costs or clearly documented
assumptions before interpreting performance. All paths must exist locally;
this workflow does not download market data, infer costs, tune strategies,
select a winner, or submit orders. It is a synchronous, single-symbol
research run; portfolio-level multi-instrument simulation and hosted or
automatically refreshing dashboards remain out of scope.


## Read-only 11-market live dashboard

The first live terminal is available at `dashboard/live.html` and is served by
`scripts/serve_siftingio_dashboard.py`. It uses the authenticated SiftingIO
REST bootstrap and WebSocket feed for EUR/USD, GBP/USD, USD/JPY, XAU/USD and
XAG/USD. The browser receives normalized dashboard state from the local server;
the SiftingIO API key remains on the server and is never sent to the browser.

Run it on a machine or cloud container that can maintain an outbound WebSocket
connection:

```bash
python -m pip install -e .
export SIFTINGIO_API_KEY="your-server-side-key"
export SILENT_EDGE_DASHBOARD_HOST="0.0.0.0"
export SILENT_EDGE_DASHBOARD_PORT="8765"
python scripts/serve_siftingio_dashboard.py
```

Open `http://localhost:8765` on that machine, or use the server's protected
network URL. Do not expose the dashboard publicly without HTTPS and access
control: the API key is not exposed to browsers, but the market-analysis
endpoint itself is not an authentication boundary. The default bind address is
127.0.0.1. Remote binding (including the supplied container configuration)
requires `SILENT_EDGE_DASHBOARD_USERNAME` and
`SILENT_EDGE_DASHBOARD_PASSWORD`; the server enforces HTTP Basic authentication.
Use HTTPS at the hosting proxy, keep the service private where possible, and
store all three values as server-side secrets. Never commit them to this repository.

The terminal displays closed 5m/15m/1h/4h candles, the latest quote midpoint,
indicator context, the existing signal engine's scores and reasons, confirmed
BOS/CHoCH/sweep/displacement events, FVGs, candlestick/chart-pattern detections,
and feed health. The live quote is visually separate from the last closed
candle. The SiftingIO FX/metals quote stream does not provide consolidated
traded volume, so volume-dependent evidence remains unavailable rather than
being fabricated. The dashboard is read-only and has no order-placement API.


### Railway container deployment preparation

The repository includes a Railway deployment definition in `railway.json`. It builds the existing Dockerfile, binds the HTTP server to Railway's runtime `PORT`, restarts on failure, and exposes an unauthenticated `/healthz` process-health check. The health route returns no market data and does not bypass authentication for the dashboard or API.

For a deployment, configure these variables in the Railway service settings (never in Git):

- `SIFTINGIO_API_KEY` — SiftingIO server-side key.
- `SILENT_EDGE_DASHBOARD_USERNAME` — a unique dashboard username.
- `SILENT_EDGE_DASHBOARD_PASSWORD` — a strong, unique password.
- `SILENT_EDGE_DASHBOARD_HOST=0.0.0.0` — required for container access.

Railway's Hobby plan currently has a $5/month minimum usage charge; actual usage may exceed that. Its persistent-service model is suitable for a continuously running feed, unlike an idle-sleeping free web service. This config is deployment preparation only: no Railway account has been connected and no service has been deployed.

**Verification status:** all 11 instruments are now included in the unified dashboard code. Kraken BTC/USD, ETH/USD and SOL/USD history has passed a public-feed smoke test with 720 closed candles on each of 5m, 15m, 1h and 4h. OKX public WebSocket connectivity has passed its separate smoke test, and the Python test suite and Ruff checks pass. SiftingIO live-feed verification is tracked separately. These checks do not mean a Railway service has been created or that the dashboard is deployed; deployment still requires a connected Railway account, server-side secrets, a persistent service, HTTPS, and an end-to-end runtime check.
