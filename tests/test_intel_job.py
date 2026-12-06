from datetime import datetime, timedelta, timezone

import pytest

from hedge.intel.importance import Assessment
from hedge.intel.normalize import IntelItem
from hedge.models import Asset
from hedge.pipeline import intel

NOW = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)


class FakeDb:
    def __init__(self):
        self.settings = {"intel_cursor": (NOW - timedelta(hours=1)).isoformat()}
        self.items: list[IntelItem] = []
        self.alerted: list[str] = []
        self.open = {("IDX", "BBCA")}
        self.user = set()

    def get_setting(self, k):
        return self.settings.get(k)

    def set_setting(self, k, v):
        self.settings[k] = v

    def load_assets(self, m):
        return {"IDX": [Asset("BBCA", "IDX", "L1", name="Bank Central Asia Tbk"),
                        Asset("TLKM", "IDX", "L1", name="Telkom Indonesia Tbk")],
                "US": [Asset("AAPL", "US", "L1", name="Apple Inc.")],
                "CRYPTO": [Asset("BTC", "CRYPTO", "MAJOR", name="Bitcoin")]}[m]

    def open_keys(self):
        return set(self.open)

    def user_position_keys(self):
        return set(self.user)

    def thesis_keys(self):
        return set()

    def existing_hashes(self, hashes):
        have = {i.hash for i in self.items}
        return {h for h in hashes if h in have}

    def recent_intel(self, hours=48):
        return list(self.items)

    def update_stories(self, items):
        pass

    def seed_reputation(self, priors):
        pass

    def source_reputation(self):
        return {"rumor_lo": {"prior": 0.1, "hits": 0, "misses": 0},
                "rumor_hi": {"prior": 1.0, "hits": 20, "misses": 0},
                "rumor_hi2": {"prior": 1.0, "hits": 20, "misses": 0}}

    def upsert_intel(self, items):
        have = {i.hash for i in self.items}
        new = [i for i in items if i.hash not in have]
        for k, i in enumerate(new):
            i.id = f"id{len(self.items) + k}"
        self.items += new
        return new

    def mark_alerted(self, ids):
        self.alerted += ids


@pytest.fixture
def env(monkeypatch):
    db = FakeDb()
    sent = []
    collected = {"bei": [], "news": [], "sec": [], "ex": []}
    monkeypatch.setattr(intel, "db", db)
    calls = []
    monkeypatch.setattr(intel.sentiment_alert, "run", lambda now, items, by_key, **k: calls.append(
        (sorted(i.title for i in items), sorted(by_key), k["dry_run"])) or [])
    db.sentiment_calls = calls
    monkeypatch.setattr(intel.telegram, "send", lambda text, **k: sent.append(text))
    monkeypatch.setattr(intel.official, "collect_idx", lambda now, client=None: list(collected["bei"]))
    monkeypatch.setattr(intel.official, "sec_filings", lambda *a, **k: list(collected["sec"]))
    monkeypatch.setattr(intel.official, "exchange_announcements", lambda *a, **k: list(collected["ex"]))
    monkeypatch.setattr(intel.official, "sec_13f", lambda *a, **k: [])
    monkeypatch.setattr(intel.news, "fetch_news", lambda since, warnings=None, **k: list(collected["news"]))
    monkeypatch.setattr(intel.prices, "fetch_daily", lambda asset, days=60: None)
    from hedge.agents import thesis

    monkeypatch.setattr(thesis, "check_invalidations", lambda now: [])
    monkeypatch.setattr(thesis, "update_thesis", lambda *a, **k: None)

    def kw(items):
        return [Assessment(hash=i.hash, summary_id=f"ringkas: {i.title}",
                           importance="tinggi" if "!" in i.title else "rendah",
                           direction="negatif" if "!" in i.title else "netral") for i in items]

    monkeypatch.setattr(intel.importance, "assess", kw)
    return db, sent, collected


def official_item(code, title, url):
    return IntelItem(kind="fakta_resmi", source="bei", source_market="IDX", source_url=url, title=f"{code}: {title}",
                     published_at=NOW, assets=[("IDX", code)])


