"""Pemegang institusi saham US dari Yahoo (ringkasan laporan 13F), gratis."""
import pandas as pd

from hedge.whale import stocks
from hedge.whale.stocks import _institutions as real_institutions  # conftest mengganti stocks._institutions

IH = pd.DataFrame([
    {"Date Reported": pd.Timestamp("2026-09-30"), "Holder": "Blackrock Inc.", "pctHeld": 0.0805,
     "Shares": 1, "Value": 1, "pctChange": -0.0005},
    {"Date Reported": pd.Timestamp("2026-09-30"), "Holder": "Vanguard", "pctHeld": 0.0639, "Shares": 1,
     "Value": 1, "pctChange": 0.0},
    {"Date Reported": pd.Timestamp("2026-09-30"), "Holder": "State Street", "pctHeld": 0.0425, "Shares": 1,
     "Value": 1, "pctChange": 0.0151},
    {"Date Reported": pd.Timestamp("2026-09-30"), "Holder": "Fund Z", "pctHeld": 0.01, "Shares": 1,
     "Value": 1, "pctChange": -0.2},
])
MH = pd.DataFrame({"Value": {"insidersPercentHeld": 0.04, "institutionsPercentHeld": 0.716,
                             "institutionsCount": 7821.0}})


def test_parse_holders(monkeypatch):
    monkeypatch.setattr(stocks, "_yf_holders", lambda sym: (IH, MH))
    d = real_institutions("NVDA")
    assert d["institusi_pct"] == 71.6 and d["jumlah_institusi"] == 7821 and d["orang_dalam_pct"] == 4.0
    assert d["per_tanggal"] == "2026-09-30"
    assert d["terbesar"][0] == {"nama": "Blackrock Inc.", "porsi_pct": 8.05, "ubah_pct": -0.05}
    assert d["tambah_terbesar"] == {"nama": "State Street", "porsi_pct": 4.25, "ubah_pct": 1.51}
    assert d["kurang_terbesar"] == {"nama": "Fund Z", "porsi_pct": 1.0, "ubah_pct": -20.0}


def test_no_data_returns_none(monkeypatch):
    monkeypatch.setattr(stocks, "_yf_holders", lambda sym: (None, None))
    assert real_institutions("XYZ") is None


def test_us_whale_view_shows_institutions(monkeypatch):
    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(stocks, "_yf_holders", lambda sym: (IH, MH))
    monkeypatch.setattr(stocks, "_institutions", real_institutions)
    v = stocks.us_whale_view("NVDA")
    text = "\n".join(v.lines)
    assert "Institusi (13F, per 30 Sep 2026): 71,6% saham dipegang 7.821 institusi · orang dalam 4%" in text
    assert "Terbesar: Blackrock Inc. 8,05%" in text
    assert "Penambahan terbesar: State Street +1,51%" in text and "Pengurangan terbesar: Fund Z -20%" in text
    assert "tidak ada data 13F" not in text
    assert v.data["institusi"]["institusi_pct"] == 71.6


def test_us_whale_view_survives_yahoo_failure(monkeypatch):
    def boom(sym):
        raise RuntimeError("x")

    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(stocks, "_yf_holders", boom)
    monkeypatch.setattr(stocks, "_institutions", real_institutions)
    v = stocks.us_whale_view("NVDA")
    assert "institusi" not in v.data and "tidak ada data 13F" in "\n".join(v.lines)
