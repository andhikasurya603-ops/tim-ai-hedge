"""Berita per kode aset dari Google News RSS (gratis), digabung ke intel 7 hari."""
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx

from hedge.intel import symbol_news
from hedge.intel.normalize import IntelItem
from hedge.intel.symbol_news import fetch as real_fetch  # conftest mengganti symbol_news.fetch
from hedge.models import Asset

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
RSS = """<?xml version="1.0"?><rss><channel>
<item><title>BBCA cetak laba rekor - Kontan</title><link>https://news.google.com/rss/articles/a1</link>
<pubDate>Thu, 03 Dec 2026 10:00:00 GMT</pubDate><description>laba naik</description></item>
<item><title>Berita lama BBCA - Detik</title><link>https://news.google.com/rss/articles/a0</link>
<pubDate>Mon, 01 Jan 2024 10:00:00 GMT</pubDate></item>
</channel></rss>"""


def _q(asset):
    return parse_qs(urlparse(symbol_news.query_url(asset)).query)


def test_query_per_market():
    q = _q(Asset(symbol="BBCA", market="IDX", tier="L1", name="Bank Central Asia Tbk."))
    assert q["q"] == ['"BBCA" saham when:7d'] and q["hl"] == ["id"] and q["gl"] == ["ID"]
    q = _q(Asset(symbol="NVDA", market="US", tier="L1", name="NVIDIA Corporation"))
    assert q["q"] == ['"NVDA" stock when:7d'] and q["gl"] == ["US"]
    q = _q(Asset(symbol="SOL", market="CRYPTO", tier="MAJOR", name="Solana"))
    assert q["q"] == ['"Solana" crypto when:7d']


def test_short_us_ticker_uses_company_name():
    q = _q(Asset(symbol="T", market="US", tier="L1", name="AT&T Inc."))
    assert q["q"] == ['"AT&T Inc." stock when:7d']


def test_fetch_tags_asset_and_drops_old():
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=RSS.encode())))
    a = Asset(symbol="BBCA", market="IDX", tier="L1", name="Bank Central Asia Tbk.")
    items = real_fetch(a, NOW - timedelta(days=7), client=c)
    assert [i.title for i in items] == ["BBCA cetak laba rekor - Kontan"]
    it = items[0]
    assert it.source == "gnews_emiten" and it.kind == "berita" and it.assets == [("IDX", "BBCA")]


def test_merge_dedupes_by_url_and_title():
    old = IntelItem(kind="berita", source="kontan_investasi", source_url="https://kontan.co.id/x",
                    title="BBCA cetak laba rekor")
    new = [IntelItem(kind="berita", source="gnews_emiten", source_url="https://news.google.com/a1",
                     title="BBCA cetak laba rekor - Kontan"),
           IntelItem(kind="berita", source="gnews_emiten", source_url="https://news.google.com/a2",
                     title="BBCA bagi dividen - Detik")]
    merged = symbol_news.merge([old], new)
    assert [i.title for i in merged] == ["BBCA cetak laba rekor", "BBCA bagi dividen - Detik"]


def test_merge_and_top_intel_dedup_near_identical_title_and_body():
    from hedge.agents.thesis import top_intel

    a = IntelItem(kind="berita", source="detik", source_url="https://detik.com/1",
                  title="Bitcoin tembus level tertinggi baru didorong arus masuk ETF spot AS - Detik",
                  summary="Arus dana ETF spot Bitcoin mencatat rekor pembelian institusi selama sepekan terakhir.",
                  published_at=NOW, importance="tinggi")
    b = IntelItem(kind="berita", source="kontan", source_url="https://kontan.co.id/2",
                  title="Bitcoin cetak level tertinggi baru didorong arus masuk ETF spot AS - Kontan",
                  summary="Berita pasar crypto hari ini.", published_at=NOW - timedelta(minutes=5))
    c = IntelItem(kind="berita", source="coindesk", source_url="https://coindesk.com/3",
                  title="Kabar kripto sore ini",
                  summary="Arus dana ETF spot Bitcoin mencatat rekor pembelian institusi selama sepekan terakhir!",
                  published_at=NOW - timedelta(minutes=10))
    assert len(symbol_news.merge([a], [b, c])) == 1
    assert len(top_intel([c, b, a])) == 1


def test_enrich_caps_and_fails_soft(monkeypatch):
    calls = []

    def fake(asset, since, client=None):
        calls.append(asset.symbol)
        if asset.symbol == "BAD":
            raise RuntimeError("x")
        return [IntelItem(kind="berita", source="gnews_emiten", source_url=f"https://g/{asset.symbol}",
                          title=f"{asset.symbol} naik", assets=[asset.key])]

    monkeypatch.setattr(symbol_news, "fetch", fake)
    monkeypatch.setattr(symbol_news, "MAX_ASSETS", 2)
    assets = [Asset(symbol=s, market="IDX", tier="L1") for s in ("BAD", "BBCA", "TLKM")]
    intel_by = {a.key: [] for a in assets}
    symbol_news.enrich(intel_by, assets, NOW - timedelta(days=7))
    assert calls == ["BAD", "BBCA"]
    assert [i.title for i in intel_by[("IDX", "BBCA")]] == ["BBCA naik"] and intel_by[("IDX", "TLKM")] == []
