import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from hedge.intel import official
from hedge.intel.normalize import make_hash

FX = Path(__file__).parent / "fixtures" / "official"
NOW = datetime(2026, 12, 3, 16, 0, tzinfo=timezone.utc)


class State:
    """Pengganti settings DB untuk tes."""

    def __init__(self):
        self.data = {}
        self.sent = []
        self.runs = []

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value

    def send(self, text):
        self.sent.append(text)

    def run(self, job, ok, error):
        self.runs.append((job, ok, error))


@pytest.fixture
def st(monkeypatch):
    s = State()
    monkeypatch.setattr(official, "STATE", s)
    monkeypatch.setattr(official, "_sleep", lambda sec: None)
    return s


def transport(handler, seen):
    def h(req):
        seen.append(str(req.url))
        return handler(req)

    return httpx.Client(transport=httpx.MockTransport(h))


def test_hash_strips_tracking_params():
    a = make_hash("https://WWW.IDX.co.id/x/y/?utm_source=t&id=5&fbclid=abc#top")
    b = make_hash("https://idx.co.id/x/y?id=5")
    assert a == b
    assert make_hash("https://idx.co.id/x/y?id=6") != b


def test_idx_disclosure_parses_code_and_title(st):
    body = (FX / "idx_announcement.json").read_text(encoding="utf-8")
    seen = []
    c = transport(lambda r: httpx.Response(200, text=body, headers={"content-type": "application/json"}), seen)
    items = official.idx_disclosures(datetime(2026, 12, 1, tzinfo=timezone.utc), client=c)
    assert items, "harus ada item"
    first = items[0]
    assert first.kind == "fakta_resmi" and first.source == "bei" and first.source_market == "IDX"
    assert first.assets == [("IDX", "MKNT")]
    assert first.title.startswith("MKNT: Corporate Secretary")
    assert first.source_url.endswith(".pdf") and "idx.co.id" in first.source_url
    assert first.published_at == datetime(2026, 12, 3, 15, 20, 13, tzinfo=timezone.utc)  # 22.20.13 WIB
    own = [i for i in items if i.assets == [("IDX", "SMKM")]][0]
    assert own.data and own.data.get("jenis") == "kepemilikan"
    assert all(h.startswith("https://www.idx.id/") for h in seen)


def test_idx_never_falls_back_to_media(st, monkeypatch):
    monkeypatch.setenv("IDX_RELAY_URLS", "https://relay.example.supabase.co/functions/v1/idx-relay")
    monkeypatch.setenv("IDX_RELAY_SECRET", "s")
    seen = []
    c = transport(lambda r: httpx.Response(403, text="<html>Just a moment...</html>"), seen)
    assert official.idx_disclosures(datetime(2026, 12, 1, tzinfo=timezone.utc), client=c) == []
    hosts = {httpx.URL(u).host for u in seen}
    assert hosts <= {"www.idx.id", "www.idx.co.id", "relay.example.supabase.co"}, hosts
    assert "relay.example.supabase.co" in hosts
    relayed = [u for u in seen if "relay.example" in u]
    assert all("idx.id" in httpx.URL(u).params["url"] or "idx.co.id" in httpx.URL(u).params["url"] for u in relayed)


def test_idx_relay_used_when_direct_blocked(st, monkeypatch):
    monkeypatch.setenv("IDX_RELAY_URLS", "https://relay.example.supabase.co/functions/v1/idx-relay")
    monkeypatch.setenv("IDX_RELAY_SECRET", "rahasia")
    body = (FX / "idx_announcement.json").read_text(encoding="utf-8")
    headers = []

    def h(req):
        if req.url.host == "relay.example.supabase.co":
            headers.append(req.headers.get("x-relay-secret"))
            return httpx.Response(200, text=body, headers={"content-type": "application/json"})
        return httpx.Response(403, text="blocked")

    items = official.idx_disclosures(datetime(2026, 12, 1, tzinfo=timezone.utc), client=transport(h, []))
    assert items and headers and set(headers) == {"rahasia"}


