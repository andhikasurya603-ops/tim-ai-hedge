from datetime import datetime, timedelta, timezone

import pytest

from hedge.data.listings import CryptoListings
from hedge.listing import watcher
from hedge.pipeline import listing

NOW = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)
EX = ("Tokocrypto", "FLOQ", "Triv", "Pintu")


def row(ex, sym, status="aktif", missing=0):
    return {"exchange": ex, "symbol": sym, "status": status, "missing_runs": missing}


def prev_of(rows):
    return {(r["exchange"], r["symbol"]): r for r in rows}


# ---------- aturan diff ----------

def test_seed_mode_first_time_exchange():
    ch = watcher.diff_listings({}, {"Tokocrypto": {"BTC", "ETH"}}, {"Tokocrypto": True}, {})
    assert {(c.symbol, c.to_status, c.seeded) for c in ch} == {("BTC", "aktif", True), ("ETH", "aktif", True)}


def test_single_missing_scrape_not_delist():
    prev = prev_of([row("Tokocrypto", "BTC"), row("Tokocrypto", "XYZ")])
    ch = watcher.diff_listings(prev, {"Tokocrypto": {"BTC"}}, {"Tokocrypto": True}, {})
    assert [(c.symbol, c.from_status, c.to_status, c.missing_runs) for c in ch] == [("XYZ", "aktif", "aktif", 1)]
    # muncul lagi → hitungan hilang direset
    prev = prev_of([row("Tokocrypto", "BTC"), row("Tokocrypto", "XYZ", missing=1)])
    ch = watcher.diff_listings(prev, {"Tokocrypto": {"BTC", "XYZ"}}, {"Tokocrypto": True}, {})
    assert [(c.symbol, c.to_status, c.missing_runs) for c in ch] == [("XYZ", "aktif", 0)]


def test_not_live_exchange_never_diffed():
    prev = prev_of([row("Pintu", "XYZ", missing=1)])
    ch = watcher.diff_listings(prev, {"Pintu": {"OTHER"}}, {"Pintu": False}, {})
    assert ch == []  # data cadangan tidak pernah memicu delist atau aktif


def test_withdrawn_announcement_stays_announced():
    ch = watcher.diff_listings(prev_of([row("Pintu", "BTC")]), {"Pintu": {"BTC"}}, {"Pintu": True},
                               {"Pintu": {"NEWC"}})
    assert [(c.symbol, c.from_status, c.to_status) for c in ch] == [("NEWC", None, "diumumkan")]
    prev = prev_of([row("Pintu", "BTC"), row("Pintu", "NEWC", "diumumkan")])
    # pengumuman ditarik (tidak ada lagi) dan koin tidak pernah muncul di pasar → tetap diumumkan, tanpa perubahan
    assert watcher.diff_listings(prev, {"Pintu": {"BTC"}}, {"Pintu": True}, {}) == []


# ---------- run_listing ----------

class FakeDb:
    def __init__(self, rows=(), holders=(), recs=()):
        self.rows = prev_of(list(rows))
        self.upserts, self.intel, self.forced, self.venues = [], [], [], []
        self.settings = {"flash_enabled": True}
        self.holders = set(holders)
        self.recs = list(recs)

    def all_listings(self):
        return list(self.rows.values())

    def upsert_listings(self, rows):
        for r in rows:
            k = (r["exchange"], r["symbol"])
            self.rows[k] = {**self.rows.get(k, {}), **r}
            self.upserts.append(r)

    def get_setting(self, k):
        return self.settings.get(k)

    def set_setting(self, k, v):
        self.settings[k] = v

    def upsert_intel(self, items):
        self.intel += items
        return items

    def user_position_keys(self):
        return self.holders

    def open_recommendations(self):
        return self.recs

    def force_exit(self, market, symbol, reason):
        self.forced.append((market, symbol, reason))

    def set_rec_venues(self, market, symbol, venues):
        self.venues.append((market, symbol, tuple(venues)))


