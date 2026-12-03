import pytest

from hedge.analysis.indicators import atr, ema, resistance, rsi, support, volume_ratio
from tests.conftest import make_df


def test_atr_constant_range():
    closes = [100.0] * 40
    df = make_df(closes, highs=[105] * 40, lows=[95] * 40)
    assert atr(df) == pytest.approx(10.0)


def test_rsi_all_up_is_100():
    df = make_df(list(range(1, 41)))
    assert rsi(df["close"]) == pytest.approx(100.0)


def test_rsi_all_down_is_0():
    df = make_df(list(range(40, 0, -1)))
    assert rsi(df["close"]) == pytest.approx(0.0)


def test_volume_ratio_spike():
    df = make_df([10] * 21, volumes=[100] * 20 + [300])
    assert volume_ratio(df) == pytest.approx(3.0)


def test_resistance_none_at_new_high():
    df = make_df(list(range(1, 31)))
    assert resistance(df, 20) is None


def test_resistance_returns_prior_high():
    closes = [50] * 10 + [80] + [60] * 9 + [55]
    highs = [c + 1 for c in closes]
    df = make_df(closes, highs=highs)
    assert resistance(df, 20) == pytest.approx(81.0)


def test_support_lowest_low():
    closes = [50] * 10 + [30] + [60] * 9
    df = make_df(closes)
    assert support(df, 20) == pytest.approx(29.0)


def test_ema_length():
    df = make_df([1.0] * 30)
    assert len(ema(df["close"], 10)) == 30