def rumor(source, title, url):
    return IntelItem(kind="rumor", source=source, source_market="IDX", source_url=url, title=title, published_at=NOW)


def test_alert_only_for_open_or_held_assets(env):
    db, sent, col = env
    col["bei"] = [official_item("BBCA", "Suspensi saham!", "https://idx.co.id/1"),
                  official_item("TLKM", "Suspensi saham!", "https://idx.co.id/2")]
    res = intel.run_intel(NOW)
    assert res.new == 2 and res.alerts == 1
    assert res.by_source == {"bei": 2}  # dipakai uji asap: item per sumber
    assert len(sent) == 1 and "BBCA" in sent[0] and "🚨" in sent[0] and "Fakta resmi" in sent[0]
    assert "https://idx.co.id/1" in sent[0]
    assert db.alerted == [db.items[0].id]


def test_user_position_counts_as_held(env):
    db, sent, col = env
    db.user = {("IDX", "TLKM")}
    col["bei"] = [official_item("TLKM", "Gagal bayar!", "https://idx.co.id/9")]
    assert intel.run_intel(NOW).alerts == 1 and "TLKM" in sent[0]


def test_low_credibility_rumor_not_alerted(env):
    db, sent, col = env
    col["news"] = [rumor("rumor_lo", "Kabarnya BBCA akan diakuisisi!", "https://forum.x/1")]
    assert intel.run_intel(NOW).alerts == 0 and sent == []
    item = db.items[0]
    assert item.credibility is not None and item.credibility < 0.6 and item.assets == [("IDX", "BBCA")]


def spike():
    from tests.conftest import make_df

    return make_df([100.0] * 25 + [101.0], volumes=[1e6] * 25 + [5e6])


def test_credible_rumor_alerted_with_score(env, monkeypatch):
    db, sent, col = env
    monkeypatch.setattr(intel.prices, "fetch_daily", lambda asset, days=60: spike())
    col["news"] = [rumor("rumor_hi", f"Kabarnya BBCA akan diakuisisi! v{i}", f"https://forum{i}.x/1") for i in range(1)]
    res = intel.run_intel(NOW)
    assert res.alerts == 1 and "Rumor 0," in sent[0]


def test_no_duplicate_alert_same_story(env):
    db, sent, col = env
    col["bei"] = [official_item("BBCA", "Suspensi saham BBCA oleh bursa!", "https://idx.co.id/a")]
    intel.run_intel(NOW)
    col["bei"] = []  # sumber lain memberitakan peristiwa yang sama (dua dokumen BEI = dua peristiwa)
    col["news"] = [IntelItem(kind="berita", source="cnbcid", source_market="IDX", source_url="https://cnbc/b",
                             title="BBCA: Suspensi saham BBCA oleh bursa!!", published_at=NOW,
                             assets=[("IDX", "BBCA")])]
    intel.run_intel(NOW + timedelta(minutes=30))
    assert len(sent) == 1
    assert len(db.items) == 2 and db.items[0].story_id == db.items[1].story_id


def test_one_collector_down_others_continue(env, monkeypatch):
    db, sent, col = env

    def boom(now, client=None):
        raise RuntimeError("BEI meledak")

    monkeypatch.setattr(intel.official, "collect_idx", boom)
    col["news"] = [IntelItem(kind="berita", source="cnbcid", source_market="IDX", source_url="https://cnbc/1",
                             title="Bank Central Asia (BBCA) gagal bayar!", published_at=NOW)]
    res = intel.run_intel(NOW)
    assert res.new == 1 and any("BEI" in f for f in res.failures)
    assert res.alerts == 1  # berita penting tentang aset yang direkomendasikan


def test_cursor_and_since(env, monkeypatch):
    db, sent, col = env
    seen = {}
    monkeypatch.setattr(intel.news, "fetch_news", lambda since, warnings=None, **k: seen.setdefault("since", since) and [])
    intel.run_intel(NOW)
    assert seen["since"] == NOW - timedelta(hours=7)
    assert db.settings["intel_cursor"] == NOW.isoformat()