@pytest.fixture
def env(monkeypatch):
    st = {"listed": {}, "live": {}, "sent": [], "flash": []}

    def cl():
        by = {}
        for ex, syms in st["listed"].items():
            for s in syms:
                by.setdefault(s, []).append(ex)
        return CryptoListings(by_symbol=by, live=dict(st["live"]), warnings=[])

    monkeypatch.setattr(listing.listings, "crypto_listings", cl)
    monkeypatch.setattr(listing.telegram, "send", lambda t, **k: st["sent"].append(t))
    monkeypatch.setattr(listing, "_run_flash", lambda m, s, reason: st["flash"].append((m, s, reason)))
    return st


def all_live(st, lists):
    st["listed"] = lists
    st["live"] = {ex: True for ex in EX}  # keempat halaman terbaca (exchange tanpa daftar = kosong)


def test_new_coin_on_any_app_alerts_info_only_once(env, monkeypatch):
    fdb = FakeDb([row("Tokocrypto", "BTC"), row("Pintu", "BTC")])
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Tokocrypto": {"BTC", "NEWC"}, "Pintu": {"BTC"}})
    listing.run_listing(NOW)
    assert env["flash"] == [] and any("Koin baru di Tokocrypto: <b>NEWC</b>" in s for s in env["sent"])
    # muncul juga di Pintu kemudian: sudah dikabari sebelumnya → tidak dobel
    n_sent = len(env["sent"])
    all_live(env, {"Tokocrypto": {"BTC", "NEWC"}, "Pintu": {"BTC", "NEWC"}})
    listing.run_listing(NOW + timedelta(minutes=10))
    assert len(env["sent"]) == n_sent


def test_triv_new_coin_recorded_silently(env, monkeypatch):
    fdb = FakeDb([row("Triv", "BTC"), row("Pintu", "BTC")])
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Triv": {"BTC", "NEWTRIV"}, "Pintu": {"BTC"}})
    ch = listing.run_listing(NOW)
    assert any(c.exchange == "Triv" and c.symbol == "NEWTRIV" and c.to_status == "aktif" for c in ch)
    saved = fdb.rows[("Triv", "NEWTRIV")]
    assert saved["status"] == "aktif" and saved["live_at"] == NOW and not saved["seeded"]
    assert env["sent"] == []


def test_triv_silent_does_not_block_other_exchange_same_run(env, monkeypatch):
    fdb = FakeDb([row("Triv", "BTC"), row("Pintu", "BTC")])
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Triv": {"BTC", "NEWC"}, "Pintu": {"BTC", "NEWC"}})
    listing.run_listing(NOW)
    assert len(env["sent"]) == 1 and "Koin baru di Pintu: <b>NEWC</b>" in env["sent"][0]
    assert fdb.rows[("Triv", "NEWC")]["status"] == "aktif"


def test_flash_new_persists_sent_when_telegram_fails_midway(env, monkeypatch):
    fdb = FakeDb([row("Pintu", "BTC")])
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Pintu": {"BTC", "AAA", "BBB"}})

    def flaky_send(t, **k):
        if "BBB" in t:
            raise RuntimeError("connection reset")
        env["sent"].append(t)

    monkeypatch.setattr(listing.telegram, "send", flaky_send)
    with pytest.raises(RuntimeError, match="connection reset"):
        listing.run_listing(NOW)
    assert "AAA" in (fdb.get_setting(listing.FLASH_KEY) or {})
    assert "BBB" not in (fdb.get_setting(listing.FLASH_KEY) or {})


def test_all_listings_paginates_past_1000(monkeypatch):
    from hedge.store import db

    ranges = []
    total = [{"exchange": "Triv", "symbol": f"C{i}"} for i in range(1200)]

    class Q:
        def select(self, *_a):
            return self

        def order(self, *_a, **_k):
            return self

        def range(self, a, b):
            self._slice = (a, b)
            ranges.append((a, b))
            return self

        def execute(self):
            a, b = self._slice
            return type("R", (), {"data": total[a : b + 1]})()

    class C:
        def table(self, name):
            assert name == "listings"
            return Q()

    monkeypatch.setattr(db, "client", lambda: C())
    got = db.all_listings()
    assert len(got) == 1200
    assert ranges == [(0, 999), (1000, 1999)]


