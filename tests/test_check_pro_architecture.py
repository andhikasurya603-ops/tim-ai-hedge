"""Tes TDD arsitektur 3-tahap pro trader untuk /cek:
- multi-timeframe (weekly + 52w + overextended + RS) di indicator_summary
- cache makro 4 jam
- smart routing llm (prefer_free untuk Bear, deepseek-v4-pro untuk CIO+Tesis, auto-downgrade)
- total 3 panggilan AI saat cache makro hangat (Analis + Bear independen + CIO/Bull/Tesis)
"""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from hedge.agents import ai_cost, llm, roles, thesis
from hedge.analysis import fundamentals, macro
from hedge.data import prices
from hedge.models import Asset
from hedge.notify import telegram
from hedge.pipeline import check
from hedge.store import db


def _trend_df(n=260, start=100.0, step=0.5):
    idx = pd.bdate_range("2025-01-01", periods=n)
    c = np.array([start + i * step for i in range(n)], dtype=float)
    o = np.concatenate([[start], c[:-1]])
    return pd.DataFrame({
        "open": o, "high": np.maximum(o, c) * 1.01, "low": np.minimum(o, c) * 0.99,
        "close": c, "volume": np.full(n, 1e8),
    }, index=idx)


def test_indicator_summary_includes_weekly_52w_overextended_and_rs():
    df = _trend_df(260, 100.0, 0.5)
    bench = _trend_df(260, 100.0, 0.1)
    s = roles.indicator_summary(Asset("BBCA", "IDX", "L1"), df, benchmark=bench)
    assert s["tren_mingguan"] == "naik"
    assert "jarak_ema20_atr" in s and s["overextended"] is False
    assert s["posisi_52m_pct"]["dari_puncak_pct"] <= 0.0
    assert s["posisi_52m_pct"]["dari_dasar_pct"] > 50.0
    assert s["relatif_indeks_20h_pct"] > 0.0


def test_macro_cache_reuses_within_4h_and_refreshes_after(monkeypatch):
    store = {}
    calls = {"snap": 0, "mv": 0}
    monkeypatch.setattr(macro, "_get_cache", lambda: store.get("macro_cache"))
    monkeypatch.setattr(macro, "_set_cache", lambda v: store.__setitem__("macro_cache", v))

    def snap():
        calls["snap"] += 1
        return {"fx_to_idr": 16000.0}

    def mv(s):
        calls["mv"] += 1
        return roles.MacroView(stance="normal", notes="Tenang")

    t0 = datetime(2026, 12, 4, 2, 0, tzinfo=timezone.utc)
    s1, v1 = macro.cached_macro_view(now=t0, save=True, fetch_snap=snap, ask_mv=mv)
    assert calls == {"snap": 1, "mv": 1} and v1.stance == "normal"

    # 2 jam kemudian: pakai cache, 0 panggilan baru
    s2, v2 = macro.cached_macro_view(now=t0 + timedelta(hours=2), save=True, fetch_snap=snap, ask_mv=mv)
    assert calls == {"snap": 1, "mv": 1} and s2["fx_to_idr"] == 16000.0 and v2.notes == "Tenang"

    # 5 jam kemudian: kedaluwarsa, panggil ulang
    macro.cached_macro_view(now=t0 + timedelta(hours=5), save=True, fetch_snap=snap, ask_mv=mv)
    assert calls == {"snap": 2, "mv": 2}


def test_llm_prefer_free_and_deepseek_model_override(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "ds")
    monkeypatch.setenv("GEMINI_API_KEY", "gm")
    monkeypatch.setenv("GROQ_API_KEY", "gq")
    monkeypatch.setattr(ai_cost, "mode", lambda job: "utama")

    order_normal = [n for n, _ in llm._providers("cek", prefer_free=False)]
    order_free = [n for n, _ in llm._providers("cek", prefer_free=True)]
    assert order_normal == ["deepseek", "gemini", "groq"]
    assert order_free == ["gemini", "groq", "deepseek"]


