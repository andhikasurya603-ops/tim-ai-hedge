import inspect

import pytest

from hedge.analysis.indicators import atr
from hedge.config import SL_ATR_MULT
from hedge.risk.levels import compute_levels, idx_tick, round_price
from tests.conftest import make_df


def test_idx_tick_bands():
    assert idx_tick(150) == 1
    assert idx_tick(250) == 2
    assert idx_tick(1500) == 5
    assert idx_tick(3000) == 10
    assert idx_tick(9500) == 25


def test_round_idx_down():
    assert round_price(9512, "IDX") == 9500


def test_round_us_and_crypto():
    assert round_price(12.3456, "US") == 12.35
    assert round_price(0.000123456789, "CRYPTO") == pytest.approx(0.000123457)


def flat_df(n=80, close=100.0, half_range=5.0):
    return make_df([close] * n, highs=[close + half_range] * n, lows=[close - half_range] * n)


def test_levels_rejects_low_rr():
    # resistance 105 cuma ~0.4R di atas → tolak
    assert compute_levels(flat_df(), "US", "L1", "swing") is None


def df_with_resistance(target_rr, style="harian", n=80):
    """Flat close 100, satu hari lonjakan high di dalam lookback supaya rr ≈ target."""
    mult = SL_ATR_MULT[style]
    res = 130.0
    for _ in range(50):
        highs = [105.0] * n
        highs[-5] = res
        df = make_df([100.0] * n, highs=highs, lows=[95.0] * n)
        a = atr(df)
        mid = 100 - 0.125 * a
        res = mid + target_rr * mult * a
    return df


def test_levels_micin_needs_3r():
    df = df_with_resistance(2.5)
    assert compute_levels(df, "US", "MICIN", "harian") is None
    lv = compute_levels(df, "US", "L1", "harian")
    assert lv is not None
    assert lv.rr == pytest.approx(2.5, abs=0.05)


def test_levels_at_new_high_uses_3r():
    closes = [100 + i for i in range(80)]
    df = make_df(closes)
    lv = compute_levels(df, "US", "L1", "swing")
    assert lv is not None
    r = lv.entry_mid - lv.sl
    assert lv.tp2 == pytest.approx(lv.entry_mid + 3 * r, abs=0.02)
    assert lv.tp1 == pytest.approx(lv.entry_mid + r, abs=0.02)
    assert lv.rr == pytest.approx(3.0, abs=0.01)


def test_no_price_field_from_outside():
    # `rules` (Fase 4) hanya membawa pengali ATR dan rasio minimal, bukan harga.
    assert list(inspect.signature(compute_levels).parameters) == ["df", "market", "tier", "style", "rules"]


def test_cheap_idx_stock_rounding_never_zero_risk():
    n = 80
    df = make_df([50.0] * n, highs=[50.2] * n, lows=[49.8] * n)
    lv = compute_levels(df, "IDX", "L3", "harian")
    assert lv is None or (lv.sl < lv.entry_low and lv.entry_mid - lv.sl > 0)


def test_idx_levels_on_tick_grid():
    closes = [9000 + 10 * i for i in range(80)]
    df = make_df(closes, highs=[c + 5 for c in closes], lows=[c - 50 for c in closes])
    lv = compute_levels(df, "IDX", "L1", "swing")
    assert lv is not None
    for p in (lv.entry_low, lv.entry_high, lv.sl, lv.tp1, lv.tp2):
        assert p % idx_tick(p) == 0