def test_dry_run_no_writes(env):
    db, sent, col = env
    col["bei"] = [official_item("BBCA", "Suspensi saham!", "https://idx.co.id/1")]
    res = intel.run_intel(NOW, dry_run=True)
    assert db.items == [] and sent == [] and db.settings["intel_cursor"] != NOW.isoformat()
    assert res.alerts == 1


def test_rumor_intel_alert_capped_10_per_day(env, monkeypatch):
    import uuid

    db, sent, col = env
    db.open = set()
    monkeypatch.setattr(intel.prices, "fetch_daily", lambda asset, days=60: spike())
    col["news"] = []
    for i in range(14):
        title = f"Bitcoin {uuid.uuid4().hex} {uuid.uuid4().hex}"
        for src in ("rumor_hi", "rumor_hi2"):
            r = rumor(src, title, f"https://{src}.x/{i}")
            r.source_market = "CRYPTO"
            col["news"].append(r)
    res = intel.run_intel(NOW)
    assert res.alerts == 10 and all("🔎" in s for s in sent)
    assert intel.run_intel(NOW + timedelta(minutes=30)).alerts == 0


def test_dry_run_never_writes_collector_state_or_alerts(env, monkeypatch):
    db, sent, col = env
    writes = []

    class Rec:
        def get(self, key):
            return None

        def set(self, key, value):
            writes.append(("set", key))

        def send(self, text):
            writes.append(("send", text))

        def run(self, job, ok, error):
            writes.append(("run", job))

    monkeypatch.setattr(intel.official, "STATE", Rec())

    def bei(now, client=None):
        intel.official.mark_ok("bei", now)
        intel.official.report_failure("kucoin", "diblokir", now)
        return [official_item("BBCA", "Suspensi saham!", "https://idx.co.id/1")]

    monkeypatch.setattr(intel.official, "collect_idx", bei)
    res = intel.run_intel(NOW, dry_run=True)
    assert res.new == 1
    assert writes == [] and sent == []
    assert isinstance(intel.official.STATE, Rec)  # dipulihkan setelah dry run


def _warnings(sent):
    return [s for s in sent if s.startswith("⚠️")]


def test_step_failures_reported_to_telegram_at_most_every_6h(env, monkeypatch):
    db, sent, col = env

    def boom(now, client=None):
        raise RuntimeError("BEI meledak")

    monkeypatch.setattr(intel.official, "collect_idx", boom)
    intel.run_intel(NOW)
    assert len(_warnings(sent)) == 1 and "BEI" in _warnings(sent)[0]
    intel.run_intel(NOW + timedelta(minutes=30))
    assert len(_warnings(sent)) == 1
    intel.run_intel(NOW + timedelta(hours=7))
    assert len(_warnings(sent)) == 2


class _RecState:
    def __init__(self):
        self.data, self.writes = {}, []

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.writes.append(key)
        self.data[key] = value

    def send(self, text):
        pass

    def run(self, job, ok, error):
        pass


def _bei_marks_ok(monkeypatch):
    def bei(now, client=None):
        intel.official.mark_ok("bei", now)
        return [official_item("BBCA", "Suspensi saham!", "https://idx.co.id/1")]

    monkeypatch.setattr(intel.official, "collect_idx", bei)


def test_save_failure_keeps_all_cursors_and_raises(env, monkeypatch):
    db, sent, col = env
    st = _RecState()
    monkeypatch.setattr(intel.official, "STATE", st)
    _bei_marks_ok(monkeypatch)

    def down(items):
        raise RuntimeError("DB mati")

    db.upsert_intel = down
    before = db.settings["intel_cursor"]
    with pytest.raises(RuntimeError):
        intel.run_intel(NOW)
    assert "intel_last_ok" not in st.writes and db.settings["intel_cursor"] == before
    assert intel.official.STATE is st


def test_collector_cursor_saved_after_successful_save(env, monkeypatch):
    db, sent, col = env
    st = _RecState()
    monkeypatch.setattr(intel.official, "STATE", st)
    _bei_marks_ok(monkeypatch)
    intel.run_intel(NOW)
    assert st.data["intel_last_ok"]["bei"] == NOW.isoformat()