def test_pro_allowed_steps_down_at_75pct_target(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setattr(ai_cost, "_cap", lambda: {"target_rp": 75_000, "maks_rp": 100_000})
    monkeypatch.setattr(ai_cost, "_spend", lambda at: {"bulan": "2026-12", "rp": 40_000})
    assert ai_cost.pro_allowed(datetime(2026, 12, 4, tzinfo=timezone.utc)) is True
    monkeypatch.setattr(ai_cost, "_spend", lambda at: {"bulan": "2026-12", "rp": 60_000})
    assert ai_cost.pro_allowed(datetime(2026, 12, 4, tzinfo=timezone.utc)) is False


def test_pro_3stage_check_uses_3_calls_cross_model_bear_and_v4_pro(monkeypatch):
    # Data breakout bersih sehingga levels valid (RR >= 2) -> Tahap 3 memakai deepseek-v4-pro
    idx = pd.bdate_range("2025-01-01", periods=120)
    c = np.array([100.0 + i * 1.0 for i in range(120)], dtype=float)
    df = pd.DataFrame({"open": c, "high": c + 0.5, "low": c - 1.0, "close": c, "volume": np.full(120, 1e9)}, index=idx)
    monkeypatch.setattr(check, "lookup", lambda s: [Asset("BBCA", "IDX", "L1", name="BCA", venues=["sekuritas"])])
    monkeypatch.setattr(prices, "fetch_daily", lambda a, days=400: df)
    monkeypatch.setattr(prices, "price_source", lambda a: "Yahoo Finance")
    monkeypatch.setattr(fundamentals, "metrics", lambda s, m: {"per": 15.0})
    monkeypatch.setattr(check, "capital", lambda: 10_000_000.0)
    monkeypatch.setattr(telegram, "send", lambda *a, **k: None)
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [])
    monkeypatch.setattr(db, "get_thesis", lambda m, s: None)
    from hedge.whale import stocks
    monkeypatch.setattr(stocks, "whale_view", lambda m, s, **k: None)
    monkeypatch.setattr(macro, "cached_macro_view",
                        lambda **k: ({"fx_to_idr": 16000.0}, roles.MacroView(stance="normal", notes="Makro stabil")))
    monkeypatch.setattr(ai_cost, "pro_allowed", lambda at=None: True)

    saved_theses = []
    monkeypatch.setattr(thesis, "save_thesis", lambda m, s, t, inputs, reason="": saved_theses.append((m, s, t.story)) or t)

    calls = []

    def fake_ask_json(system, user, schema, client=None, *, prefer_free=False, deepseek_model=None):
        calls.append({"schema": schema.__name__, "prefer_free": prefer_free, "deepseek_model": deepseek_model})
        if schema is roles.CheckAnalystOut:
            return roles.CheckAnalystOut(
                tech=roles.TechView(symbol="BBCA", style="swing", quality=8, notes="Tren mingguan & harian naik"),
                fund=roles.FundView(symbol="BBCA", score=8, notes="Laba solid",
                                    personas={"buffett": "Moat kuat", "graham": "Wajar", "lynch": "Stabil"}),
            )
        if schema is roles.BearOut:
            return roles.BearOut(bear="Valuasi mulai premium, waspadai keluar asing.")
        if schema is roles.CheckVerdictOut:
            return roles.CheckVerdictOut(
                bull="Tren kuat didukung ROE tinggi dan tren mingguan positif.",
                pick=roles.CioPickRaw(symbol="BBCA", conviction=8, thesis="Layak akumulasi bertahap.",
                                      reasons=[roles.Reason(kind="teknikal", ref="tren naik")]),
                tesis_hidup=roles.ThesisDraft(story="Bank berkualitas dengan momentum mingguan kuat.",
                                              catalysts=["Dividen"], risks=["Suku bunga"], invalidation=[]),
            )
        raise AssertionError(f"Schema tak terduga: {schema}")

    monkeypatch.setattr(roles, "ask_json", fake_ask_json)
    text = check.run_check("BBCA")
    # Hanya 3 panggilan AI: Analis (flash) -> Bear independen (prefer_free=True) -> CIO+Bull+Tesis (v4-pro)
    assert len(calls) == 3
    assert calls[0] == {"schema": "CheckAnalystOut", "prefer_free": False, "deepseek_model": None}
    assert calls[1] == {"schema": "BearOut", "prefer_free": True, "deepseek_model": None}
    assert calls[2] == {"schema": "CheckVerdictOut", "prefer_free": False, "deepseek_model": ai_cost.PRO_MODEL}
    assert saved_theses == [("IDX", "BBCA", "Bank berkualitas dengan momentum mingguan kuat.")]
    for k in ("Layak beli", "Tren mingguan", "Buffett", "Bull", "Bear", "Tesis", "Zona masuk"):
        assert k in text, k

    # Saat aset tidak tersedia di aplikasi (venues=[]): otomatis turun ke flash (hemat!)
    calls.clear()
    monkeypatch.setattr(check, "lookup", lambda s: [Asset("BBCA", "IDX", "L1", name="BCA", venues=[])])
    check.run_check("BBCA")
    assert calls[2]["deepseek_model"] is None
