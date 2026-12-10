import pytest

from silent_edge_ai.indicators import (
    atr,
    average_range,
    macd,
    rate_of_change,
    relative_volume,
    session_vwap,
    stochastic_rsi,
    volume_spikes,
)


def test_macd_has_warmup_and_consistent_histogram():
    line, signal, histogram = macd(list(range(1, 60)))
    assert all(value is None for value in line[:25])
    assert line[25] is not None
    assert signal[32] is None
    assert signal[33] is not None
    assert histogram[33] == pytest.approx(line[33] - signal[33])


def test_macd_rejects_invalid_period_order():
    with pytest.raises(ValueError):
        macd([1, 2, 3], fast_period=26, slow_period=12)


def test_stochastic_rsi_is_bounded_and_has_warmup():
    values = [100 + ((index % 7) * 2) for index in range(100)]
    k, d = stochastic_rsi(values)
    assert all(value is None for value in k[:29])
    assert all(value is None for value in d[:31])
    assert all(0 <= value <= 100 for value in k + d if value is not None)


def test_roc_uses_percentage_and_handles_zero_base():
    result = rate_of_change([0, 2, 3, 4], period=2)
    assert result[:2] == [None, None]
    assert result[2] is None
    assert result[3] == pytest.approx(100)


def test_atr_uses_true_range_and_wilder_smoothing():
    highs = [12, 14, 15, 16]
    lows = [10, 11, 13, 14]
    closes = [11, 13, 14, 15]
    result = atr(highs, lows, closes, period=2)
    assert result[0] is None
    assert result[1] == pytest.approx(2.5)
    assert result[2] == pytest.approx(2.25)
    assert result[3] == pytest.approx(2.125)


def test_average_range_and_relative_volume_exclude_current_bar():
    assert average_range([3, 5, 8], [1, 2, 4], period=2) == [
        None, 2.5, 3.5
    ]
    ratios = relative_volume([10, 20, 30, 60], period=2)
    assert ratios[:2] == [None, None]
    assert ratios[2] == pytest.approx(2)
    assert ratios[3] == pytest.approx(2.4)
    assert volume_spikes([10, 20, 30, 60], period=2, multiplier=2) == [
        None, None, True, True
    ]


def test_volume_zero_baseline_is_unavailable():
    assert relative_volume([0, 0, 10], period=2) == [None, None, None]


def test_session_vwap_resets_only_on_explicit_session_key():
    result = session_vwap(
        highs=[12, 12, 22], lows=[10, 10, 20], closes=[11, 11, 21],
        volumes=[2, 2, 4], session_keys=["a", "a", "b"],
    )
    assert result[0] == pytest.approx(11)
    assert result[1] == pytest.approx(11)
    assert result[2] == pytest.approx(21)


def test_invalid_ohlc_lengths_are_rejected():
    with pytest.raises(ValueError, match="equal lengths"):
        atr([2, 3], [1], [1, 2], period=1)
