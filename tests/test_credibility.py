import pytest

from hedge.intel.credibility import credibility, market_confirms, source_rep
from tests.conftest import make_df


def test_credibility_formula_examples():
    rep = source_rep(prior=0.5, hits=0, misses=0)
    assert rep == pytest.approx(0.5)
    assert credibility(rep, 1, False, False) == pytest.approx(0.225)
    assert credibility(rep, 3, True, False) == pytest.approx(0.175 + 0.15 + 0.25)
    assert source_rep(prior=0.5, hits=5, misses=0) == pytest.approx(0.75)


def test_credibility_capped_at_1():
    assert credibility(1.0, 50, True, True) == pytest.approx(1.0)
    assert credibility(5.0, 50, True, True) == 1.0
    assert credibility(-1.0, 0, False, False) == 0.0


def test_market_confirms_volume_spike():
    vols = [1e6] * 25 + [3e6]
    closes = [100.0] * 26
    assert market_confirms(make_df(closes, volumes=vols), "positif") is True
    assert market_confirms(make_df(closes, volumes=[1e6] * 26), "positif") is False


def test_market_confirms_price_move_in_direction():
    closes = [100.0] * 25 + [112.0]
    df = make_df(closes, highs=[c + 1 for c in closes], lows=[c - 1 for c in closes], volumes=[1e6] * 26)
    assert market_confirms(df, "positif") is True
    assert market_confirms(df, "negatif") is False
    assert market_confirms(None, "positif") is False
