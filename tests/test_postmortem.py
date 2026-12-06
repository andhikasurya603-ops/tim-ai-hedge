"""Tes bedah TP/SL mingguan dan evaluasi bulanan (1 bulan sekali)."""
from datetime import datetime, timezone

from hedge.agents.llm import LLMUnavailable
from hedge.audit import postmortem

NOW_JAN = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)  # 6 Des 2026 (evaluasi Nov 2026)


def _rec(i, market="IDX", win=True, at="2026-11-15T10:00:00+00:00"):
    return {"id": f"r{i}", "market": market, "symbol": f"S{i}", "tier": "L1", "style": "swing",
            "status": "tp2" if win else "sl", "status_at": at,
            "fill_price": 100.0, "sl": 90.0, "tp1": 120.0, "tp2": 140.0, "thesis": "Tesis uji"}


def _ev(win):
    return [("aktif", 100.0), ("tp1", 120.0), ("tp2", 140.0)] if win else [("aktif", 100.0), ("sl", 90.0)]


def test_weekly_postmortem_analyzes_tp_and_sl_even_under_30_trades(monkeypatch):
    recs = [_rec(1, win=True), _rec(2, win=False)]
    events = {r["id"]: _ev(r["status"] == "tp2") for r in recs}
    seen = {}
    monkeypatch.setattr(postmortem.db, "finished_recs", lambda since: recs)
    monkeypatch.setattr(postmortem.db, "rec_events", lambda ids: events)
    monkeypatch.setattr(postmortem.db, "opinions_for", lambda ids: {})

    def ask(sys, user, schema):
        seen["payload"] = user
        return schema(alasan_tp=["Tren mingguan mendukung"], alasan_sl=["Masuk terlalu cepat sebelum konfirmasi"],
                      perbaikan=["Tunggu volume > 1,5x saat breakout"])

    monkeypatch.setattr(postmortem, "ask_json", ask)
    rep = postmortem.weekly_postmortem(NOW_JAN)
    assert rep is not None and rep.n_tp == 1 and rep.n_sl == 1
    assert "S1" in seen["payload"] and "S2" in seen["payload"]
    text = "\n".join(postmortem.format_report(rep, title="🔍 Bedah TP & SL minggu ini"))
    assert "Kena TP: Tren mingguan mendukung" in text
    assert "Kena SL: Masuk terlalu cepat" in text
    assert "Perbaikan: Tunggu volume" in text


def test_weekly_postmortem_fallback_when_ai_unavailable(monkeypatch):
    recs = [_rec(1, win=True), _rec(2, win=False)]
    monkeypatch.setattr(postmortem.db, "finished_recs", lambda since: recs)
    monkeypatch.setattr(postmortem.db, "rec_events", lambda ids: {r["id"]: _ev(r["status"] == "tp2") for r in recs})
    monkeypatch.setattr(postmortem.db, "opinions_for", lambda ids: {})
    monkeypatch.setattr(postmortem, "ask_json", lambda *a: (_ for _ in ()).throw(LLMUnavailable("down")))
    rep = postmortem.weekly_postmortem(NOW_JAN)
    assert rep is not None and rep.alasan_tp and rep.alasan_sl


def test_monthly_postmortem_runs_once_per_previous_calendar_month(monkeypatch):
    recs = [
        _rec(1, win=True, at="2026-11-10T10:00:00+00:00"),
        _rec(2, win=False, at="2026-11-20T10:00:00+00:00"),
        _rec(3, win=True, at="2026-12-03T10:00:00+00:00"),  # bulan berjalan (Des), tidak masuk evaluasi Nov
    ]
    st = {}
    calls = []
    monkeypatch.setattr(postmortem.db, "get_setting", lambda k: st.get(k))
    monkeypatch.setattr(postmortem.db, "set_setting", lambda k, v: st.__setitem__(k, v))
    monkeypatch.setattr(postmortem.db, "finished_recs", lambda since: recs)
    monkeypatch.setattr(postmortem.db, "rec_events", lambda ids: {i: _ev(i != "r2") for i in ids})
    monkeypatch.setattr(postmortem.db, "opinions_for", lambda ids: {})
    monkeypatch.setattr(postmortem, "ask_json", lambda sys, u, schema: (
        calls.append(u),
        schema(alasan_tp=["Selektif L1"], alasan_sl=["SL terlalu sempit saat volatil"], perbaikan=["Disiplin RR"])
    )[1])

    rep1 = postmortem.monthly_postmortem(NOW_JAN)
    assert rep1 is not None and rep1.label == "Nov 2026" and (rep1.n_tp, rep1.n_sl) == (1, 1)
    assert st[postmortem.MONTHLY_DONE_KEY] == "2026-11"
    assert len(calls) == 1

    # Panggilan kedua di bulan yang sama tidak mengulang evaluasi Nov 2026
    assert postmortem.monthly_postmortem(NOW_JAN) is None
    assert len(calls) == 1
