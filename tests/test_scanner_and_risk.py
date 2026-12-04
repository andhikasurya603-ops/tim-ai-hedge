"""Tes TDD Batch 2: upgrade pemindai (overextended, relative strength, rezim pasar) & pagar risiko portofolio."""
import numpy as np
import pandas as pd
import pytest

from hedge.analysis import scanner
from hedge.backtest import engine
from hedge.config import ROUNDTRIP_FEE_PCT
from hedge.models import Asset, Sizing
from hedge.risk import sizing
from hedge.rules import load_rules


def _df(closes, vol=1e7):
    n = len(closes)
    c = np.array(closes, dtype=float)
    o = np.concatenate([[c[0]], c[:-1]])
    h = np.maximum(o, c) * 1.01
    l = np.minimum(o, c) * 0.99
    idx = pd.bdate_range("2025-01-01", periods=n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": np.full(n, vol)}, index=idx)


def test_overextended_asset_gets_penalized_in_scanner():
    # Aset sehat naik perlahan vs aset melonjak ekstrem +40% di 2 hari terakhir (> 2.5 ATR dari EMA20)
    steady = _df([100 + i * 0.5 for i in range(60)])
    spike = _df([100 + i * 0.5 for i in range(58)] + [155.0, 175.0])
    s_steady = scanner.score(steady, "IDX", load_rules())
    s_spike = scanner.score(spike, "IDX", load_rules())
    assert s_steady is not None and s_spike is not None
    assert s_steady > s_spike


def test_relative_strength_boosts_outperformer_vs_benchmark():
    bench = _df([100 + i * 0.5 for i in range(60)])
    outperf = _df([100 + i * 0.9 for i in range(60)])
    lagging = _df([100 + i * 0.2 for i in range(60)])
    s_out = scanner.score(outperf, "IDX", load_rules(), benchmark=bench)
    s_lag = scanner.score(lagging, "IDX", load_rules(), benchmark=bench)
    assert s_out is not None and s_lag is not None
    assert s_out > s_lag


def test_bear_regime_tightens_shortlist_cap_and_filters_below_ema20():
    bear_bench = _df([200 - i * 1.5 for i in range(60)])
    assert scanner.market_regime(bear_bench) == "bear"
    bull_bench = _df([100 + i * 1.5 for i in range(60)])
    assert scanner.market_regime(bull_bench) == "bull"

    assets = [Asset(f"A{i}", "IDX", "L1") for i in range(8)]
    frames = {a.key: _df([100 + j * 0.5 for j in range(60)]) for a in assets}
    # A7 di bawah EMA20: harus dibuang saat rezim bear
    frames[assets[-1].key] = _df([100 + j * 0.5 for j in range(55)] + [120, 115, 110, 105, 100])
    short = scanner.shortlist(assets, frames, set(), benchmarks={"IDX": bear_bench})
    assert len(short) <= scanner.BEAR_MAX_PER_MARKET
    assert "A7" not in {a.symbol for a, _ in short}


def test_drawdown_brake_halves_risk():
    assert sizing.drawdown_scale(10_000_000, 10_000_000) == 1.0
    assert sizing.drawdown_scale(9_200_000, 10_000_000) == 1.0
    assert sizing.drawdown_scale(8_900_000, 10_000_000) == 0.5
    normal = sizing.size_position(10_000_000, "US", "L1", 8, 100, 90, 16000)
    braked = sizing.size_position(10_000_000, "US", "L1", 8, 100, 90, 16000, risk_scale=0.5)
    assert braked.risk_pct == pytest.approx(normal.risk_pct * 0.5)
    assert braked.units == pytest.approx(normal.units * 0.5)


def test_total_risk_cap_trims_and_blocks_excess_risk():
    capital = 10_000_000.0
    # Sudah ada risiko terbuka 7% (Rp700.000), batas total 8% (Rp800.000) -> sisa 1% (Rp100.000)
    existing = sizing.open_risk_idr([
        {"entry_price": 1000, "stop_current": 900, "qty_open": 7000, "fx_at_entry": 1.0},
    ])
    assert existing == pytest.approx(700_000.0)
    s1 = Sizing(risk_pct=0.02, units=2000, lots=20, value=2_000_000, flag=None)
    s2 = Sizing(risk_pct=0.02, units=2000, lots=20, value=2_000_000, flag=None)
    out = sizing.apply_total_risk_cap([s1, s2], capital, existing)
    assert out[0].flag == "dipangkas_batas_risiko"
    assert out[0].lots == 10 and out[0].units == 1000
    assert out[1].flag == "batas_risiko_total"
    assert out[1].units == 0 and out[1].value == 0


def test_realized_r_deducts_roundtrip_fee():
    gross = engine.realized_r(entry=100, sl=90, tp1_hit=False, tp1=110, exit_price=120)
    net = engine.realized_r(entry=100, sl=90, tp1_hit=False, tp1=110, exit_price=120,
                            fee_pct=ROUNDTRIP_FEE_PCT["IDX"])
    assert gross == pytest.approx(2.0)
    # 0.4% dari entry 100 = 0.4 -> dibagi risk 10 = 0.04R
    assert net == pytest.approx(2.0 - 0.04)
