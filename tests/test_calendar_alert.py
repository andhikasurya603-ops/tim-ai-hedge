"""Pengingat kalender (briefing malam): makro dunia (ForexFactory), Indonesia (BI, BPS, aksi korporasi), sentimen."""
from datetime import date, datetime, timezone

import pytest

from hedge.intel import calendar_alert as ca
from hedge.intel.catalysts import Catalyst

NIGHT = datetime(2026, 12, 3, 13, 0, tzinfo=timezone.utc)  # Kamis 20.00 WIB

FF = [
    {"title": "Non-Farm Employment Change", "country": "USD", "date": "2026-12-04T08:30:00-05:00",
     "impact": "High", "forecast": "50K", "previous": "22K"},
    {"title": "Retail Sales y/y", "country": "JPY", "date": "2026-12-04T18:50:00-05:00", "impact": "Low",
     "forecast": "", "previous": ""},
    {"title": "Unemployment Claims", "country": "USD", "date": "2026-12-03T08:30:00-05:00", "impact": "High",
     "forecast": "", "previous": ""},  # sudah lewat (20.30 WIB kemarin? tidak: 3 Des 20.30 WIB, masih malam ini)
    {"title": "ECB Press Conference", "country": "EUR", "date": "2026-12-10T08:45:00-05:00", "impact": "High",
     "forecast": "", "previous": ""},  # di luar jendela
    {"title": "OPEC Meetings", "country": "All", "date": "2026-12-04T05:00:00-05:00", "impact": "High",
     "forecast": "", "previous": ""},
]


@pytest.fixture
def src(monkeypatch):
    st = {"ff": FF, "macro": [], "cats": [], "focus": set(), "news": [], "ai": None, "ai_calls": 0}
    monkeypatch.setattr(ca, "_ff_json", lambda: st["ff"])
    monkeypatch.setattr(ca, "_macro", lambda today, days: st["macro"])
    monkeypatch.setattr(ca, "_catalysts", lambda d1, d2: st["cats"])
    monkeypatch.setattr(ca, "_focus", lambda: st["focus"])
    monkeypatch.setattr(ca, "_news", lambda: st["news"])

    def ask(payload):
        st["ai_calls"] += 1
        st["payload"] = payload
        if st["ai"] is None:
            raise ca.LLMUnavailable("mati")
        return st["ai"](payload)

    monkeypatch.setattr(ca, "_ask", ask)
    return st


def test_world_events_filtered_to_high_impact_majors_in_window(src):
    evs = ca.collect(NIGHT)
    titles = [e.title for e in evs]
    assert titles == ["Unemployment Claims", "Non-Farm Employment Change"]
    nfp = evs[1]
    assert (nfp.day, nfp.time, nfp.flag, nfp.section) == (date(2026, 12, 4), "20.30", "🇺🇸", "dunia")


def test_indonesia_macro_and_corporate(src):
    src["ff"] = []
    src["macro"] = [Catalyst(date=date(2026, 12, 4), market="IDX", kind="lainnya", title="Pengumuman BI-Rate"),
                    Catalyst(date=date(2026, 12, 5), market="US", kind="fomc", title="Keputusan FOMC")]
    src["focus"] = {("IDX", "BBCA"), ("CRYPTO", "SOL")}
    src["cats"] = [
        {"date": "2026-12-04", "market": "IDX", "symbol": "BBCA", "kind": "rups", "title": "RUPS BBCA"},
        {"date": "2026-12-04", "market": "IDX", "symbol": "TLKM", "kind": "dividen", "title": "Cum dividen TLKM"},
        {"date": "2026-12-05", "market": "IDX", "symbol": "ASII", "kind": "rups", "title": "RUPS ASII"},  # bukan pantauan
        {"date": "2026-12-05", "market": "CRYPTO", "symbol": "SOL", "kind": "unlock", "title": "Unlock SOL"},
        {"date": "2026-12-05", "market": "IDX", "symbol": None, "kind": "inflasi", "title": "Inflasi (DB)"}]
    evs = {e.title: e for e in ca.collect(NIGHT)}
    assert set(evs) == {"Pengumuman BI-Rate", "Keputusan FOMC", "RUPS BBCA", "Cum dividen TLKM", "Unlock SOL"}
    assert evs["Keputusan FOMC"].section == "dunia" and evs["RUPS BBCA"].section == "indonesia"
    assert evs["Unlock SOL"].section == "pantau"


def test_sentiment_code_rules_and_ai(src):
    src["ff"] = FF[:1]
    src["cats"] = [{"date": "2026-12-04", "market": "IDX", "symbol": "TLKM", "kind": "dividen", "title": "Cum TLKM"}]
    src["ai"] = lambda p: ca.EventViews(events=[ca.EventView(id=p["acara"][0]["id"], nama="Data tenaga kerja AS",
                                                             sentimen="positif", alasan="Perkiraan membaik")])
    text, keys = ca.build(NIGHT)
    assert "🟢 positif: pembagian dividen" in text
    assert "Data tenaga kerja AS" in text and "🟢 positif: Perkiraan membaik" in text
    assert "perkiraan 50 rb · sebelumnya 22 rb" in text
    assert (src["payload"]["acara"][0]["perkiraan"], src["payload"]["acara"][0]["sebelumnya"]) == ("50 rb", "22 rb")
    assert src["ai_calls"] == 1 and [a["judul"] for a in src["payload"]["acara"]] == ["Non-Farm Employment Change"]
    assert text.startswith("⏰ <b>Pengingat kalender</b>")
    assert "<b>🌍 Makro dunia</b>" in text and "<b>🇮🇩 Indonesia</b>" in text
    assert len(keys) == 2


def test_ai_down_means_unknown(src):
    src["ff"] = FF[:1]
    text, _ = ca.build(NIGHT)
    assert "⚪ belum diketahui" in text


def test_reminded_events_skipped_and_nothing_means_none(src):
    src["ff"] = FF[:1]
    text, keys = ca.build(NIGHT)
    text2, keys2 = ca.build(NIGHT, reminded=set(keys))
    assert text2 is None and keys2 == []
    src["ff"] = []
    assert ca.build(NIGHT) == (None, [])


def test_ff_failure_falls_back_and_reports(src, monkeypatch):
    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(ca, "_ff_json", boom)
    src["macro"] = [Catalyst(date=date(2026, 12, 4), market="US", kind="fomc", title="Keputusan FOMC")]
    failures = []
    text, _ = ca.build(NIGHT, failures=failures)
    assert "Keputusan FOMC" in text and failures[0] == "Kalender makro dunia (ForexFactory)"


def test_ff_numbers_in_indonesian_format():
    assert ca.id_num("0.3%") == "0,3%" and ca.id_num("92K") == "92 rb" and ca.id_num("1.25M") == "1,25 jt"
    assert ca.id_num("-0.1%") == "-0,1%" and ca.id_num("2.1B") == "2,1 M" and ca.id_num("") == ""