def test_blocked_source_returns_empty_and_warns_once_per_6h(st):
    c = transport(lambda r: httpx.Response(403, text="blocked"), [])
    since = datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert official.collect_idx(NOW, client=c) == []
    assert official.collect_idx(NOW + timedelta(hours=2), client=c) == []
    assert len(st.sent) == 1 and "BEI" in st.sent[0]
    assert official.collect_idx(NOW + timedelta(hours=6, minutes=1), client=c) == []
    assert len(st.sent) == 2
    assert all(ok is False for _, ok, _ in st.runs) and st.runs[0][0] == "intel:bei"
    del since


def test_idx_backfill_since_last_success(st):
    st.set("intel_last_ok", {"bei": (NOW - timedelta(days=2)).isoformat()})
    assert official.backfill_since("bei", NOW) == NOW - timedelta(days=2) - official.BACKFILL_OVERLAP
    st.set("intel_last_ok", {"bei": (NOW - timedelta(days=30)).isoformat()})
    assert official.backfill_since("bei", NOW) == NOW - timedelta(days=7)
    st.set("intel_last_ok", {})
    assert official.backfill_since("bei", NOW) == NOW - timedelta(days=7)

    body = (FX / "idx_announcement.json").read_text(encoding="utf-8")
    seen = []
    c = transport(lambda r: httpx.Response(200, text=body, headers={"content-type": "application/json"}), seen)
    st.set("intel_last_ok", {"bei": (NOW - timedelta(days=2)).isoformat()})
    items = official.collect_idx(NOW, client=c)
    assert items
    assert httpx.URL(seen[0]).params["dateFrom"] == "20261201"
    assert st.get("intel_last_ok")["bei"] == NOW.isoformat()


