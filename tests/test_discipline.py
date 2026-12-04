from datetime import datetime, timedelta, timezone

import pytest

from hedge.audit import discipline
from hedge.audit.discipline import evaluate

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
T0 = NOW - timedelta(days=3)


def pos(id_, *, rec_id="r1", status="aktif", entry=100.0, closed_at=None, tp1_hit=False, opened=T0, symbol="BBCA"):
    return {"id": id_, "rec_id": rec_id, "symbol": symbol, "market": "IDX", "status": status, "entry_price": entry,
            "opened_at": opened.isoformat(), "closed_at": closed_at.isoformat() if closed_at else None,
            "tp1_hit": tp1_hit}


RECS = {"r1": {"id": "r1", "entry_low": 95.0, "entry_high": 100.0, "tp1": 110.0}}


def test_holding_past_sl_flagged():
    events = {"p1": [("sl", T0 + timedelta(hours=1))], "p2": [("sl", T0 + timedelta(hours=1))]}
    positions = [pos("p1"),  # masih dipegang 3 hari setelah alert SL
                 pos("p2", status="ditutup", closed_at=T0 + timedelta(hours=5))]  # dijual di hari yang sama
    d = evaluate(positions, RECS, events, NOW)
    assert d.held_after_sl == ["BBCA"] and len(d.held_after_sl) == 1


def test_position_without_recommendation_and_early_sell():
    positions = [pos("p1", rec_id=None, symbol="GOTO"),
                 pos("p2", status="ditutup", closed_at=T0 + timedelta(days=1), symbol="BBRI"),
                 pos("p3", status="ditutup", closed_at=T0 + timedelta(days=1), tp1_hit=True, symbol="TLKM"),
                 pos("p4", status="ditutup", closed_at=T0 + timedelta(days=1), symbol="ASII")]
    events = {"p4": [("kedaluwarsa", T0 + timedelta(hours=20))]}  # jual karena alert → bukan pelanggaran
    d = evaluate(positions, RECS, events, NOW)
    assert d.without_rec == ["GOTO"]
    assert d.sold_before_tp1 == ["BBRI"]


def test_entry_gap_vs_zone():
    positions = [pos("p1", entry=102.0), pos("p2", entry=97.0), pos("p3", entry=93.1)]
    d = evaluate(positions, RECS, {}, NOW)
    # 102 di atas zona +2%; 97 di dalam zona 0%; 93,1 di bawah zona -2%
    assert d.avg_entry_gap_pct == pytest.approx((2.0 + 0.0 - 2.0) / 3, abs=1e-6)
    assert d.n_positions == 3


def test_discipline_report_reads_db(monkeypatch):
    monkeypatch.setattr(discipline.db, "user_positions_since", lambda since: [pos("p1", rec_id=None)])
    monkeypatch.setattr(discipline.db, "recs_by_ids", lambda ids: {})
    monkeypatch.setattr(discipline.db, "position_events", lambda ids: {})
    d = discipline.discipline_report(T0 - timedelta(days=1), now=NOW)
    assert d.without_rec == ["BBCA"] and d.avg_entry_gap_pct is None
