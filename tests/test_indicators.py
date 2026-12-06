import pytest

from hedge.analysis.indicators import (
    adx,
    atr,
    atr_contraction,
    clv,
    cmf,
    ema,
    higher_low,
    liquidity_sweep,
    resistance,
    rolling_vwap,
    rs_new_high,
    rsi,
    support,
    volume_ratio,
)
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


def test_adx_strong_trend_higher_than_chop():
    trend_df = make_df([100 + i * 2.0 for i in range(50)])
    chop_df = make_df([100 + (3 if i % 2 == 0 else -3) for i in range(50)])
    assert adx(trend_df) > adx(chop_df)
    assert adx(trend_df) > 25.0


def test_rolling_vwap_weights_high_volume_bars():
    closes = [100.0] * 19 + [120.0]
    vols = [100.0] * 19 + [1900.0]
    df = make_df(closes, highs=closes, lows=closes, volumes=vols)
    v = float(rolling_vwap(df, 20).iloc[-1])
    assert v == pytest.approx(110.0)


def test_clv_near_high_vs_near_low():
    df_top = make_df([109.0], highs=[110.0], lows=[100.0])
    df_bot = make_df([101.0], highs=[110.0], lows=[100.0])
    assert clv(df_top) == pytest.approx(0.9)
    assert clv(df_bot) == pytest.approx(0.1)


def test_cmf_positive_on_accumulation():
    closes = [109.0] * 25
    df = make_df(closes, highs=[110.0] * 25, lows=[100.0] * 25, volumes=[1000.0] * 25)
    assert cmf(df, 20) > 0.7


def test_atr_contraction_detects_squeeze():
    # 20 bar awal bergejolak lebar, 6 bar terakhir menyempit ketat
    highs = [110.0] * 20 + [101.0] * 6
    lows = [90.0] * 20 + [99.0] * 6
    closes = [100.0] * 26
    df = make_df(closes, highs=highs, lows=lows)
    assert atr_contraction(df) < 0.7


def test_higher_low_and_liquidity_sweep():
    lows = [90.0] * 10 + [95.0] * 10
    closes = [95.0] * 10 + [100.0] * 10
    df = make_df(closes, highs=[c + 2 for c in closes], lows=lows)
    assert higher_low(df, window=10) is True

    # Liquidity sweep: bar terakhir menembus low 10 bar sebelumnya (95), tapi ditutup di atas 95 dekat high
    lows_sw = [96.0] * 10 + [94.0]
    closes_sw = [98.0] * 10 + [100.0]
    highs_sw = [100.0] * 10 + [101.0]
    df_sw = make_df(closes_sw, highs=highs_sw, lows=lows_sw)
    assert liquidity_sweep(df_sw, lookback=10) is True


def test_rs_new_high_detects_outperformance():
    bench = make_df([100 + i * 0.2 for i in range(70)])
    asset = make_df([100 + i * 1.0 for i in range(70)])
    lag = make_df([100 + i * 0.05 for i in range(70)])
    assert rs_new_high(asset, bench, lookback=60) is True
    assert rs_new_high(lag, bench, lookback=60) is False
