import numpy as np
import pandas as pd
import pytest

from hedge.backtest import engine
from hedge.backtest.engine import BacktestResult, compare_results, day_picks, run_backtest
from hedge.backtest.report import format_backtest
from hedge.models import Asset
from hedge.rules import load_rules

N = 700  # saham butuh minimal 650 candle


def walk(seed: int, n: int = N, drift: float = 0.0015, start: float = 100.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = start * np.exp(np.cumsum(rng.normal(drift, 0.02, n)))
    open_ = np.concatenate([[start], close[:-1]]) * (1 + rng.normal(0, 0.003, n))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.01, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.01, n)))
    vol = rng.uniform(1e6, 3e6, n)
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)


ASSETS = [Asset(f"S{i}", "US", "L1") for i in range(6)]
FRAMES = {a.symbol: walk(i + 1) for i, a in enumerate(ASSETS)}


def run(frames=FRAMES, assets=ASSETS, **kw):
    kw.setdefault("months", 6)
    kw.setdefault("universe_sample", 6)
    return run_backtest(load_rules(), ["US"], assets={"US": assets},
                        fetch=lambda a, days=800: frames.get(a.symbol), **kw)


def test_no_lookahead():
    """Candle sesudah hari t diganti NaN: keputusan hari ≤ t tidak berubah."""
    full = run()
    assert full.decisions, "harus ada keputusan untuk diuji"
    t = full.decisions[len(full.decisions) // 2]["day"]
    cut = {}
    for s, df in FRAMES.items():
        c = df.copy()
        c.loc[c.index > t] = np.nan
        cut[s] = c
    part = run(frames=cut)
    before = [d for d in full.decisions if d["day"] <= t]
    assert [d for d in part.decisions if d["day"] <= t] == before
    # langsung ke fungsi harian juga
    rules = load_rules()
    by_market = {"US": [(a, FRAMES[a.symbol]) for a in ASSETS]}
    by_market_cut = {"US": [(a, cut[a.symbol]) for a in ASSETS]}
    assert day_picks(by_market, t, rules, set()) == day_picks(by_market_cut, t, rules, set())


def test_deterministic_with_seed():
    a, b = run(seed=7, universe_sample=4), run(seed=7, universe_sample=4)
    assert [(t.symbol, t.opened, t.r) for t in a.trades] == [(t.symbol, t.opened, t.r) for t in b.trades]
    assert a.equity_curve == b.equity_curve and a.max_drawdown == b.max_drawdown
    assert a.trades, "data uji harus menghasilkan transaksi"
    assert a.coverage["US"]["sampel"] == 4


def test_compare_rejects_worse_drawdown():
    cur = BacktestResult(avg_r=0.5, max_drawdown=0.10, n_trades=40)
    assert not compare_results(cur, BacktestResult(avg_r=0.8, max_drawdown=0.13, n_trades=40)).better
    assert compare_results(cur, BacktestResult(avg_r=0.8, max_drawdown=0.11, n_trades=40)).better
    assert not compare_results(cur, BacktestResult(avg_r=0.4, max_drawdown=0.05, n_trades=40)).better
    assert not compare_results(cur, BacktestResult(avg_r=0.9, max_drawdown=0.05, n_trades=0)).better


def test_zero_trades_result_handled():
    flat = {a.symbol: walk(i + 1).assign(volume=1.0) for i, a in enumerate(ASSETS)}  # tidak likuid → tanpa kandidat
    res = run(frames=flat)
    assert res.trades == [] and res.n_trades == 0
    assert res.win_rate == 0 and res.avg_r == 0 and res.max_drawdown == 0
    assert res.equity_curve and res.by_market == {}
    text = format_backtest(res)
    assert "belum ada transaksi" in text.lower()


def test_short_history_reported_in_coverage():
    frames = {**FRAMES, "S5": walk(9, n=300)}  # saham < 650 candle
    res = run(frames=frames)
    cov = res.coverage["US"]
    assert cov["cukup_data"] == 5 and cov["kurang_data"] == ["S5"]
    assert "S5" not in {t.symbol for t in res.trades}


def test_realized_r_uses_half_at_tp1():
    """R terealisasi = 0,5 × R di TP1 + 0,5 × R di harga keluar sisa (aturan atribusi Fase 4)."""
    assert engine.realized_r(entry=100, sl=90, tp1_hit=True, tp1=110, exit_price=100) == pytest.approx(0.5)
    assert engine.realized_r(entry=100, sl=90, tp1_hit=False, tp1=110, exit_price=90) == pytest.approx(-1.0)


def test_harian_can_be_excluded_from_backtest():
    """Gaya harian butuh candle per jam: di candle harian TP mustahil, jadi Auditor tidak boleh menilainya."""
    full = run()
    assert any(t.style == "harian" for t in full.trades)  # data sintetis memang memicu breakout
    res = run(exclude_styles=frozenset({"harian"}))
    assert res.trades and all(t.style != "harian" for t in res.trades)
    assert all(d["style"] != "harian" for d in res.decisions)
    assert res.excluded_styles == ["harian"]
    assert "Gaya harian tidak ikut backtest" in format_backtest(res)


def test_backtest_respects_benchmark_without_lookahead():
    spy = walk(99, drift=0.001)
    res = run(benchmarks={"US": spy})
    assert res.n_trades >= 0
    # Cek day_picks langsung menerima benchmarks tanpa lookahead
    rules = load_rules()
    by_market = {"US": [(a, FRAMES[a.symbol]) for a in ASSETS]}
    t = FRAMES["S0"].index[-20]
    cut_spy = spy.copy()
    cut_spy.loc[cut_spy.index > t] = np.nan
    assert day_picks(by_market, t, rules, set(), benchmarks={"US": spy}) == day_picks(
        by_market, t, rules, set(), benchmarks={"US": cut_spy}
    )
