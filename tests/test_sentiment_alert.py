"""Alert otomatis 'sentimen naik': skor kabar positif 48 jam, rumor tidak pernah cukup sendirian, maks 5/hari."""
from datetime import datetime, timedelta, timezone

from hedge.intel import sentiment_alert as sa
from hedge.intel.normalize import IntelItem
from hedge.models import Asset
from tests.conftest import make_df

NOW = datetime(2026, 12, 3, 3, 0, tzinfo=timezone.utc)  # 10.00 WIB
BY_KEY = {("IDX", "BBCA"): Asset("BBCA", "IDX", "L1", name="Bank Central Asia Tbk"),
          ("IDX", "TLKM"): Asset("TLKM", "IDX", "L1"),
          ("IDX", "ASII"): Asset("ASII", "IDX", "L1"),
          ("CRYPTO", "SOL"): Asset("SOL", "CRYPTO", "MAJOR", venues=["Tokocrypto"]),
          ("CRYPTO", "PEPE"): Asset("PEPE", "CRYPTO", "MICIN", venues=[])}


def it(sym, kind="fakta_resmi", imp="tinggi", direction="positif", market="IDX", story=None, cred=None, n=0):
    return IntelItem(kind=kind, source="bei" if kind == "fakta_resmi" else "kontan", source_market=market,
                     source_url=f"https://x.test/{sym}/{kind}/{n}", title=f"{sym} kabar {kind} {n}",
                     summary=f"ringkasan {n}", published_at=NOW - timedelta(hours=2), fetched_at=NOW - timedelta(hours=2),
                     assets=[(market, sym)], importance=imp, direction=direction, credibility=cred,
                     story_id=story or f"{sym}-{kind}-{n}")


def test_official_positive_qualifies():
    c = sa.candidates([it("BBCA")], BY_KEY)
    assert [x.key for x in c] == [("IDX", "BBCA")] and c[0].score == 3


def test_rumor_alone_never_qualifies():
    items = [it("BBCA", kind="rumor", cred=0.9, n=i) for i in range(10)]
    assert sa.candidates(items, BY_KEY) == []


def test_negative_news_offsets():
    items = [it("BBCA", kind="berita", n=1), it("BBCA", imp="sedang", n=2),
             it("BBCA", kind="berita", direction="negatif", n=3)]
    assert sa.candidates(items, BY_KEY) == []


def test_same_story_counted_once_and_unbuyable_coin_skipped():
    items = [it("TLKM", kind="berita", story="s1", n=1), it("TLKM", kind="berita", story="s1", n=2),
             it("PEPE", market="CRYPTO", n=3), it("PEPE", market="CRYPTO", kind="berita", n=4)]
    assert sa.candidates(items, BY_KEY) == []


def test_several_news_add_up():
    items = [it("SOL", market="CRYPTO", kind="berita", n=i) for i in range(2)] + \
            [it("SOL", market="CRYPTO", kind="onchain", imp="sedang", n=9)]
    c = sa.candidates(items, BY_KEY)
    assert c[0].key == ("CRYPTO", "SOL") and c[0].score == 5


class State:
    def __init__(self, data=None):
        self.data = data or {}
        self.sent = []

    def get(self, k):
        return self.data.get(k)

    def set(self, k, v):
        self.data[k] = v

    def send(self, text):
        self.sent.append(text)


def _up(*a, **k):
    closes = [100.0] * 30 + [101, 102, 103, 104, 106]
    return make_df(closes, volumes=[1e6] * 34 + [3e6])


def _run(state, items, now=NOW):
    return sa.run(now, items, BY_KEY, get=state.get, set_=state.set, send=state.send, fetch=_up)


def test_alert_text_reasons_price_and_disclaimer():
    st = State()
    _run(st, [it("BBCA"), it("BBCA", kind="berita", n=2)])
    assert len(st.sent) == 1
    t = st.sent[0]
    assert t.startswith("📈 <b>Sentimen naik: BBCA</b>")
    assert "BBCA kabar fakta_resmi 0" in t and "BBCA kabar berita 2" in t and "https://x.test/BBCA" in t
    assert "Harga 5 hari +" in t and "volume 3× rata-rata 20 hari" in t
    assert "/cek BBCA" in t and "Bukan rekomendasi" in t
    assert st.data["sentiment_alerts"]["n"] == 1


def test_daily_cap_per_run_cap_and_cooldown():
    items = [it(s) for s in ("BBCA", "TLKM", "ASII")]
    st = State({"sentiment_alerts": {"date": "2026-12-03", "n": 3, "last": {}}})
    _run(st, items)
    assert len(st.sent) == 2  # maks 2 per job, total 5 per hari
    _run(st, items)
    assert len(st.sent) == 2  # jatah harian habis
    st2 = State({"sentiment_alerts": {"date": "2026-12-02", "n": 5,
                                      "last": {"IDX|BBCA": (NOW - timedelta(days=1)).isoformat()}}})
    _run(st2, [it("BBCA")])
    assert st2.sent == []  # hari baru, tapi BBCA masih masa jeda 3 hari


def test_quiet_hours_and_dry_run():
    st = State()
    _run(st, [it("BBCA")], now=datetime(2026, 12, 3, 16, 0, tzinfo=timezone.utc))  # 23.00 WIB
    assert st.sent == []
    out = sa.run(NOW, [it("BBCA")], BY_KEY, get=st.get, set_=st.set, send=st.send, fetch=_up, dry_run=True)
    assert len(out) == 1 and st.sent == [] and "sentiment_alerts" not in st.data


def test_send_failure_reported_and_not_counted():
    st = State()
    fails = []

    def boom(text):
        raise RuntimeError("telegram mati")

    sa.run(NOW, [it("BBCA")], BY_KEY, get=st.get, set_=st.set, send=boom, fetch=_up, failures=fails)
    assert fails == ["Kirim alert sentimen: RuntimeError"] and "sentiment_alerts" not in st.data


def test_old_items_ignored():
    old = it("BBCA")
    old.published_at = old.fetched_at = NOW - timedelta(hours=60)
    assert sa.candidates([old], BY_KEY, now=NOW) == []
