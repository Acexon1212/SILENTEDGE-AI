from datetime import UTC, datetime, timedelta

from silent_edge_ai.instruments import MarketCategory
from silent_edge_ai.models import Candle
from silent_edge_ai.pipeline import analyze_market
from silent_edge_ai.research_strategies import STRATEGIES, build_focused_setup_builder


def _candles(count=240):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    result = []
    for index in range(count):
        price = 100 + 0.08 * index
        result.append(Candle(
            start + timedelta(minutes=index),
            price, price + 0.6, price - 0.6, price + 0.1, 100 + index,
        ))
    return result


def test_focused_strategies_are_explicit_and_experiment_only():
    assert STRATEGIES == ("trend_continuation", "sweep_reversal", "range_rejection")


def test_strategy_builder_reuses_cached_market_analysis():
    candles = _candles()
    visible = {tf: tuple(candles) for tf in ("4h", "1h", "15m", "5m")}
    decision_time = candles[-1].timestamp + timedelta(minutes=1)
    analysis = analyze_market(
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        candles_by_timeframe=visible,
    )
    analysis_cache = {decision_time: analysis}
    setup_cache = {}
    builder = build_focused_setup_builder(
        "trend_continuation",
        symbol="BTC/USD",
        category=MarketCategory.CRYPTO,
        analysis_cache=analysis_cache,
        setup_cache=setup_cache,
    )
    first = builder(decision_time, visible)
    second = builder(decision_time, visible)
    assert first == second
    assert ("trend_continuation", decision_time) in setup_cache


def test_unknown_focused_strategy_is_rejected():
    import pytest
    with pytest.raises(ValueError, match="Unknown focused strategy"):
        build_focused_setup_builder(
            "not_a_strategy",
            symbol="BTC/USD",
            category=MarketCategory.CRYPTO,
            analysis_cache={},
            setup_cache={},
        )



def test_multi_strategy_causal_builder_emits_candidates_in_one_pass():
    from silent_edge_ai.backtest import BacktestSetup
    from silent_edge_ai.causal import build_causal_setup_groups

    candles = _candles(8)
    calls = []

    def build(decision_time, visible):
        calls.append(decision_time)
        return {
            "trend_continuation": BacktestSetup(decision_time, 1, 99, 104),
            "sweep_reversal": None,
            "range_rejection": BacktestSetup(decision_time, -1, 102, 96),
        }

    groups = build_causal_setup_groups(
        {"1m": tuple(candles)},
        build,
        decision_timeframe="1m",
        decision_start_time=candles[2].timestamp + timedelta(minutes=1),
        max_history_candles=4,
    )
    assert len(calls) == 6
    assert len(groups["trend_continuation"]) == 6
    assert groups["sweep_reversal"] == ()
    assert len(groups["range_rejection"]) == 6
