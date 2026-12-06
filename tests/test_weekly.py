"""Rapor mingguan (Minggu ±19.00 WIB)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from hedge.audit.attribution import AgentStat, PerfStat
from hedge.audit.auditor import AuditResult, RuleProposal
from hedge.audit.discipline import Discipline
from hedge.pipeline import weekly

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
LIMIT = "Backtest tidak mencakup penilaian AI."


@pytest.fixture
def w(monkeypatch):
    st = {"texts": [], "photos": [], "rep": [], "submitted": [],
          "perf": [PerfStat("IDX", "L1", "swing", 4, 0.5, 0.75), PerfStat("CRYPTO", "MAJOR", "harian", 2, 1.0, 1.5)],
          "agents": [AgentStat("teknikal", 6, 0.6, 0.9, 0.25)],
          "disc": Discipline(n_positions=3, without_rec=["GOTO"], held_after_sl=["BBRI"], avg_entry_gap_pct=1.25),
          "audit": AuditResult(["SL swing sering kena sebelum TP1"], []),
          "snaps": [{"date": (date(2026, 9, 13) + timedelta(days=7 * i)).isoformat(), "sim_equity": 100e6 + i * 1e6}
                    for i in range(12)]}
    monkeypatch.setattr(weekly.attribution, "performance_report", lambda since: st["perf"])
    monkeypatch.setattr(weekly.attribution, "agent_report", lambda since: st["agents"])
    monkeypatch.setattr(weekly.track_record, "load", lambda now=None: weekly.track_record.TrackRecord())
    monkeypatch.setattr(weekly.postmortem, "weekly_postmortem", lambda now, dry_run=False: None)
    monkeypatch.setattr(weekly.postmortem, "monthly_postmortem", lambda now, dry_run=False: None)
    monkeypatch.setattr(weekly.discipline, "discipline_report", lambda since, now=None: st["disc"])
    monkeypatch.setattr(weekly.auditor, "audit_week", lambda now: st["audit"])
    monkeypatch.setattr(weekly.auditor, "submit_proposals",
                        lambda res, now, current_result=None: st["submitted"].append(res) or ["id1"])

    def rep(since, now=None):
        st["rep"].append(since)
        return {"hit": 2, "miss": 1}

    monkeypatch.setattr(weekly.reputation, "update_reputation", rep)
    monkeypatch.setattr(weekly.db, "equity_since", lambda start: st["snaps"])
    monkeypatch.setattr(weekly.telegram, "send", lambda text, **k: st["texts"].append(text))
    monkeypatch.setattr(weekly.telegram, "send_photo", lambda png, caption, **k: st["photos"].append((png, caption)))
    return st


def test_weekly_sends_text_and_photo(w):
    weekly.run_weekly(NOW)
    body = "\n".join(w["texts"])
    assert "Saham Indonesia" in body and "Lapis 1" in body and "Swing" in body and "50%" in body and "+0,75R" in body
    assert "teknikal" in body and "+0,9R" in body
    assert "GOTO" in body and "BBRI" in body and "+1,25%" in body
    assert "SL swing sering kena sebelum TP1" in body
    assert "2 terbukti" in body and "1 meleset" in body
    assert LIMIT in body
    assert len(w["photos"]) == 1 and w["photos"][0][0][:4] == b"\x89PNG"
    # urutan: statistik → kurva → disiplin/auditor/keterbatasan
    assert "Saham Indonesia" in w["texts"][0] and LIMIT in w["texts"][-1]


def test_empty_week_message(w):
    w["perf"], w["agents"] = [], []
    w["disc"] = Discipline()
    w["audit"] = AuditResult(["Baru 0 rekomendasi selesai minggu ini (minimal 5); Auditor belum mengusulkan "
                              "perubahan aturan."], [])
    w["snaps"] = []
    weekly.run_weekly(NOW)
    body = "\n".join(w["texts"])
    assert "Belum ada cukup rekomendasi yang selesai minggu ini" in body
    assert LIMIT in body
    assert w["photos"] == [] and w["submitted"] == []


def test_runs_reputation_update(w):
    weekly.run_weekly(NOW)
    assert w["rep"] == [NOW - timedelta(days=7)]


def test_proposals_sent_after_report(w):
    w["audit"] = AuditResult(["x"], [RuleProposal("MIN_RR.default", 2.0, 2.5, "lebih selektif")])
    weekly.run_weekly(NOW)
    assert len(w["submitted"]) == 1
    assert "1 usulan" in "\n".join(w["texts"])


def test_section_failure_is_reported_not_silent(w, monkeypatch):
    def boom(since, now=None):
        raise RuntimeError("db mati")

    monkeypatch.setattr(weekly.reputation, "update_reputation", boom)
    weekly.run_weekly(NOW)
    body = "\n".join(w["texts"])
    assert "Reputasi sumber: gagal" in body and LIMIT in body


def test_dry_run_sends_nothing(w):
    out = weekly.run_weekly(NOW, dry_run=True)
    assert w["texts"] == [] and w["photos"] == [] and w["submitted"] == []
    assert "Saham Indonesia" in out and LIMIT in out
