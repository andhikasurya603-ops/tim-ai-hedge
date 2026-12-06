from datetime import date, datetime, timezone

import pytest

from hedge.agents import budget
from hedge.intel.normalize import IntelItem
from hedge.notify import telegram
from hedge.pipeline import evening
from hedge.store import db

SAT = datetime(2026, 12, 5, 17, 0, tzinfo=timezone.utc)  # Minggu 00.00 WIB
THU_MID = datetime(2026, 12, 3, 17, 0, tzinfo=timezone.utc)  # Jumat 00.00 WIB
THU_NIGHT = datetime(2026, 12, 3, 13, 0, tzinfo=timezone.utc)  # Kamis 20.00 WIB


def rec(market, symbol, status="aktif", ccy="IDR", last=None):
    return {"market": market, "symbol": symbol, "status": status, "quote_ccy": ccy, "entry_low": 95.0,
            "entry_high": 100.0, "sl": 90.0, "stop_current": 92.0, "tp1": 107.5, "tp2": 125.0,
            "last_price": last}


@pytest.fixture
def env(monkeypatch):
    st = {"sent": [], "jobs": [], "ai": "Pasar ditutup melemah tipis."}
    monkeypatch.setattr(telegram, "send", lambda text, **k: st["sent"].append(text))
    monkeypatch.setattr(db, "open_recommendations", lambda: [
        rec("IDX", "BBCA", last=9500.0), rec("US", "NVDA", ccy="USD", last=101.5),
        rec("CRYPTO", "BTC", status="menunggu", last=1_500_000_000.0)])
    monkeypatch.setattr(db, "recent_intel", lambda hours=48: [
        IntelItem(kind="fakta_resmi", source="bei", source_market="IDX", source_url="https://idx.co.id/a",
                  title="BBCA: jadwal dividen", importance="tinggi", assets=[("IDX", "BBCA")],
                  published_at=datetime(2026, 12, 3, 4, tzinfo=timezone.utc)),
        IntelItem(kind="fakta_resmi", source="sec", source_market="US", source_url="https://sec.gov/x",
                  title="NVDA 8-K", importance="tinggi", assets=[("US", "NVDA")],
                  published_at=datetime(2026, 12, 3, 11, tzinfo=timezone.utc)),
        IntelItem(kind="berita", source="coindesk", source_market="CRYPTO", source_url="https://coindesk.com/b",
                  title="BTC ETF arus masuk", importance="sedang", assets=[("CRYPTO", "BTC")],
                  published_at=datetime(2026, 12, 3, 10, tzinfo=timezone.utc))])
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [
        {"date": "2026-12-04", "market": "IDX", "symbol": "BBCA", "kind": "dividen", "title": "Cum date BBCA"}])
    monkeypatch.setattr(evening, "idx_day", lambda today: evening.IdxDay(
        close=5413.136, chg_pct=-0.39, sectors=[("Keuangan", 0.5), ("Energi", -1.2)]))
    monkeypatch.setattr(evening, "us_futures", lambda: [("S&P 500 (ES=F)", 0.3), ("Nasdaq 100 (NQ=F)", 0.5)])

    def ask(system, user, schema):
        st["jobs"].append(budget.current_job())
        return schema(paragraph=st["ai"])

    monkeypatch.setattr(evening.macro, "snapshot", lambda: {
        "S&P 500": {"terakhir": 6050.0, "chg_1h_pct": 0.4},
        "Nasdaq": {"terakhir": 19500.0, "chg_1h_pct": 0.7},
        "US10Y": {"terakhir": 4.2, "chg_1h_pct": -0.5},
        "USD/IDR": {"terakhir": 16000.0, "chg_1h_pct": 0.1},
        "BTC": {"terakhir": 98000.0, "chg_1h_pct": 1.2},
        "Dominasi BTC %": 55.4,
    })
    monkeypatch.setattr(evening.crypto_mood, "snapshot", lambda: None)
    monkeypatch.setattr(evening, "ask_json", ask)
    monkeypatch.setattr(evening.calendar_alert, "build", lambda now, reminded=None, failures=None: (None, []))
    return st


def test_midnight_covers_macro_us_crypto_idx(env):
    text = evening.run_midnight(THU_MID)
    assert env["sent"] == [text]
    for k in ("Rangkuman Tengah Malam (00.00 WIB)", "Makro Dunia", "Saham US", "Crypto", "Saham Indonesia",
              "IHSG", "5.413", "-0,39%", "Keuangan", "NVDA 8-K", "BTC ETF arus masuk", "BBCA: jadwal dividen"):
        assert k in text, k
    assert env["jobs"] == ["evening"]