def test_announced_never_triggers_flash(env, monkeypatch):
    fdb = FakeDb([row("Pintu", "BTC")])
    monkeypatch.setattr(listing, "db", fdb)
    monkeypatch.setattr(listing, "announcements", lambda now: {"Pintu": {"NEWC"}})
    all_live(env, {"Pintu": {"BTC"}})
    listing.run_listing(NOW)
    assert env["flash"] == []
    assert fdb.rows[("Pintu", "NEWC")]["status"] == "diumumkan"
    assert [i.kind for i in fdb.intel] == ["fakta_resmi"]


def test_seed_run_silent(env, monkeypatch):
    fdb = FakeDb()
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Tokocrypto": {"BTC", "PEPE"}})
    listing.run_listing(NOW)
    assert env["flash"] == [] and env["sent"] == []
    assert all(r["seeded"] for r in fdb.upserts)


def test_two_missing_scrapes_delist_alerts_holder(env, monkeypatch):
    rec = {"id": "r1", "market": "CRYPTO", "symbol": "XYZ", "status": "aktif", "venues": ["Triv"]}
    fdb = FakeDb([row("Tokocrypto", "BTC"), row("Triv", "BTC"), row("Triv", "XYZ")], holders={("CRYPTO", "XYZ")},
                 recs=[rec])
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Tokocrypto": {"BTC"}, "Triv": {"BTC"}})
    listing.run_listing(NOW)
    assert env["sent"] == [] and fdb.forced == []  # hilang sekali: dianggap gangguan scraping
    listing.run_listing(NOW + timedelta(minutes=10))
    assert fdb.rows[("Triv", "XYZ")]["status"] == "delist"
    assert len(env["sent"]) == 1 and "🚨" in env["sent"][0] and "XYZ" in env["sent"][0]
    assert fdb.forced == [("CRYPTO", "XYZ", "delist")]  # tidak ada venue tersisa → monitor menutup rekomendasi


def test_delist_with_remaining_venue_updates_venues(env, monkeypatch):
    rec = {"id": "r1", "market": "CRYPTO", "symbol": "XYZ", "status": "aktif", "venues": ["Triv", "Pintu"]}
    fdb = FakeDb([row("Triv", "XYZ", missing=1), row("Pintu", "XYZ"), row("Pintu", "BTC"), row("Triv", "BTC")],
                 holders={("CRYPTO", "XYZ")}, recs=[rec])
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Triv": {"BTC"}, "Pintu": {"BTC", "XYZ"}})
    listing.run_listing(NOW)
    assert fdb.forced == [] and fdb.venues == [("CRYPTO", "XYZ", ("Pintu",))]
    assert len(env["sent"]) == 1 and "Pintu" in env["sent"][0] and "🚨" not in env["sent"][0]


def test_fallback_warning_max_once_per_6h(env, monkeypatch):
    fdb = FakeDb([row("FLOQ", "BTC")])
    monkeypatch.setattr(listing, "db", fdb)
    env["listed"], env["live"] = {"FLOQ": {"BTC"}}, {ex: False for ex in EX}
    listing.run_listing(NOW)
    listing.run_listing(NOW + timedelta(hours=1))
    assert len(env["sent"]) == 1 and "cadangan" in env["sent"][0]
    listing.run_listing(NOW + timedelta(hours=7))
    assert len(env["sent"]) == 2


def test_dry_run_writes_and_sends_nothing(env, monkeypatch):
    fdb = FakeDb([row("Tokocrypto", "BTC")])
    monkeypatch.setattr(listing, "db", fdb)
    all_live(env, {"Tokocrypto": {"BTC", "NEWC"}})
    changes = listing.run_listing(NOW, dry_run=True)
    assert [(c.symbol, c.to_status) for c in changes] == [("NEWC", "aktif")]
    assert fdb.upserts == [] and env["sent"] == [] and env["flash"] == []
