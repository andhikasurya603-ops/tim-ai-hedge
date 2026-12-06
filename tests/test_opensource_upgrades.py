"""Tes integrasi & sinkronisasi seluruh paket open source yang dipasang ke tim-ai-hedge."""
from __future__ import annotations

from datetime import date

import httpx
import numpy as np
import pandas as pd
import pytest

from hedge.analysis import basis, fundamentals, indicators, meta_filter, portfolio_risk, scanner, screener
from hedge.audit import track_record
from hedge.backtest.engine import BacktestResult, Trade, run_backtest
from hedge.backtest.optimizer import suggest_best_proposal
from hedge.data import calendars, relay
from hedge.intel import normalize, rotation
from hedge.models import Asset, Levels
from hedge.report.chart import render_candlestick
from hedge.rules import load_rules


def _mk_ohlcv(n: int = 120, seed: int = 42, drift: float = 0.002) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100.0 * np.exp(np.cumsum(rng.normal(drift, 0.015, n)))
    open_ = np.concatenate([[100.0], close[:-1]])
    high = np.maximum(open_, close) * 1.012
    low = np.minimum(open_, close) * 0.988
    vol = rng.uniform(1e6, 3e6, n)
    idx = pd.bdate_range("2025-01-01", periods=n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": vol}, index=idx)


def test_calendars_xidx_and_xnys_trading_days():
    assert calendars.add_trading_days(date(2026, 12, 3), 10, market="IDX") == date(2026, 12, 17)
    assert calendars.add_trading_days(date(2026, 12, 3), 10, market="US") == date(2026, 12, 17)
    assert calendars.is_trading_day(date(2026, 12, 6), market="IDX") is False  # Minggu
    assert calendars.is_trading_day(date(2026, 12, 6), market="CRYPTO") is True


def test_relay_retries_transient_timeout_with_tenacity():
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("timeout sementara")
        return httpx.Response(200, json={"ok": True})

    c = httpx.Client(transport=httpx.MockTransport(handler))
    res = relay.get_json("https://www.idx.id/test.json", client=c)
    assert res == {"ok": True} and calls["n"] == 2


def test_rapidfuzz_catches_reordered_news_titles():
    assert normalize._seq_similar(
        "bank central asia cetak laba rekor kuartal tiga",
        "laba rekor kuartal tiga dicetak bank central asia",
        0.74,
    )


def test_statement_scores_piotroski_altman_and_pead():
    cols = pd.to_datetime(["2026-12-31", "2025-12-31"])
    inc = pd.DataFrame({
        cols[0]: [1000.0, 450.0, 220.0, 150.0],
        cols[1]: [800.0, 320.0, 150.0, 100.0],
    }, index=["Total Revenue", "Gross Profit", "EBIT", "Net Income"])
    bal = pd.DataFrame({
        cols[0]: [2000.0, 800.0, 300.0, 150.0, 500.0, 600.0, 1500.0, 100.0],
        cols[1]: [1900.0, 650.0, 320.0, 200.0, 550.0, 480.0, 1350.0, 100.0],
    }, index=[
        "Total Assets", "Current Assets", "Current Liabilities",
        "Long Term Debt", "Total Liabilities Net Minority Interest",
        "Retained Earnings", "Stockholders Equity", "Ordinary Shares Number",
    ])
    cf = pd.DataFrame({cols[0]: [210.0], cols[1]: [140.0]}, index=["Operating Cash Flow"])

    qcols = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
    q_inc = pd.DataFrame({
        qcols[0]: [300.0, 50.0],
        qcols[1]: [250.0, 40.0],
        qcols[2]: [240.0, 38.0],
        qcols[3]: [230.0, 35.0],
        qcols[4]: [220.0, 32.0],
    }, index=["Total Revenue", "Net Income"])

    sc = fundamentals.statement_scores(inc, bal, cf, quarterly_inc=q_inc, mcap=2500.0, sector="Technology")
    assert sc["piotroski_f"] >= 7
    assert sc["altman_z"] > 2.5
    assert sc["kualitas_akrual"] > 0
    assert sc["pead_kuat"] is True

    # Bank dilewati dari Altman Z
    sc_bank = fundamentals.statement_scores(inc, bal, cf, sector="Financial Services")
    assert "altman_z" not in sc_bank
    assert basis.fundamental_ok({"sektor": "Technology", "roe": 0.18, "per": 15.0, "piotroski_f": 2}) is False


def test_advanced_indicators_smc_ta_volume_profile_and_clenow():
    df = _mk_ohlcv(120, seed=3, drift=0.004)
    smc_s = indicators.smc_signals(df)
    assert set(smc_s) == {"near_bull_ob", "near_bull_fvg", "bos_bull", "ob_low", "ob_high"}
    assert isinstance(indicators.squeeze_on(df), bool)
    assert isinstance(indicators.supertrend_bull(df), bool)
    assert isinstance(indicators.obv_rising(df), bool)
    vp = indicators.volume_profile(df)
    assert vp["poc"] is not None and vp["val"] <= vp["poc"] <= vp["vah"]
    assert indicators.clenow_momentum(df["close"]) > 0


def test_scanner_hmm_regime_breadth_and_rrg_rotation():
    df_bench = _mk_ohlcv(150, seed=9, drift=0.003)
    reg = scanner.hmm_regime(df_bench)
    assert reg in {"bull_tenang", "sideways_choppy", "bear_volatil", "netral"}

    frames = {("IDX", "AAA"): _mk_ohlcv(60, seed=1, drift=0.005), ("IDX", "BBB"): _mk_ohlcv(60, seed=2, drift=-0.005)}
    br = scanner.market_breadth(frames, "IDX")
    assert br["n"] == 2.0 and 0.0 <= br["di_atas_ema20_pct"] <= 100.0

    idx = pd.bdate_range("2026-01-01", periods=30)
    bench = pd.Series(100.0, index=idx)
    a = pd.Series([100.0 * (1.01 ** i) for i in range(30)], index=idx)
    b = pd.Series([100.0 * (0.99 ** i) for i in range(30)], index=idx)
    rows = rotation.rank({"BENCH": bench, "A": a, "B": b}, "BENCH", {"A": "Lead", "B": "Lag"})
    assert rows[0].quadrant in {"Leading", "Improving"}
    assert rows[-1].quadrant in {"Lagging", "Weakening"}


def test_meta_filter_trains_and_predicts_win_prob():
    frames = {("US", f"S{i}"): _mk_ohlcv(140, seed=i + 10, drift=0.002 if i % 2 == 0 else -0.001) for i in range(12)}
    model = meta_filter.fit_from_frames(frames, market="US", max_assets=12, step=5)
    assert model is not None and model.n_samples >= meta_filter.MIN_TRAIN_SAMPLES
    prob = meta_filter.predict_win_prob(model, {"rsi14": 58.0, "adx14": 26.0, "clv": 0.8, "vol_ratio": 2.0})
    assert prob is not None and 0.0 <= prob <= 1.0


def test_portfolio_risk_hrp_handles_normal_and_identical_series():
    rng = np.random.default_rng(7)
    r1 = pd.Series(rng.normal(0.001, 0.015, 40))
    r2 = pd.Series(rng.normal(0.001, 0.02, 40))
    res = portfolio_risk.analyze_portfolio_risk({"A (IDX)": r1, "B (US)": r2}, {"A (IDX)": 0.5, "B (US)": 0.5})
    assert res["volatilitas_tahunan_pct"] > 0
    assert res["rasio_diversifikasi"] >= 1.0
    assert sum(res["bobot_hrp_pct"].values()) == pytest.approx(100.0, abs=0.5)

    # Identik / singular aman tanpa crash
    res_id = portfolio_risk.analyze_portfolio_risk({"A (IDX)": r1, "B (IDX)": r1}, {"A (IDX)": 0.5, "B (IDX)": 0.5})
    assert "bobot_hrp_pct" in res_id


def test_track_record_empyrical_and_chart_render():
    snaps = [{"date": f"2026-11-{d:02d}", "sim_equity": 10_000_000 + d * 80_000 + (d % 3) * 50_000} for d in range(1, 15)]
    qm = track_record.equity_risk_metrics(snaps)
    assert "sharpe" in qm and "sortino" in qm

    df = _mk_ohlcv(75, seed=5)
    lv = Levels(entry_low=100.0, entry_high=102.0, sl=96.0, tp1=107.0, tp2=116.0, rr=3.0, atr=2.5)
    png = render_candlestick("BBCA", "IDX", df, levels=lv, style="swing")
    assert png is not None and png.startswith(b"\x89PNG")


def test_optuna_optimizer_runs_safely():
    assets = [Asset(f"U{i}", "US", "L1") for i in range(4)]
    frames = {a.symbol: _mk_ohlcv(700, seed=i + 20, drift=0.0015) for i, a in enumerate(assets)}
    r = load_rules()
    cur = run_backtest(r, ["US"], months=6, universe_sample=4, assets={"US": assets},
                       fetch=lambda a, days=800: frames.get(a.symbol))
    if cur.n_trades > 0:
        prop = suggest_best_proposal(r, cur, markets=["US"], n_trials=3, assets={"US": assets},
                                     fetch=lambda a, days=800: frames.get(a.symbol), months=6, universe_sample=4)
        assert prop is None or prop["avg_r"] > cur.avg_r
    else:
        assert suggest_best_proposal(r, BacktestResult(n_trades=0)) is None
