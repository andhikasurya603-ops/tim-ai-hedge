from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from hedge.agents import roles
from hedge.agents.llm import LLMUnavailable
from hedge.agents.roles import Analyzed, TechView
from hedge.analysis import macro, scanner
from hedge.data import prices, universe
from hedge.models import Asset, Levels
from hedge.notify import telegram
from hedge.pipeline import morning
from hedge.store import db
from hedge import runlog
from tests.conftest import make_df

NOW = datetime(2026, 12, 2, 23, 30, tzinfo=timezone.utc)  # Kamis 06.30 WIB
WIB = ZoneInfo("Asia/Jakarta")


class Fake:
    def __init__(self):
        self.sent = []
        self.inserted = []
        self.settings = {"capital": 10_000_000, "monitor_heartbeat": NOW.isoformat()}


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    idx = [Asset(symbol="BBCA", market="IDX", tier="L1", venues=["aplikasi sekuritas"])]
    us = [Asset(symbol="NVDA", market="US", tier="L1", venues=["Ajaib"])]
    cr = [Asset(symbol="BTC", market="CRYPTO", tier="MAJOR", venues=["Tokocrypto"])]
    monkeypatch.setattr(universe, "idx_universe", lambda cache_loader=None, warnings=None: idx)
    monkeypatch.setattr(universe, "us_universe", lambda available=None, warnings=None: us)
    monkeypatch.setattr(universe, "crypto_universe", lambda cl=None, warnings=None: cr)

    def fetch_many(assets, days=400):
        frames = {a.key: make_df([100.0] * 80) for a in assets if a.market != "CRYPTO"}
        failed = [a.key for a in assets if a.market == "CRYPTO"]
        return frames, failed

    monkeypatch.setattr(prices, "fetch_many", fetch_many)
    monkeypatch.setattr(prices, "price_source", lambda a: "Yahoo Finance (delay ±15 mnt)")
    monkeypatch.setattr(scanner, "shortlist", lambda assets, frames, open_keys: [(a, 0.9) for a in assets
                                                                                   if a.key in frames])
    monkeypatch.setattr(macro, "snapshot", lambda: {"fx_to_idr": 16000.0})
    from hedge.analysis import crypto_mood
    f.mood = crypto_mood.CryptoMood(fng=30, fng_label="takut", fng_week_ago=50, funding_pct=None,
                                    stable_usd=None, stable_chg_7d_pct=None, failures=["Funding rate BTC (Gate)"])
    monkeypatch.setattr(crypto_mood, "snapshot", lambda: f.mood)
    monkeypatch.setattr(roles, "macro_view", lambda snap: roles.MacroView(stance="normal", notes="ok"))
    f.conviction = {"BBCA": 8, "NVDA": 4}

    def analyze(market, stance, cands, macro_notes="", **kw):
        out = []
        for a, _ in cands:
            lv = Levels(entry_low=95, entry_high=100, sl=90, tp1=107.5, tp2=125, rr=3.0, atr=5)
            out.append(Analyzed(asset=a, style="swing", levels=lv, conviction=f.conviction.get(a.symbol, 7),
                                thesis="t", bull="b", bear="r",
                                tech=TechView(symbol=a.symbol, style="swing", quality=8, notes=""), fund=None))
        return out

    monkeypatch.setattr(roles, "analyze_market", analyze)
    monkeypatch.setattr(db, "get_setting", lambda k: f.settings.get(k))
    monkeypatch.setattr(db, "set_setting", lambda k, v: f.settings.__setitem__(k, v))
    monkeypatch.setattr(db, "save_assets", lambda assets: None)
    monkeypatch.setattr(db, "load_assets", lambda market: [])
    monkeypatch.setattr(db, "open_keys", lambda: set())
    monkeypatch.setattr(db, "micin_exposure", lambda source: 0.0)
    monkeypatch.setattr(db, "sim_equity", lambda: 10_000_000.0)
    monkeypatch.setattr(db, "snapshot_equity", lambda day: None)

    def insert(pick, sizing, *, fx_at_entry, expires_at, price_source):
        f.inserted.append((pick, sizing, fx_at_entry, expires_at))
        return "id"

    monkeypatch.setattr(db, "insert_recommendation", insert)
    f.opinions = []
    monkeypatch.setattr(db, "insert_opinions", lambda rec_id, ops: f.opinions.append((rec_id, ops)))
    monkeypatch.setattr(telegram, "send", lambda text, **k: f.sent.append(text))
    # konteks intel (Fase 2): hermetis, tanpa jaringan/DB
    from hedge.agents import thesis
    from hedge.intel import catalysts, rotation
    f.theses = []
    monkeypatch.setattr(catalysts, "collect_catalysts", lambda today, horizon_days=30, **kw: [])
    monkeypatch.setattr(rotation, "rotation_snapshot", lambda now=None: rotation.RotationView())
    monkeypatch.setattr(db, "upsert_catalysts", lambda rows: None)
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [])
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(db, "recent_intel", lambda hours=48: [])
    monkeypatch.setattr(db, "user_position_keys", lambda: set())
    from hedge.whale import stocks
    f.whale_calls = []

    def whale(market, symbol, *, now=None, save=True):
        f.whale_calls.append((market, symbol, save))
        return stocks.WhaleView(market, symbol, ["Asing net beli: 5 hari +Rp5 M"], {"asing_net_5h": 5e9})

    monkeypatch.setattr(stocks, "whale_view", whale)
    monkeypatch.setattr(stocks, "top_foreign", lambda now, n=3, save=True: (None, [], []))
    monkeypatch.setattr(db, "all_listings", lambda: [])
    monkeypatch.setattr(db, "get_health", lambda s: None)
    monkeypatch.setattr(thesis, "update_thesis",
                        lambda m, s, inputs, *, job, reason=None: f.theses.append((m, s, job)))
    return f


