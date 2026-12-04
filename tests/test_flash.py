from datetime import datetime, timedelta, timezone

import pytest

from hedge.agents import budget, roles
from hedge.data import listings
from hedge.listing import flash
from hedge.risk import health
from tests.test_health import hourly

NOW = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)


class Db:
    def __init__(self, micin=0.0):
        self.recs, self.health, self.settings, self.intel = [], [], {"capital": 10_000_000}, []
        self.micin = micin
        self.opinions = []

    def insert_opinions(self, rec_id, ops):
        self.opinions.append((rec_id, ops))

    def get_setting(self, k):
        return self.settings.get(k)

    def micin_exposure(self, source):
        return self.micin

    def open_keys(self):
        return {(p.asset.market, p.asset.symbol) for p, _, _ in self.recs}

    def insert_recommendation(self, pick, sizing, *, fx_at_entry, expires_at, price_source):
        self.recs.append((pick, sizing, expires_at))
        return "rec1"

    def save_health(self, h):
        self.health.append(h)

    def upsert_intel(self, items):
        self.intel += items
        return items


@pytest.fixture
def env(monkeypatch):
    db, sent, calls = Db(), [], []
    monkeypatch.setattr(flash, "db", db)
    monkeypatch.setattr(flash.telegram, "send", lambda text, **k: sent.append(text))
    monkeypatch.setattr(listings, "crypto_listings", lambda *a, **k: listings.CryptoListings(
        by_symbol={"NEWC": ["Pintu"]}, live={"Pintu": True}))
    monkeypatch.setattr(flash.prices, "fetch_daily", lambda asset, days=400: None)  # koin baru: < 60 hari
    df = hourly(120)
    df.loc[df.index[-30], "high"] = 400.0
    monkeypatch.setattr(flash.prices, "fetch_hourly", lambda asset, hours=168: df)
    monkeypatch.setattr(flash.prices, "price_source", lambda asset: "Pintu")
    monkeypatch.setattr(health, "check_health", lambda symbol, now=None: health.Health(
        ok=True, reasons=[], top10_pct=0.3, unlock_30d_pct=0.0, volume_24h_idr=2e9, security_flags={}))

    def ask(system, user, schema):
        calls.append((budget.current_job(), schema.__name__))
        if schema is roles.TechViews:
            return schema(views=[{"symbol": "NEWC", "style": "harian", "quality": 8, "notes": "volume meledak"}])
        if schema is roles.Arguments:
            return schema(arguments=[{"symbol": "NEWC", "argument": "argumen"}])
        return schema(picks=[{"symbol": "NEWC", "conviction": 8, "thesis": "listing baru, volume kuat",
                              "reasons": [{"kind": "teknikal", "ref": "breakout"}]}])

    monkeypatch.setattr(roles, "ask_json", ask)
    monkeypatch.setattr(budget, "take", lambda job: None, raising=False)
    return db, sent, calls


def test_flash_creates_micin_harian_recommendation_with_4_ai_calls(env):
    db, sent, calls = env
    text = flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW)
    assert len(calls) <= 4 and all(job == "intel" for job, _ in calls)
    (pick, sizing, exp), = db.recs
    assert pick.asset.tier == "MICIN" and pick.style == "harian" and pick.asset.venues == ["Pintu"]
    assert pick.levels.rr >= 3.0 and exp == NOW + timedelta(hours=24)
    assert sizing.risk_pct == 0.005
    assert len(sent) == 1 and sent[0].startswith("⚡ Rekomendasi kilat") and text == sent[0]


def test_flash_rejected_by_health_sends_info_only(env, monkeypatch):
    db, sent, calls = env
    monkeypatch.setattr(health, "check_health", lambda symbol, now=None: health.Health(
        ok=False, reasons=["kontrak terdeteksi honeypot"], top10_pct=None, unlock_30d_pct=None,
        volume_24h_idr=None, security_flags={"is_honeypot": True}))
    flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW)
    assert db.recs == [] and calls == []
    assert len(sent) == 1 and "tidak lolos cek kesehatan" in sent[0] and "honeypot" in sent[0]
    assert db.health and db.health[0]["ok"] is False


def test_flash_respects_micin_cap(env):
    db, sent, calls = env
    db.micin = 1_000_000  # 10% dari modal Rp10.000.000 sudah terpakai micin
    flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW)
    (pick, sizing, _), = db.recs
    assert sizing.units == 0 and sizing.flag == "batas_micin"


def test_flash_short_history_without_48_hourly_candles_not_recommended(env, monkeypatch):
    db, sent, calls = env
    monkeypatch.setattr(flash.prices, "fetch_hourly", lambda asset, hours=168: hourly(30))
    flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW)
    assert db.recs == [] and calls == []
    assert len(sent) == 1 and "48 candle" in sent[0]


def test_flash_only_for_coins_tradeable_in_local_apps(env, monkeypatch):
    db, sent, calls = env
    monkeypatch.setattr(listings, "crypto_listings", lambda *a, **k: listings.CryptoListings(
        by_symbol={}, live={"Pintu": True}))
    assert flash.run_flash("CRYPTO", "NEWC", "kabar resmi", now=NOW) is None
    assert db.recs == [] and calls == [] and sent == []


def test_flash_dry_run_writes_and_sends_nothing(env):
    db, sent, calls = env
    text = flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW, dry_run=True)
    assert text and text.startswith("⚡ Rekomendasi kilat") and db.recs == [] and sent == [] and db.health == []


def test_flash_writes_agent_opinions(env):
    db, sent, calls = env
    flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW)
    (rec_id, ops), = db.opinions
    assert rec_id == "rec1"
    assert {(o.agent, o.stance) for o in ops} == {("teknikal", "dukung"), ("bull", "dukung"), ("bear", "tolak")}


def test_flash_min_rr_message_uses_indonesian_decimal(env, monkeypatch):
    from hedge import rules

    db, sent, _ = env
    monkeypatch.setattr(flash, "compute_levels_intraday", lambda *a, **k: None)
    monkeypatch.setattr(rules, "_fetch", lambda v: {"version": 2, "params": {
        **rules.default_params(), "MIN_RR": {"default": 2.5, "MICIN": 3.5}}})
    rules.clear_cache()
    flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW)
    assert db.recs == [] and "1:3,5" in sent[-1]