def test_midnight_runs_on_weekend_even_if_idx_closed(env, monkeypatch):
    monkeypatch.setattr(evening, "idx_day", lambda today: None)
    text = evening.run_midnight(SAT)
    assert "Rangkuman Tengah Malam (00.00 WIB)" in text and "libur bursa" in text


def test_night_is_concise_agenda_and_open_recs(env):
    text = evening.run_night(THU_NIGHT)
    assert env["sent"] == [text]
    for k in ("Briefing Malam Ringkas (20.00 WIB)", "ES=F", "+0,3%", "BBCA", "NVDA", "US$101,50", "BTC",
              "Agenda &amp; katalis besok", "Cum date BBCA"):
        assert k in text, k
    assert "NVDA 8-K" not in text and "BTC ETF" not in text


def test_no_ai_paragraph_when_budget_exhausted(env, monkeypatch):
    def out(system, user, schema):
        env["jobs"].append(budget.current_job())
        raise budget.BudgetExhausted("evening")

    monkeypatch.setattr(evening, "ask_json", out)
    text = evening.run_night(THU_NIGHT)
    assert env["sent"] == [text] and "NVDA" in text
    assert "Pasar ditutup" not in text
    assert env["jobs"] == ["evening"]  # maks 1 panggilan AI per ringkasan


def test_dry_run_sends_nothing(env):
    assert "Briefing Malam" in evening.run_night(THU_NIGHT, dry_run=True)
    assert env["sent"] == []


def test_mode_from_schedule():
    assert evening.mode_for("0 17 * * *", "") == "tengah_malam"
    assert evening.mode_for("0 13 * * *", "") == "malam"
    assert evening.mode_for("", "tengah_malam") == "tengah_malam"
    assert evening.mode_for("", "sore") == "tengah_malam"
    with pytest.raises(SystemExit):
        evening.mode_for("", "")


def test_parse_idx_day():
    data = {"data": [{"Date": "2026-12-03T00:00:00", "IndexCode": "COMPOSITE", "Previous": 5434.582,
                      "Close": 5413.136},
                     {"Date": "2026-12-03T00:00:00", "IndexCode": "IDXFINANCE", "Previous": 100.0, "Close": 101.0}]}
    d = evening.parse_idx_day(data, date(2026, 12, 3))
    assert round(d.close, 3) == 5413.136 and round(d.chg_pct, 2) == -0.39
    assert [(n, round(x, 6)) for n, x in d.sectors] == [("Keuangan", 1.0)]
    assert evening.parse_idx_day(data, date(2026, 12, 4)) is None  # data hari lain → libur


def test_night_sends_calendar_reminder_once(env, monkeypatch):
    store = {}
    monkeypatch.setattr(db, "get_setting", lambda k: store.get(k))
    monkeypatch.setattr(db, "set_setting", lambda k, v: store.__setitem__(k, v))
    seen = []

    def build(now, reminded=None, failures=None):
        seen.append(set(reminded or ()))
        if "k1" in (reminded or ()):
            return None, []
        return "⏰ <b>Pengingat kalender</b> · isi", ["k1"]

    monkeypatch.setattr(evening.calendar_alert, "build", build)
    text = evening.run_night(THU_NIGHT)
    # Digabung menjadi satu pesan dengan briefing malam (kurangi kebisingan)
    assert env["sent"] == [text]
    assert "⏰ <b>Pengingat kalender</b> · isi" in text
    assert set(store["calendar_reminded"]) == {"k1"}
    text2 = evening.run_night(THU_NIGHT)
    assert len(env["sent"]) == 2 and "Pengingat kalender" not in text2 and seen[-1] == {"k1"}


def test_night_dry_run_includes_calendar(env, monkeypatch):
    monkeypatch.setattr(evening.calendar_alert, "build", lambda now, reminded=None, failures=None: ("⏰ kal", ["k"]))
    monkeypatch.setattr(db, "get_setting", lambda k: None)
    text = evening.run_night(THU_NIGHT, dry_run=True)
    assert "⏰ kal" in text and env["sent"] == []


def test_night_skips_ai_on_quiet_day(env, monkeypatch):
    monkeypatch.setattr(db, "open_recommendations", lambda: [])
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [])
    monkeypatch.setattr(evening, "us_futures", lambda: [("ES=F", 0.1)])
    text = evening.run_night(THU_NIGHT)
    assert env["jobs"] == []
    assert "Briefing Malam Ringkas" in text