def test_failed_alert_send_is_retried_next_run(env, monkeypatch):
    db, sent, col = env
    col["bei"] = [official_item("BBCA", "Suspensi saham!", "https://idx.co.id/1")]

    def down(text, **k):
        raise RuntimeError("Telegram mati")

    monkeypatch.setattr(intel.telegram, "send", down)
    intel.run_intel(NOW)
    assert db.alerted == [] and not db.settings.get("intel_alerted_keys")
    monkeypatch.setattr(intel.telegram, "send", lambda text, **k: sent.append(text))
    res = intel.run_intel(NOW + timedelta(minutes=30))
    assert res.alerts == 1 and any("Suspensi" in s for s in sent)
    assert intel.run_intel(NOW + timedelta(minutes=60)).alerts == 0


def test_thesis_error_on_one_asset_still_updates_others_and_checks_invalidations(monkeypatch):
    from hedge.agents import thesis

    done, checked = [], []

    def upd(market, symbol, inputs, **k):
        if symbol == "BBCA":
            raise ValueError("data rusak")
        done.append(symbol)

    monkeypatch.setattr(thesis, "inputs_for", lambda m, s: {})
    monkeypatch.setattr(thesis, "update_thesis", upd)
    monkeypatch.setattr(thesis, "check_invalidations", lambda now: checked.append(now) or [])
    it = official_item("BBCA", "x", "https://idx.co.id/z")
    with pytest.raises(RuntimeError):
        intel._thesis_work({("IDX", "BBCA"): [it], ("IDX", "TLKM"): [it]}, NOW)
    assert done == ["TLKM"] and checked == [NOW]


def test_sentiment_alert_gets_recent_and_new_items(env):
    db, sent, collected = env
    db.items.append(official_item("TLKM", "kontrak besar", "https://idx.test/old"))
    collected["bei"].append(official_item("BBCA", "laba naik", "https://idx.test/new"))
    intel.run_intel(NOW)
    titles, keys, dry = db.sentiment_calls[-1]
    assert "BBCA: laba naik" in titles and "TLKM: kontrak besar" in titles
    assert ("IDX", "BBCA") in keys and dry is False


def test_us_form4_accumulation_and_distribution_alerts_outside_watchlist(env):
    db, sent, col = env
    # AAPL tidak ada di open_keys atau user_position_keys, tapi beli insider >= US$250k tetap mengirim alert
    buy_big = IntelItem(
        kind="fakta_resmi", source="sec", source_market="US", source_url="https://sec.gov/1",
        title="AAPL: Form 4 Tim Cook beli", published_at=NOW, assets=[("US", "AAPL")],
        data={"form": "4", "owner": "Tim Cook", "owner_title": "CEO",
              "transactions": [{"code": "P", "shares": 2000, "price": 200}]},
    )
    # Jual kecil < US$2jt pada saham di luar watchlist tidak memicu spam alert
    sell_small = IntelItem(
        kind="fakta_resmi", source="sec", source_market="US", source_url="https://sec.gov/2",
        title="AAPL: Form 4 jual rutin", published_at=NOW, assets=[("US", "AAPL")],
        data={"form": "4", "owner": "VP", "owner_title": "VP",
              "transactions": [{"code": "S", "shares": 1000, "price": 200}]},
    )
    # Jual besar >= US$2jt pada saham di luar watchlist memicu alert distribusi
    sell_big = IntelItem(
        kind="fakta_resmi", source="sec", source_market="US", source_url="https://sec.gov/3",
        title="NVDA: Form 4 Jensen jual", published_at=NOW, assets=[("US", "NVDA")],
        data={"form": "4", "owner": "Jensen Huang", "owner_title": "CEO",
              "transactions": [{"code": "S", "shares": 20000, "price": 150}]},
    )
    col["sec"] = [buy_big, sell_small, sell_big]
    res = intel.run_intel(NOW)
    assert res.alerts == 2
    assert any("Akumulasi orang dalam" in s and "AAPL" in s for s in sent)
    assert any("Distribusi orang dalam" in s and "NVDA" in s for s in sent)
    assert not any("jual rutin" in s for s in sent)
