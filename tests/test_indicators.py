from silent_edge_ai.indicators import bollinger_bands, ema, rsi


def test_ema_seed_and_length():
    result = ema([1, 2, 3, 4, 5], 3)
    assert result[:2] == [None, None]
    assert result[2] == 2
    assert len(result) == 5


def test_rsi_rising_series():
    result = rsi(list(range(20)), 14)
    assert result[13] is None
    assert result[-1] == 100.0


def test_bollinger_bands_middle():
    result = bollinger_bands([1, 2, 3, 4], period=3)
    assert result[1] is None
    assert result[2] is not None
    assert result[2][1] == 2