def sec_handler(req):
    u = str(req.url)
    if u.endswith("company_tickers.json"):
        return httpx.Response(200, json={"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}})
    if "submissions/CIK0000320193.json" in u:
        return httpx.Response(200, text=(FX / "sec_submissions_aapl.json").read_text())
    if u.endswith("/form4.xml"):
        return httpx.Response(200, text=(FX / "sec_form4.xml").read_text())
    if "getcurrent" in u:
        return httpx.Response(200, text="<feed xmlns='http://www.w3.org/2005/Atom'></feed>")
    return httpx.Response(404)


def test_sec_filing_maps_form4_to_ticker(st, monkeypatch, tmp_path):
    monkeypatch.setenv("SEC_USER_AGENT", "Tim AI Hedge andhika@example.com")
    monkeypatch.setattr(official, "SEC_CACHE", tmp_path / "sec_tickers.json")
    seen = []
    items = official.sec_filings({"AAPL"}, datetime(2026, 11, 28, tzinfo=timezone.utc), client=transport(sec_handler, seen))
    f4 = [i for i in items if i.data and i.data.get("form") == "4"]
    assert len(f4) == 1
    it = f4[0]
    assert it.assets == [("US", "AAPL")] and it.kind == "fakta_resmi" and it.source == "sec"
    tx = it.data["transactions"]
    assert tx[0]["code"] == "S" and tx[0]["shares"] == 55000 and tx[0]["price"] == pytest.approx(349.38)
    assert tx[0]["value"] == pytest.approx(55000 * 349.38)
    assert it.source_url.startswith("https://www.sec.gov/Archives/edgar/data/320193/000114036126046128/")
    assert not any(i.data and i.data.get("form") == "144" for i in items)


def test_sec_current_feed_maps_issuer_cik(st, monkeypatch, tmp_path):
    monkeypatch.setenv("SEC_USER_AGENT", "Tim AI Hedge andhika@example.com")
    monkeypatch.setattr(official, "SEC_CACHE", tmp_path / "sec_tickers.json")
    atom = (FX / "sec_current_4.atom").read_text(encoding="latin-1")

    def h(req):
        u = str(req.url)
        if u.endswith("company_tickers.json"):
            return httpx.Response(200, json={"0": {"cik_str": 916789, "ticker": "HELE", "title": "Helen of Troy"}})
        if "getcurrent" in u:
            return httpx.Response(200, text=atom if "type=4" in u else "<feed xmlns='http://www.w3.org/2005/Atom'></feed>")
        return httpx.Response(404)

    items = official.sec_filings(set(), datetime(2026, 12, 2, tzinfo=timezone.utc), universe={"HELE"},
                                 client=transport(h, []))
    assert items and all(i.assets == [("US", "HELE")] for i in items)
    accs = [i.data["accession"] for i in items]
    assert len(accs) == len(set(accs))  # satu item per filing (entri Reporting/Issuer tidak dobel)


def test_sec_user_agent_required(st, monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    seen = []
    assert official.sec_filings({"AAPL"}, datetime(2026, 11, 28, tzinfo=timezone.utc),
                                client=transport(sec_handler, seen)) == []
    assert seen == []
    assert st.sent and "SEC_USER_AGENT" in st.sent[0]


def test_kucoin_announcements_since(st):
    body = (FX / "kucoin_announcements.json").read_text()
    items = official.kucoin_announcements(datetime(2026, 12, 1, tzinfo=timezone.utc),
                                          client=transport(lambda r: httpx.Response(200, text=body), []))
    assert [i.title for i in items] == ["KuCoin Will List Example Token (EXM) in the Spot Trading"]
    assert items[0].kind == "fakta_resmi" and items[0].source_market == "CRYPTO"


def test_listing_diff_creates_items_only_after_first_snapshot(st):
    cur = {"Pintu": {"BTC", "ETH"}, "Tokocrypto": {"BTC"}}
    assert official.listing_changes(cur, NOW) == []  # snapshot pertama: simpan saja
    cur2 = {"Pintu": {"BTC", "ETH", "NEWC"}, "Tokocrypto": {"BTC"}}
    items = official.listing_changes(cur2, NOW)
    assert len(items) == 1
    assert items[0].assets == [("CRYPTO", "NEWC")] and "Pintu" in items[0].title
    assert items[0].data == {"jenis": "listing_baru", "exchange": "Pintu", "symbol": "NEWC"}
    assert official.listing_changes(cur2, NOW) == []


def test_coin_missing_one_run_is_not_new_when_it_returns(st):
    official.listing_changes({"Pintu": {"BTC", "ETH", "SOL"}}, NOW)
    assert official.listing_changes({"Pintu": {"BTC", "ETH"}}, NOW) == []  # SOL hilang sekali (halaman terpotong)
    assert official.listing_changes({"Pintu": {"BTC", "ETH", "SOL"}}, NOW) == []


def _idx_json(n, total):
    base = json.loads((FX / "idx_announcement.json").read_text(encoding="utf-8"))
    rep = base["Replies"][0]
    reps = []
    for i in range(n):
        r = json.loads(json.dumps(rep))
        r["pengumuman"]["JudulPengumuman"] = f"Pengumuman nomor {i}"
        r["pengumuman"]["TglPengumuman"] = (NOW - timedelta(hours=1)).astimezone(official.WIB).strftime("%Y-%m-%dT%H:%M:%S")
        for a in r.get("attachments") or []:
            a["FullSavePath"] = f"https://idx.co.id/f{i}.pdf"
        reps.append(r)
    return {"ResultCount": total, "Replies": reps}


def test_idx_truncated_backfill_warns_and_keeps_cursor(st):
    last = (NOW - timedelta(days=3)).isoformat()
    st.set("intel_last_ok", {"bei": last})
    c = transport(lambda r: httpx.Response(200, json=_idx_json(official.IDX_PAGE, 100_000)), [])
    items = official.collect_idx(NOW, client=c)
    assert len(items) == official.IDX_PAGE * official.IDX_MAX_PAGES
    assert st.get("intel_last_ok")["bei"] == last
    assert st.sent and "terpotong" in st.sent[0]


def test_idx_unexpected_shape_is_failure_not_empty_success(st):
    last = (NOW - timedelta(days=1)).isoformat()
    st.set("intel_last_ok", {"bei": last})
    c = transport(lambda r: httpx.Response(200, json={"pesan": "format baru"}), [])
    assert official.collect_idx(NOW, client=c) == []
    assert st.get("intel_last_ok")["bei"] == last and st.sent
