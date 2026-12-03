from hedge.analysis.scanner import score, shortlist
from hedge.models import Asset
from tests.conftest import make_df


def up_df(n=80, vol=1e6, base=100.0):
    closes = [base + i for i in range(n)]
    vols = [vol] * (n - 1) + [vol * 2.5]
    return make_df(closes, highs=[c + 0.5 for c in closes], lows=[c - 1 for c in closes], volumes=vols)


def down_df(n=80, vol=1e6, base=200.0):
    closes = [base - i for i in range(n)]
    return make_df(closes, volumes=[vol] * n)


def test_illiquid_scores_none():
    # nilai transaksi ~Rp100 × 1000 = Rp100 rb/hari, jauh di bawah Rp1 M
    assert score(make_df([100.0] * 80, volumes=[1000] * 80), "IDX") is None


def test_liquidity_threshold_per_market():
    df = make_df([10.0] * 80, volumes=[1_000_000] * 80)  # nilai 10 jt/hari
    assert score(df, "US") is not None  # US$10 jt ≥ US$5 jt
    assert score(df, "IDX") is None  # Rp10 jt < Rp1 M


def test_uptrend_breakout_scores_higher_than_downtrend():
    up = score(up_df(), "US")
    down = score(down_df(), "US")
    assert up is not None and down is not None
    assert up > down
    assert 0 <= down <= 1 and 0 <= up <= 1


def mk(sym, tier, market="US"):
    return Asset(symbol=sym, market=market, tier=tier)


def test_shortlist_caps_10_and_4_per_tier():
    assets = [mk(f"L1{i}", "L1") for i in range(6)] + [mk(f"L2{i}", "L2") for i in range(6)] + \
             [mk(f"L3{i}", "L3") for i in range(6)]
    frames = {a.key: up_df() for a in assets}
    out = shortlist(assets, frames, open_keys=set())
    assert len(out) == 10
    from collections import Counter
    c = Counter(a.tier for a, _ in out)
    assert max(c.values()) <= 4


def test_shortlist_caps_per_market_separately():
    assets = [mk(f"U{i}", "L1") for i in range(3)] + [mk(f"I{i}", "L1", "IDX") for i in range(3)]
    frames = {a.key: up_df(vol=1e9) for a in assets}
    out = shortlist(assets, frames, open_keys=set())
    assert len(out) == 6


def test_shortlist_skips_open_symbols():
    a, b = mk("AAA", "L1"), mk("BBB", "L1")
    sol_crypto = Asset(symbol="SOL", market="CRYPTO", tier="MAJOR")
    sol_us = mk("SOL", "L3")
    frames = {x.key: up_df(vol=1e9) for x in (a, b, sol_crypto, sol_us)}
    out = shortlist([a, b, sol_crypto, sol_us], frames, open_keys={("US", "AAA"), ("CRYPTO", "SOL")})
    keys = {x.key for x, _ in out}
    assert keys == {("US", "BBB"), ("US", "SOL")}


def test_shortlist_skips_missing_frames_and_illiquid():
    a, b = mk("AAA", "L1"), mk("BBB", "L1")
    out = shortlist([a, b], {a.key: up_df()}, open_keys=set())
    assert [x.symbol for x, _ in out] == ["AAA"]
