from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from hedge.intel import news, official
from hedge.intel.sources import Source, load_sources

FX = Path(__file__).parent / "fixtures" / "news"
SINCE = datetime(2026, 12, 1, tzinfo=timezone.utc)


class _State:
    def __init__(self):
        self.data, self.sent = {}, []

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def send(self, text):
        self.sent.append(text)

    def run(self, job, ok, error):
        pass


@pytest.fixture(autouse=True)
def st(monkeypatch):
    s = _State()
    monkeypatch.setattr(official, "STATE", s)
    return s


def client_for(mapping, seen=None):
    def h(req):
        if seen is not None:
            seen.append(str(req.url))
        for key, resp in mapping.items():
            if key in str(req.url):
                return resp() if callable(resp) else resp
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(h))


def test_sources_yaml_valid():
    srcs = load_sources()
    ids = [s.id for s in srcs]
    assert len(ids) == len(set(ids))
    assert {s.type for s in srcs} >= {"rss", "reddit", "telegram_public", "cryptopanic"}
    assert all(0 <= s.prior <= 1 for s in srcs)
    assert any(s.default_kind == "rumor" for s in srcs)
    assert {s.market for s in srcs if s.market} >= {"IDX", "US", "CRYPTO"}


NEW_FREE_FEEDS = {"gnews_ihsg", "gnews_kripto", "detik_finance", "kontan_investasi", "liputan6_bisnis",
                  "okezone_ekonomi", "blockchainmedia_id", "theblock",
                  "bitcoinmagazine", "seekingalpha_currents", "nasdaq_stocks"}


def test_new_free_feeds_listed():
    """Feed gratis yang lolos uji 4 Desember 2026 (docs/riset-sumber-data.md)."""
    by_id = {s.id: s for s in load_sources()}
    assert NEW_FREE_FEEDS <= set(by_id)
    for sid in NEW_FREE_FEEDS:
        s = by_id[sid]
        assert s.type == "rss" and s.url.startswith("https://") and s.market and s.default_kind == "berita"


def test_rss_item_normalized():
    src = Source(id="cnbcid", type="rss", url="https://www.cnbcindonesia.com/market/rss", market="IDX",
                 default_kind="berita", prior=0.7)
    body = (FX / "cnbcid.xml").read_bytes()
    c = client_for({"cnbcindonesia": httpx.Response(200, content=body)})
    items = news.fetch_news(SINCE, client=c, sources=[src])
    assert len(items) == 3
    it = items[0]
    assert it.kind == "berita" and it.source == "cnbcid" and it.source_market == "IDX"
    assert it.title == "Direktur Utama dan Komisaris Paperocks Indonesia (PPRI) Kompak Mundur"
    assert it.source_url.startswith("https://www.cnbcindonesia.com/market/")
    assert it.published_at == datetime(2026, 12, 3, 13, 3, 28, tzinfo=timezone.utc)
    assert "<img" not in it.summary and "Paperocks" in it.summary


def test_rss_old_items_filtered():
    src = Source(id="cnbcid", type="rss", url="https://www.cnbcindonesia.com/market/rss", market="IDX",
                 default_kind="berita", prior=0.7)
    c = client_for({"cnbcindonesia": httpx.Response(200, content=(FX / "cnbcid.xml").read_bytes())})
    assert news.fetch_news(datetime(2027, 1, 1, tzinfo=timezone.utc), client=c, sources=[src]) == []


def test_reddit_skipped_without_credentials(monkeypatch):
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)
    monkeypatch.delenv("REDDIT_CLIENT_SECRET", raising=False)
    seen = []
    src = Source(id="r_wsb", type="reddit", name="wallstreetbets", market="US", default_kind="rumor", prior=0.25)
    warnings: list[str] = []
    assert news.fetch_news(SINCE, client=client_for({}, seen), sources=[src], warnings=warnings) == []
    assert seen == []
    assert warnings and "Reddit" in warnings[0]


