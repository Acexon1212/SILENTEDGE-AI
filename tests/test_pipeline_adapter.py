from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline_adapter import build_pipeline_setups
from silent_edge_ai.signals import SignalAction


def make_candle(timestamp, price=100.0):
    return Candle(
        timestamp=timestamp,
        open=price,
        high=price + 1,
        low=price - 1,
        close=price,
        volume=100.0,
    )


def aligned_histories():
    decision_start = datetime(2026, 1, 1, 12, tzinfo=UTC)
    return {
        "4h": [make_candle(decision_start - timedelta(hours=4))],
        "1h": [make_candle(decision_start - timedelta(hours=1))],
        "15m": [make_candle(decision_start - timedelta(minutes=15))],
        "5m": [make_candle(decision_start)],
    }


def test_adapter_converts_qualified_pipeline_signal_to_backtest_setup(monkeypatch):
    import silent_edge_ai.pipeline_adapter as adapter

    observed = []

    def fake_analyze_market(**kwargs):
        observed.append(kwargs["candles_by_timeframe"])
        return SimpleNamespace(signal=SimpleNamespace(
            action=SignalAction.BUY,
            stop_loss=95.0,
            take_profit_2=110.0,
        ))

    monkeypatch.setattr(adapter, "analyze_market", fake_analyze_market)
    setups = build_pipeline_setups(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=aligned_histories(),
    )

    assert len(setups) == 1
    assert setups[0].signal_time == datetime(2026, 1, 1, 12, 5, tzinfo=UTC)
    assert setups[0].direction == 1
    assert setups[0].stop_price == 95.0
    assert setups[0].target_price == 110.0
    assert all(len(observed[0][timeframe]) == 1 for timeframe in ("4h", "1h", "15m", "5m"))


def test_adapter_discards_wait_signals(monkeypatch):
    import silent_edge_ai.pipeline_adapter as adapter

    monkeypatch.setattr(
        adapter,
        "analyze_market",
        lambda **kwargs: SimpleNamespace(signal=SimpleNamespace(
            action=SignalAction.WAIT,
            stop_loss=None,
            take_profit_2=None,
        )),
    )
    setups = build_pipeline_setups(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=aligned_histories(),
    )
    assert setups == ()


def test_adapter_rejects_missing_required_timeframe():
    histories = aligned_histories()
    del histories["4h"]
    with pytest.raises(ValueError, match="Missing timeframes"):
        build_pipeline_setups(
            symbol="BTC/USD",
            category=MarketCategory.CRYPTO,
            candles_by_timeframe=histories,
        )



def test_adapter_reuses_cached_analysis_for_repeated_decision(monkeypatch):
    import silent_edge_ai.pipeline_adapter as adapter

    decision_time = datetime(2026, 1, 1, 12, 5, tzinfo=UTC)
    analysis = object()
    analyze_calls = []
    rescore_calls = []

    def fake_build_causal_setups(_datasets, callback, **_kwargs):
        first = callback(decision_time, aligned_histories())
        second = callback(decision_time, aligned_histories())
        return tuple(item for item in (first, second) if item is not None)

    def fake_rescore(value, _config):
        rescore_calls.append(value)
        return SimpleNamespace(signal=SimpleNamespace(
            action=SignalAction.WAIT, stop_loss=None, take_profit_2=None,
        ))

    monkeypatch.setattr(adapter, "build_causal_setups", fake_build_causal_setups)
    monkeypatch.setattr(adapter, "analyze_market", lambda **_kwargs: analyze_calls.append(True) or analysis)
    monkeypatch.setattr(adapter, "rescore_market_analysis", fake_rescore)

    setups = build_pipeline_setups(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=aligned_histories(),
        signal_config=object(),
        analysis_cache={},
    )

    assert setups == ()
    assert len(analyze_calls) == 1
    assert rescore_calls == [analysis, analysis]
