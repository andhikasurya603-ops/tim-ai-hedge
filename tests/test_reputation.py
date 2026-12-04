from datetime import datetime, timedelta, timezone

from hedge.audit import reputation
from tests.conftest import make_df

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def rumor(id_="r1", source="kanal_x", direction="positif", days_ago=5):
    return {"id": id_, "source": source, "direction": direction,
            "published_at": (NOW - timedelta(days=days_ago)).isoformat(), "assets": [("IDX", "BBCA")]}


class Db:
    def __init__(self, rumors, official):
        self.rumors, self.official = rumors, official
        self.rep, self.marked = {}, {}

    def rumors_unscored(self, since):
        return [r for r in self.rumors if r["id"] not in self.marked]

    def official_for(self, market, symbol, start, end):
        return [o for o in self.official if start <= datetime.fromisoformat(o["published_at"]) <= end]

    def add_reputation(self, source, hits, misses):
        h, m = self.rep.get(source, (0, 0))
        self.rep[source] = (h + hits, m + misses)

    def mark_rumor_scored(self, intel_id, verdict):
        self.marked[intel_id] = verdict


def setup(monkeypatch, rumors, official, df=None):
    d = Db(rumors, official)
    monkeypatch.setattr(reputation, "db", d)
    monkeypatch.setattr(reputation.prices, "fetch_daily", lambda asset, days=60: df)
    return d


def test_rumor_confirmed_increments_hits(monkeypatch):
    off = [{"direction": "positif", "published_at": (NOW - timedelta(days=2)).isoformat()}]
    d = setup(monkeypatch, [rumor()], off)
    out = reputation.update_reputation(NOW - timedelta(days=7), now=NOW)
    assert d.rep == {"kanal_x": (1, 0)} and d.marked == {"r1": "hit"} and out == {"hit": 1, "miss": 0}
    reputation.update_reputation(NOW - timedelta(days=7), now=NOW)  # tidak dihitung dua kali
    assert d.rep == {"kanal_x": (1, 0)}


def test_rumor_denied_by_official_is_miss(monkeypatch):
    off = [{"direction": "negatif", "published_at": (NOW - timedelta(days=2)).isoformat()}]
    d = setup(monkeypatch, [rumor()], off)
    reputation.update_reputation(NOW - timedelta(days=7), now=NOW)
    assert d.rep == {"kanal_x": (0, 1)} and d.marked == {"r1": "miss"}


def test_price_against_2_atr_is_miss_after_window(monkeypatch):
    # rumor positif 20 hari lalu, tanpa fakta resmi; harga turun jauh (> 2 ATR) sesudahnya
    closes = [100.0] * 40 + [100 - 3 * i for i in range(1, 21)]
    df = make_df(closes, start=(NOW - timedelta(days=59)).date().isoformat())
    df.index = df.index.tz_localize("UTC")
    d = setup(monkeypatch, [rumor(days_ago=20)], [], df)
    reputation.update_reputation(NOW - timedelta(days=30), now=NOW)
    assert d.rep == {"kanal_x": (0, 1)} and d.marked == {"r1": "miss"}


def test_unresolved_rumor_waits(monkeypatch):
    d = setup(monkeypatch, [rumor(days_ago=3)], [], None)  # jendela 14 hari belum selesai
    reputation.update_reputation(NOW - timedelta(days=7), now=NOW)
    assert d.rep == {} and d.marked == {}
    d2 = setup(monkeypatch, [rumor(direction="netral", days_ago=20)], [], None)
    reputation.update_reputation(NOW - timedelta(days=30), now=NOW)
    assert d2.rep == {} and d2.marked == {"r1": "netral"}  # rumor tanpa arah tidak dinilai, ditandai selesai