def test_reddit_with_credentials(monkeypatch):
    monkeypatch.setenv("REDDIT_CLIENT_ID", "id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "sec")
    listing = {"data": {"children": [{"data": {
        "title": "$GME to the moon, rumor of buyout", "selftext": "hear say", "permalink": "/r/wallstreetbets/comments/abc/x/",
        "created_utc": 1796300000, "score": 120}}]}}
    c = client_for({"access_token": httpx.Response(200, json={"access_token": "tok"}),
                    "oauth.reddit.com": httpx.Response(200, json=listing)})
    src = Source(id="r_wsb", type="reddit", name="wallstreetbets", market="US", default_kind="rumor", prior=0.25)
    items = news.fetch_news(SINCE, client=c, sources=[src])
    assert len(items) == 1 and items[0].kind == "rumor"
    assert items[0].source_url == "https://www.reddit.com/r/wallstreetbets/comments/abc/x"


def test_telegram_public_preview_parsed():
    src = Source(id="tg_watcherguru", type="telegram_public", name="WatcherGuru", market="CRYPTO",
                 default_kind="rumor", prior=0.35)
    c = client_for({"t.me/s/WatcherGuru": httpx.Response(200, text=(FX / "tg_watcherguru.html").read_text("utf-8"))})
    items = news.fetch_news(SINCE, client=c, sources=[src])
    assert len(items) == 3
    last = items[-1]
    assert last.source_url == "https://t.me/WatcherGuru/16504"
    assert last.title.startswith("JUST IN: Spot Bitcoin ETF volume")
    assert last.published_at == datetime(2026, 12, 3, 15, 42, 43, tzinfo=timezone.utc)
    assert last.kind == "rumor"


def test_cryptopanic_skipped_without_token(monkeypatch):
    monkeypatch.delenv("CRYPTOPANIC_TOKEN", raising=False)
    seen = []
    src = Source(id="cryptopanic", type="cryptopanic", market="CRYPTO", default_kind="berita", prior=0.5)
    assert news.fetch_news(SINCE, client=client_for({}, seen), sources=[src]) == []
    assert seen == []


def test_one_source_failing_does_not_stop_others():
    good = Source(id="cnbcid", type="rss", url="https://www.cnbcindonesia.com/market/rss", market="IDX",
                  default_kind="berita", prior=0.7)
    bad = Source(id="mati", type="rss", url="https://mati.example.com/rss", market="US", default_kind="berita", prior=0.5)
    c = client_for({"cnbcindonesia": httpx.Response(200, content=(FX / "cnbcid.xml").read_bytes()),
                    "mati.example": httpx.Response(500)})
    warnings: list[str] = []
    items = news.fetch_news(SINCE, client=c, sources=[bad, good], warnings=warnings)
    assert len(items) == 3 and any("mati" in w for w in warnings)


def test_dead_source_reported_after_consecutive_failures(st):
    good = Source(id="cnbcid", type="rss", url="https://www.cnbcindonesia.com/market/rss", market="IDX",
                  default_kind="berita", prior=0.7)
    bad = Source(id="mati", type="rss", url="https://mati.example.com/rss", market="US", default_kind="berita", prior=0.5)
    c = client_for({"cnbcindonesia": httpx.Response(200, content=(FX / "cnbcid.xml").read_bytes()),
                    "mati.example": httpx.Response(500)})
    for _ in range(news.FAIL_ALERT_AFTER - 1):
        news.fetch_news(SINCE, client=c, sources=[bad, good])
    assert st.sent == []
    news.fetch_news(SINCE, client=c, sources=[bad, good])
    assert len(st.sent) == 1 and "mati" in st.sent[0]
    assert st.data["news_fail_streak"] == {"mati": news.FAIL_ALERT_AFTER}


def test_failure_streak_resets_on_success(st):
    src = Source(id="cnbcid", type="rss", url="https://www.cnbcindonesia.com/market/rss", market="IDX",
                 default_kind="berita", prior=0.7)
    st.data["news_fail_streak"] = {"cnbcid": 3}
    c = client_for({"cnbcindonesia": httpx.Response(200, content=(FX / "cnbcid.xml").read_bytes())})
    news.fetch_news(SINCE, client=c, sources=[src])
    assert st.data["news_fail_streak"] == {}
