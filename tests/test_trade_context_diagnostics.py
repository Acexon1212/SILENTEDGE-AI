from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from scripts.compare_btcusd_signal_policies import _trade_context_diagnostics


def _candle(timestamp, *, high, low, close):
    return SimpleNamespace(
        timestamp=timestamp, open=close, high=high, low=low, close=close
    )


def test_trade_context_records_closed_snapshot_and_ohlc_excursion():
    signal_time = datetime(2026, 1, 1, tzinfo=UTC)
    entry_time = signal_time + timedelta(minutes=5)
    exit_time = signal_time + timedelta(minutes=10)
    evidence = SimpleNamespace(
        latest_close=100.0, direction=1, ema_20=99.0, ema_50=98.0,
        ema_200=95.0, rsi=58.0, macd_histogram=0.5, roc=1.2,
        atr=1.0, bollinger_width=0.04, relative_volume=1.4,
        session_vwap=99.5,
    )
    event = SimpleNamespace(
        kind="BOS", direction="BULLISH", price=102.0, time=signal_time
    )
    gap = SimpleNamespace(
        direction="BULLISH", lower=100.5, upper=101.0, time=signal_time
    )
    analysis = SimpleNamespace(
        timeframes={name: evidence for name in ("4h", "1h", "15m", "5m")},
        structure_4h=SimpleNamespace(events=(), fair_value_gaps=()),
        structure_1h=SimpleNamespace(events=(), fair_value_gaps=()),
        structure_15m=SimpleNamespace(events=(), fair_value_gaps=()),
        structure_5m=SimpleNamespace(events=(event,), fair_value_gaps=(gap,)),
        signal=SimpleNamespace(
            action=SimpleNamespace(value="BUY"), reasons=("trend aligned",)
        ),
        setup_sequence_status="TREND_PULLBACK_CONFIRMED",
    )
    trade = SimpleNamespace(
        direction=1, signal_time=signal_time, entry_time=entry_time,
        exit_time=exit_time, entry_price=101.0, exit_price=102.0,
        stop_price=99.0, target_price=105.0, quantity=2.0,
        gross_pnl=4.0, costs=0.4, net_pnl=3.6,
        r_multiple=0.9, exit_reason="TARGET",
    )
    candles = (
        _candle(entry_time, high=103.0, low=100.0, close=102.0),
        _candle(exit_time, high=104.0, low=98.5, close=102.0),
    )

    result = _trade_context_diagnostics(
        [trade], candles, {signal_time: analysis}
    )
    record = result["trades"][0]

    assert record["maximum_favourable_excursion_r"] == 1.5
    assert record["maximum_adverse_excursion_r"] == 1.25
    assert record["bars_held"] == 2
    assert record["stop_distance_atr"] == 2.0
    assert record["costs_r_multiple"] == 0.1
    assert record["recent_structure_events"]["5m"][0]["kind"] == "BOS"
    assert result["by_direction"]["BUY"]["trades_with_analysis_context"] == 1


def test_trade_context_survives_when_snapshot_is_missing():
    signal_time = datetime(2026, 1, 1, tzinfo=UTC)
    entry_time = signal_time + timedelta(minutes=5)
    trade = SimpleNamespace(
        direction=-1, signal_time=signal_time, entry_time=entry_time,
        exit_time=entry_time, entry_price=100.0, exit_price=99.0,
        stop_price=102.0, target_price=96.0, quantity=1.0,
        gross_pnl=1.0, costs=0.1, net_pnl=0.9,
        r_multiple=0.45, exit_reason="END_OF_DATA",
    )
    candles = (_candle(entry_time, high=101.0, low=98.0, close=99.0),)

    result = _trade_context_diagnostics([trade], candles, {})

    assert result["trades"][0]["analysis_context_available"] is False
    assert result["trades"][0]["stop_distance_atr"] is None
    assert result["by_direction"]["SELL"]["trades"] == 1