def test_one_market_data_down_others_still_reported(fake):
    text = morning.run_morning(NOW)
    assert "BBCA" in text
    assert "Crypto: data gagal" in text
    assert fake.sent and fake.sent[-1] == text


def test_llm_unavailable_sends_no_pick_report(fake, monkeypatch):
    def down(*a, **k):
        raise LLMUnavailable("kuota habis")

    monkeypatch.setattr(roles, "macro_view", down)
    text = morning.run_morning(NOW)
    assert "Analisis AI tidak tersedia" in text
    assert "kuota habis" in text
    assert fake.inserted == []


def test_conviction_below_5_dropped(fake):
    text = morning.run_morning(NOW)
    syms = [p.asset.symbol for p, *_ in fake.inserted]
    assert syms == ["BBCA"]
    assert "NVDA" not in text


def test_us_pick_sized_with_fx(fake):
    fake.conviction["NVDA"] = 8
    morning.run_morning(NOW)
    nvda = next(x for x in fake.inserted if x[0].asset.symbol == "NVDA")
    assert nvda[2] == 16000.0
    assert nvda[1].value <= 0.2 * 10_000_000 + 1e-6


def test_shortlist_saved_to_settings(fake):
    morning.run_morning(NOW)
    assert ["IDX", "BBCA"] in fake.settings["shortlist_today"]


