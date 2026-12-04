"""Relai Supabase untuk sumber yang memblokir IP runner GitHub (Tokocrypto 451 dari AS)."""
import httpx
import pytest

from hedge.data import listings, prices, relay

SYMBOLS = {"code": 0, "data": {"list": [
    {"symbol": "BTC_IDR", "baseAsset": "BTC", "quoteAsset": "IDR", "spotTradingEnable": 1},
    {"symbol": "ETH_USDT", "baseAsset": "ETH", "quoteAsset": "USDT", "spotTradingEnable": 1},
    {"symbol": "OLD_USDT", "baseAsset": "OLD", "quoteAsset": "USDT", "spotTradingEnable": 0},
]}}


@pytest.fixture
def relay_env(monkeypatch):
    monkeypatch.setenv("IDX_RELAY_SECRET", "rahasia")
    monkeypatch.setenv("IDX_RELAY_URLS", "https://r1.supabase.co/functions/v1/idx-relay")


def _transport(direct_status: int, seen: list):
    def handler(req: httpx.Request):
        seen.append(req)
        if req.url.host == "r1.supabase.co":
            if req.headers.get("x-relay-secret") != "rahasia":
                return httpx.Response(401)
            target = httpx.URL(req.url.params["url"])
            if target.path == "/open/v1/common/symbols":
                return httpx.Response(200, json=SYMBOLS)
            return httpx.Response(200, json=[[1764288000000, "1", "2", "0.5", "1.5", "10"]])
        if direct_status != 200:
            return httpx.Response(direct_status, text="Unavailable For Legal Reasons")
        return httpx.Response(200, json=SYMBOLS)
    return httpx.MockTransport(handler)


def test_symbols_direct_without_relay(relay_env):
    seen = []
    c = httpx.Client(transport=_transport(200, seen))
    assert listings._tokocrypto(client=c) == {"BTC", "ETH"}  # OLD tidak aktif
    assert [r.url.host for r in seen] == ["www.tokocrypto.com"]


def test_symbols_via_relay_when_451(relay_env):
    seen = []
    c = httpx.Client(transport=_transport(451, seen))
    assert listings._tokocrypto(client=c) == {"BTC", "ETH"}
    assert [r.url.host for r in seen] == ["www.tokocrypto.com", "r1.supabase.co"]
    assert httpx.URL(seen[1].url.params["url"]).host == "www.tokocrypto.com"


def test_blocked_without_relay_raises(monkeypatch):
    monkeypatch.delenv("IDX_RELAY_SECRET", raising=False)
    monkeypatch.delenv("IDX_RELAY_URLS", raising=False)
    c = httpx.Client(transport=_transport(451, []))
    with pytest.raises(relay.Blocked):
        listings._tokocrypto(client=c)


def test_relay_refuses_unknown_host(relay_env):
    seen = []
    c = httpx.Client(transport=_transport(451, seen))
    with pytest.raises(relay.Blocked):
        relay.get_json("https://evil.example.com/x", client=c)
    assert all(r.url.host != "r1.supabase.co" for r in seen)


def test_idr_bases_and_klines_via_relay(relay_env, monkeypatch):
    seen = []
    t = _transport(451, seen)
    monkeypatch.setattr(prices, "_http", lambda: httpx.Client(transport=t))
    prices._toko_idr_bases.cache_clear()
    try:
        assert prices._toko_idr_bases() == frozenset({"BTC"})
    finally:
        prices._toko_idr_bases.cache_clear()
    monkeypatch.setattr(prices, "STALE_AFTER", __import__("datetime").timedelta(days=36500))
    df = prices._toko_ohlcv("BTC", "1d", 5)
    assert df is not None and float(df["close"].iloc[-1]) == 1.5
    kl = [r for r in seen if r.url.host == "r1.supabase.co" and "klines" in r.url.params["url"]]
    assert httpx.URL(kl[0].url.params["url"]).params["symbol"] == "BTCIDR"


def test_relay_host_lists_match_python():
    """Host yang boleh direlai sama di Python, fungsi Supabase, dan Worker Cloudflare."""
    import re
    from pathlib import Path

    from hedge.data import relay

    root = Path(__file__).resolve().parents[1]
    ts = (root / "supabase/functions/idx-relay/index.ts").read_text(encoding="utf-8")
    ts_hosts = set(re.findall(r'^\s*"([a-z0-9.-]+)":', ts.split("const REFERER")[1].split("};")[0], re.M))
    worker = (root / "relay/cloudflare-worker.js").read_text(encoding="utf-8")
    w_hosts = set(re.findall(r'^\s*"([a-z0-9.-]+)":', worker.split("const REFERER")[1].split("};")[0], re.M))
    assert ts_hosts == set(relay.RELAY_HOSTS)
    assert w_hosts == set(relay.RELAY_HOSTS)
