"""Rekam jejak: R bersih biaya, micin dipisah, kalibrasi keyakinan, pembanding indeks, gerbang Auditor, konsistensi."""
from datetime import datetime, timezone

import pandas as pd
import pytest

from hedge.audit import auditor, track_record as tr
from hedge.backtest.engine import BacktestResult, Trade, compare_results

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


def _rec(i, market="IDX", tier="L1", conviction=7, win=True, fill=100.0, day=1):
    return {"id": f"r{i}", "market": market, "symbol": f"S{i}", "tier": tier, "style": "swing",
            "status": "tp2" if win else "sl", "status_at": f"2026-11-{day:02d}T00:00:00+00:00",
            "fill_price": fill, "sl": 90.0, "tp1": 120.0, "tp2": 140.0, "conviction": conviction}


def _ev(win):
    return [("aktif", 100.0), ("tp1", 120.0), ("tp2", 140.0)] if win else [("aktif", 100.0), ("sl", 90.0)]


def _book(specs):
    recs = [_rec(i, **s) for i, s in enumerate(specs)]
    return recs, {r["id"]: _ev(r["status"] == "tp2") for r in recs}


def test_stat_expectancy_profit_factor_and_drawdown():
    s = tr.stat([1.0, -1.0, -1.0, 2.0])
    assert s.n == 4 and s.win_rate == 0.5 and s.avg_r == 0.25 and s.total_r == 1.0
    assert s.profit_factor == 1.5 and s.max_dd_r == 2.0
    assert tr.stat([1.0, 2.0]).profit_factor is None and tr.stat([]) is None


def test_build_nets_fees_and_separates_micin():
    recs, ev = _book([{"win": True}, {"win": False}, {"market": "CRYPTO", "tier": "MICIN", "win": True}])
    t = tr.build(recs, ev)
    # menang: 0,5×2 + 0,5×4 = 3R; biaya IDX 0,4% × 100 / 10 = 0,04R → 2,96R; kalah -1 - 0,04 = -1,04R
    assert t.core.n == 2 and t.core.avg_r == pytest.approx((2.96 - 1.04) / 2)
    assert t.micin.n == 1 and set(t.by_market) == {"IDX"}


def test_unfilled_recs_ignored():
    recs, ev = _book([{"win": True}])
    recs[0]["fill_price"] = None
    assert tr.build(recs, ev).core is None


def test_conviction_calibration_flags_meaningless_score():
    specs = [{"conviction": 6, "win": True}] * 10 + [{"conviction": 8, "win": False}] * 10
    t = tr.build(*_book(specs))
    assert t.conviction["5–6"].win_rate == 1.0 and t.conviction["7–8"].win_rate == 0.0
    text = "\n".join(tr.format_record(t))
    assert "skor belum bermakna" in text


def test_conviction_calibration_confirms_meaningful_score():
    specs = [{"conviction": 6, "win": False}] * 10 + [{"conviction": 8, "win": True}] * 10
    text = "\n".join(tr.format_record(tr.build(*_book(specs))))
    assert "skor bermakna" in text and "belum bermakna" not in text


def test_small_sample_warns_not_conclusive():
    text = "\n".join(tr.format_record(tr.build(*_book([{"win": True}] * 3))))
    assert "Sampel baru 3 dari minimal 30" in text and "belum bisa disimpulkan" in text
    assert "expectancy +2,96R" in text and "Kalibrasi butuh minimal 10" in text


def test_negative_expectancy_with_enough_sample():
    text = "\n".join(tr.format_record(tr.build(*_book([{"win": False}] * 30))))
    assert "Expectancy belum positif" in text


def test_empty_record_message():
    assert "Belum ada rekomendasi yang selesai" in "\n".join(tr.format_record(tr.TrackRecord()))


def test_benchmark_compares_sim_return_with_indices():
    t = tr.TrackRecord()
    snaps = [{"date": "2026-11-01", "sim_equity": 10e6}, {"date": "2026-12-01", "sim_equity": 11e6}]
    idx = pd.date_range("2026-10-25", "2026-12-01", freq="D")

    def fetch(asset, days):
        if asset.market == "US":
            raise RuntimeError("down")
        base = 100.0 if asset.market == "IDX" else 50.0
        return pd.DataFrame({"close": [base + (5 if d >= pd.Timestamp("2026-12-01") else 0) for d in idx]}, index=idx)

    tr.add_benchmark(t, snaps, fetch)
    assert t.sim_return == pytest.approx(0.1) and t.bench["IDX"] == pytest.approx(0.05)
    assert t.bench["CRYPTO"] == pytest.approx(0.1) and "US" not in t.bench
    text = "\n".join(tr.format_record(t))
    assert "portofolio simulasi +10%" in text and "IHSG +5%" in text and "BTC +10%" in text


def _bt(trades_r):
    days = ["2026-01-01", "2026-04-01", "2026-07-01", "2026-10-01"]
    trades = [Trade("IDX", "X", "L1", "swing", d, d, 1, 1, "sl", r, 0) for d, r in trades_r]
    n = len(trades)
    return BacktestResult(trades=trades, n_trades=n, avg_r=sum(t.r for t in trades) / n, max_drawdown=0.1,
                          equity_curve=[(d, 1.0) for d in days])


def test_compare_rejects_proposal_worse_in_one_half():
    cur = _bt([("2026-02-01", 0.5), ("2026-08-01", 0.1)])
    prop = _bt([("2026-02-01", 2.0), ("2026-08-01", 0.0)])  # rata-rata lebih tinggi tapi paruh akhir memburuk
    c = compare_results(cur, prop)
    assert not c.better and any("tidak konsisten" in r for r in c.details["alasan_tolak"])


def test_compare_accepts_proposal_better_in_both_halves():
    cur = _bt([("2026-02-01", 0.5), ("2026-08-01", 0.1)])
    prop = _bt([("2026-02-01", 0.6), ("2026-08-01", 0.3)])
    assert compare_results(cur, prop).better


def test_auditor_waits_for_minimum_evidence(monkeypatch):
    class FakeDb:
        def finished_recs(self, since):
            return [_rec(i) for i in range(6)]

        def rec_events(self, ids):
            return {i: _ev(True) for i in ids}

    monkeypatch.setattr(auditor, "db", FakeDb())
    monkeypatch.setattr(auditor.track_record, "evidence_n", lambda: 12)
    monkeypatch.setattr(auditor, "ask_json", lambda *a: pytest.fail("AI tidak boleh dipanggil"))
    res = auditor.audit_week(NOW)
    assert res.proposals == [] and "baru 12 rekomendasi selesai sejak awal (minimal 30)" in res.findings[0]


def test_build_breaks_down_by_style_and_outcomes():
    r1 = _rec(1, win=True)
    r1["style"] = "swing"
    r1["status"] = "tp2"
    r2 = _rec(2, win=False)
    r2["style"] = "harian"
    r2["status"] = "kedaluwarsa"
    ev = {
        "r1": _ev(True),
        "r2": [("aktif", 100.0), ("kedaluwarsa", 98.0)],
    }
    t = tr.build([r1, r2], ev)
    assert t.by_style["swing"].n == 1 and t.by_style["swing"].win_rate == 1.0
    assert t.by_style["harian"].n == 1 and t.by_style["harian"].win_rate == 0.0
    assert t.outcomes == {"tp2": 1, "kedaluwarsa": 1}
    text = "\n".join(tr.format_record(t))
    assert "Per gaya" in text and "Swing" in text and "Harian" in text
    assert "TP2 1" in text and "Kedaluwarsa 1" in text