def test_dry_run_no_send_no_db_write(fake, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("tulis DB saat dry run")

    monkeypatch.setattr(db, "set_setting", forbidden)
    monkeypatch.setattr(db, "save_assets", forbidden)
    monkeypatch.setattr(db, "upsert_catalysts", forbidden)
    from hedge.agents import thesis
    monkeypatch.setattr(thesis, "update_thesis", forbidden)
    text = morning.run_morning(NOW, dry_run=True)
    assert "BBCA" in text
    assert fake.sent == [] and fake.inserted == []


def test_stale_monitor_heartbeat_warns(fake):
    fake.settings["monitor_heartbeat"] = "2026-12-02T20:00:00+00:00"
    morning.run_morning(NOW)
    assert any("Monitor harga mati" in s for s in fake.sent)


def test_guard_sends_telegram_on_exception(monkeypatch):
    sent, finished = [], []
    monkeypatch.setattr(db, "run_start", lambda job: 7)
    monkeypatch.setattr(db, "run_finish", lambda rid, ok, error=None: finished.append((rid, ok, error)))
    monkeypatch.setattr(telegram, "send", lambda text, **k: sent.append(text))
    with pytest.raises(ValueError):
        with runlog.guard("morning"):
            raise ValueError("data <rusak>")
    assert sent == ["⚠️ Job morning gagal: data &lt;rusak&gt;"]
    assert finished == [(7, False, "ValueError: data <rusak>")]


def test_guard_ok_marks_run(monkeypatch):
    finished = []
    monkeypatch.setattr(db, "run_start", lambda job: 3)
    monkeypatch.setattr(db, "run_finish", lambda rid, ok, error=None: finished.append((rid, ok)))
    with runlog.guard("morning"):
        pass
    assert finished == [(3, True)]


def test_expires_at_swing_max_3_weeks():
    exp = morning.expires_at("swing", "IDX", NOW)
    local = exp.astimezone(WIB)
    assert local.date().isoformat() == "2026-12-24"  # maks 3 minggu (21 hari / 15 hari bursa)
    assert (local.hour, local.minute) == (16, 15)
    assert (morning.expires_at("swing", "CRYPTO", NOW) - NOW).days == 21


def test_expires_at_other_styles():
    assert morning.expires_at("harian", "CRYPTO", NOW) == NOW.replace(day=3)
    harian_idx = morning.expires_at("harian", "IDX", NOW).astimezone(WIB)
    assert harian_idx.date().isoformat() == "2026-12-03" and harian_idx.hour == 16
    assert (morning.expires_at("investasi", "US", NOW) - NOW).days == 90
    harian_us = morning.expires_at("harian", "US", NOW).astimezone(ZoneInfo("America/New_York"))
    assert harian_us.date().isoformat() == "2026-12-03" and harian_us.hour == 16


def test_budget_exhausted_reported_and_job_is_morning(fake, monkeypatch):
    from hedge.agents import budget

    seen = []

    def exhausted(*a, **k):
        seen.append(budget.current_job())
        raise budget.BudgetExhausted("morning")

    monkeypatch.setattr(roles, "macro_view", exhausted)
    text = morning.run_morning(NOW)
    assert seen == ["morning"]
    assert "Kuota AI" in text


def test_thesis_updated_for_each_pick_with_morning_budget(fake):
    morning.run_morning(NOW)
    assert fake.theses == [("IDX", "BBCA", "morning")]


def test_crypto_mood_goes_to_macro_ai_and_report(fake, monkeypatch):
    seen = {}

    def mv(snap):
        seen.update(snap)
        return roles.MacroView(stance="normal", notes="ok")

    monkeypatch.setattr(roles, "macro_view", mv)
    text = morning.run_morning(NOW)
    assert seen["suasana_crypto"]["fear_greed"] == 30
    assert "Fear &amp; Greed: 30 (takut), seminggu lalu 50" in text
    assert "Funding rate BTC (Gate): gagal" in text


def test_crypto_mood_crash_does_not_stop_report(fake, monkeypatch):
    from hedge.analysis import crypto_mood

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(crypto_mood, "snapshot", boom)
    text = morning.run_morning(NOW)
    assert "BBCA" in text and "Suasana pasar crypto: gagal" in text


def test_symbol_news_reaches_ai_context(fake, monkeypatch):
    from hedge.intel import symbol_news
    from hedge.intel.normalize import IntelItem

    seen = {}

    def analyze(market, stance, cands, macro_notes="", **kw):
        seen[market] = kw.get("context") or {}
        return []

    monkeypatch.setattr(roles, "analyze_market", analyze)
    monkeypatch.setattr(symbol_news, "fetch", lambda asset, since, client=None: [
        IntelItem(kind="berita", source="gnews_emiten", source_url=f"https://news.google.com/{asset.symbol}",
                  title=f"{asset.symbol} dapat kontrak baru - Kontan", published_at=NOW, assets=[asset.key])])
    morning.run_morning(NOW)
    assert seen["IDX"]["intel"]["BBCA"][0]["judul"] == "BBCA dapat kontrak baru - Kontan"


def test_zero_unit_pick_not_inserted_and_noted(fake, monkeypatch):
    fake.settings["capital"] = 100_000

    def analyze(market, stance, cands, macro_notes="", **kw):
        out = []
        for a, _ in cands:
            if a.symbol == "BBCA":
                lv = Levels(entry_low=9400, entry_high=9500, sl=9000, tp1=9900, tp2=10700, rr=2.8, atr=200)
                out.append(Analyzed(asset=a, style="swing", levels=lv, conviction=8, thesis="t", bull="b", bear="r",
                                    tech=TechView(symbol="BBCA", style="swing", quality=8, notes=""), fund=None))
        return out

    monkeypatch.setattr(roles, "analyze_market", analyze)
    text = morning.run_morning(NOW)
    assert fake.inserted == []
    assert "BBCA" in text and "dilewati" in text.lower()


def test_weekend_morning_runs_crypto_only(fake, monkeypatch):
    sat = datetime(2026, 12, 6, 0, 0, tzinfo=timezone.utc)  # Minggu 07.00 WIB
    seen_markets = []
    monkeypatch.setattr(roles, "analyze_market", lambda m, *a, **k: seen_markets.append(m) or [])
    text = morning.run_morning(sat)
    assert seen_markets == ["CRYPTO"]
    assert "Crypto" in text and "Saham Indonesia" not in text and "Saham US" not in text
    assert "Akhir pekan" in text


def test_morning_compact_with_deadline_button_and_daily_cap_3(fake, monkeypatch):
    fake.sent.clear()
    markups = []
    monkeypatch.setattr(telegram, "send", lambda text, reply_markup=None, **k: (
        fake.sent.append(text), markups.append(reply_markup)))
    idx = [Asset(symbol=s, market="IDX", tier="L1", venues=["sekuritas"]) for s in ("BBCA", "BBRI")]
    us = [Asset(symbol=s, market="US", tier="L1", venues=["Ajaib"]) for s in ("NVDA", "MSFT")]
    monkeypatch.setattr(universe, "idx_universe", lambda cache_loader=None, warnings=None: idx)
    monkeypatch.setattr(universe, "us_universe", lambda available=None, warnings=None: us)
    monkeypatch.setattr(universe, "crypto_universe", lambda cl=None, warnings=None: [])
    monkeypatch.setattr(prices, "fetch_many", lambda assets, days=400: (
        {a.key: make_df([100.0] * 80) for a in assets}, []))
    monkeypatch.setattr(scanner, "shortlist", lambda assets, frames, open_keys: [(a, 0.9) for a in assets])
    fake.conviction = {"BBCA": 9, "BBRI": 8, "NVDA": 7, "MSFT": 6}
    fake.settings["capital"] = 100_000_000
    text = morning.run_morning(NOW)
    assert len(fake.inserted) == 3  # dibatasi 1-3 rekomendasi per hari
    assert "MSFT dilewati: batas maks 3 rekomendasi/hari" in text
    assert "Tenggat:" in text and "Tesis:" in text
    assert "🐂 Bull:" not in text and "🐻 Bear:" not in text  # ringkas di pagi hari
    btns = [b["text"] for row in markups[0]["inline_keyboard"] for b in row]
    assert len(btns) == 3 and all("📄 Lengkap" in b for b in btns)


def test_morning_locks_held_user_positions_from_shortlist(fake, monkeypatch):
    monkeypatch.setattr(db, "user_position_keys", lambda: {("IDX", "BBCA")})
    seen_blocked = []

    def sl(assets, frames, open_keys, **kw):
        seen_blocked.append(set(open_keys))
        return [(a, 0.9) for a in assets if a.key in frames and a.key not in open_keys]

    monkeypatch.setattr(scanner, "shortlist", sl)
    morning.run_morning(NOW)
    assert ("IDX", "BBCA") in seen_blocked[0]
    assert "BBCA" not in [p.asset.symbol for p, *_ in fake.inserted]


def test_morning_passes_idx_benchmark_and_caps_sector_at_2(fake, monkeypatch):
    from hedge.analysis import fundamentals

    idx = [Asset(symbol=s, market="IDX", tier="L1", venues=["sekuritas"]) for s in ("BBCA", "BBRI", "BMRI")]
    monkeypatch.setattr(universe, "idx_universe", lambda cache_loader=None, warnings=None: idx)
    monkeypatch.setattr(universe, "us_universe", lambda available=None, warnings=None: [])
    monkeypatch.setattr(universe, "crypto_universe", lambda cl=None, warnings=None: [])
    monkeypatch.setattr(prices, "fetch_many", lambda assets, days=400: (
        {a.key: make_df([100.0] * 80) for a in assets}, []))
    monkeypatch.setattr(prices, "fetch_idx_benchmark", lambda days=400: make_df([7000.0 + i for i in range(80)]))
    seen_bench = {}

    def analyze(market, stance, cands, macro_notes="", **kw):
        seen_bench[market] = kw.get("benchmark")
        out = []
        for idx_i, (a, _) in enumerate(cands):
            lv = Levels(entry_low=95, entry_high=100, sl=90, tp1=107.5, tp2=125, rr=3.0, atr=5)
            out.append(Analyzed(asset=a, style="swing", levels=lv, conviction=9 - idx_i,
                                thesis="t", bull="b", bear="r",
                                tech=TechView(symbol=a.symbol, style="swing", quality=8, notes=""), fund=None))
        return out

    monkeypatch.setattr(roles, "analyze_market", analyze)
    monkeypatch.setattr(fundamentals, "metrics", lambda sym, mkt, **k: {"sektor": "Financial Services"})
    fake.settings["capital"] = 100_000_000
    text = morning.run_morning(NOW)
    assert seen_bench.get("IDX") is not None
    # 3 bank sama sektor -> maks 2 per sektor
    assert len(fake.inserted) == 2
    assert "batas maks 2 rekomendasi per sektor" in text


def test_morning_prioritizes_l1_over_l3_and_requires_higher_conviction_for_l3(fake, monkeypatch):
    from hedge.analysis import fundamentals

    idx = [
        Asset(symbol="BBCA", market="IDX", tier="L1", venues=["sekuritas"]),
        Asset(symbol="BBRI", market="IDX", tier="L1", venues=["sekuritas"]),
        Asset(symbol="L3A", market="IDX", tier="L3", venues=["sekuritas"]),
        Asset(symbol="L3B", market="IDX", tier="L3", venues=["sekuritas"]),
    ]
    monkeypatch.setattr(universe, "idx_universe", lambda cache_loader=None, warnings=None: idx)
    monkeypatch.setattr(universe, "us_universe", lambda available=None, warnings=None: [])
    monkeypatch.setattr(universe, "crypto_universe", lambda cl=None, warnings=None: [])
    monkeypatch.setattr(prices, "fetch_many", lambda assets, days=400: (
        {a.key: make_df([100.0] * 80) for a in assets}, []))
    monkeypatch.setattr(fundamentals, "metrics", lambda sym, mkt, **k: {"sektor": f"Sec_{sym}"})
    fake.conviction = {"BBCA": 7, "BBRI": 7, "L3A": 6, "L3B": 9}  # L3A keyakinan 6 < 7 harus ditolak; L1 menang vs L3B kalau slot penuh
    fake.settings["capital"] = 100_000_000

    text = morning.run_morning(NOW)
    syms = [p.asset.symbol for p, *_ in fake.inserted]
    assert "L3A" not in syms
    assert "BBCA" in syms and "BBRI" in syms and "L3B" in syms
    assert "lapis 3 butuh keyakinan" in text.lower()
