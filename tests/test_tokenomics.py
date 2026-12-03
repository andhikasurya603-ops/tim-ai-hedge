from datetime import datetime, timedelta, timezone

import httpx
import pytest

from hedge.agents import tokenomics as tk

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)
COIN = {
    "id": "aptos", "symbol": "apt", "name": "Aptos", "description": {"en": "Layer 1 blockchain."},
    "links": {"whitepaper": "https://aptos.dev/whitepaper.pdf"},
    "market_data": {"circulating_supply": 600_000_000.0, "total_supply": 1_100_000_000.0, "max_supply": None,
                    "fully_diluted_valuation": {"usd": 5_500_000_000}, "market_cap": {"usd": 3_000_000_000}},
}
AI = {"utility": "gas & staking", "supply_notes": "inflasi staking", "distribution": "komunitas besar",
      "team": "ex-Meta", "audit": "beberapa audit", "red_flags": ["unlock investor"], "score": 6}


@pytest.fixture
def env(monkeypatch):
    calls = {"ai": [], "cache": {}}
    monkeypatch.setattr(tk, "coingecko_id", lambda symbol: "aptos")
    monkeypatch.setattr(tk, "coin_data", lambda cid: COIN)
    monkeypatch.setattr(tk, "cache_get", lambda symbol: calls["cache"].get(symbol))
    monkeypatch.setattr(tk, "cache_put", lambda symbol, view: calls["cache"].__setitem__(symbol, (view, NOW)))

    def fake_ask(system, user, schema, client=None):
        calls["ai"].append(user)
        return schema(**AI)

    monkeypatch.setattr(tk, "ask_json", fake_ask)
    return calls


def test_supply_numbers_come_from_data_not_ai(env, monkeypatch):
    monkeypatch.setattr(tk, "whitepaper_text", lambda url: ("Tokenomics: total 1 miliar", True))
    v = tk.tokenomics_view("APT", job="cek", now=NOW)
    assert v.data == {"circulating": 600_000_000.0, "total": 1_100_000_000.0, "max": None,
                      "fdv_usd": 5_500_000_000, "mcap_usd": 3_000_000_000, "fdv_mcap": pytest.approx(1.8333, rel=1e-3)}
    assert v.score == 6 and v.whitepaper_used is True
    assert not ({"circulating", "total", "max", "data", "whitepaper_used"} & set(tk.TokenomicsAI.model_fields))


def test_dead_whitepaper_link_still_returns_view(env, monkeypatch):
    def h(req):
        return httpx.Response(404)

    monkeypatch.setattr(tk, "_client", lambda: httpx.Client(transport=httpx.MockTransport(h)))
    v = tk.tokenomics_view("APT", job="cek", now=NOW)
    assert v.whitepaper_used is False and v.utility == "gas & staking" and v.data["circulating"] == 600_000_000.0


def test_long_pdf_truncated_to_limit():
    body = "Pendahuluan panjang. " * 5000 + "\n\nTOKENOMICS\nAlokasi: tim 20%, investor 15%, vesting 4 tahun.\n"
    out = tk.extract(body)
    assert len(out) <= tk.WP_LIMIT
    assert "vesting 4 tahun" in out
    assert out.index("vesting 4 tahun") < 5000  # bagian tokenomics didahulukan


def test_pdf_reader_used_for_pdf(env, monkeypatch):
    seen = {}

    def h(req):
        return httpx.Response(200, content=b"%PDF-1.4 fake", headers={"content-type": "application/pdf"})

    monkeypatch.setattr(tk, "_client", lambda: httpx.Client(transport=httpx.MockTransport(h)))
    monkeypatch.setattr(tk, "_pdf_text", lambda data: seen.setdefault("pdf", "isi pdf " * 10))
    text, ok = tk.whitepaper_text("https://x/wp.pdf")
    assert ok and "isi pdf" in text and seen


def test_broken_pdf_returns_not_used(monkeypatch):
    def h(req):
        return httpx.Response(200, content=b"%PDF-1.4 rusak", headers={"content-type": "application/pdf"})

    monkeypatch.setattr(tk, "_client", lambda: httpx.Client(transport=httpx.MockTransport(h)))
    assert tk.whitepaper_text("https://x/wp.pdf") == ("", False)


def test_cache_used_within_30_days(env, monkeypatch):
    monkeypatch.setattr(tk, "whitepaper_text", lambda url: ("", False))
    first = tk.tokenomics_view("APT", job="cek", now=NOW)
    assert len(env["ai"]) == 1
    view_json = first.model_dump(mode="json")
    env["cache"]["APT"] = (view_json, NOW - timedelta(days=10))
    tk.tokenomics_view("APT", job="cek", now=NOW)
    assert len(env["ai"]) == 1
    env["cache"]["APT"] = (view_json, NOW - timedelta(days=31))
    tk.tokenomics_view("APT", job="cek", now=NOW)
    assert len(env["ai"]) == 2


def test_job_passed_through_budget(env, monkeypatch):
    from hedge.agents import budget

    monkeypatch.setattr(tk, "whitepaper_text", lambda url: ("", False))
    jobs = []
    monkeypatch.setattr(tk, "ask_json", lambda s, u, schema, client=None: (jobs.append(budget.current_job()), schema(**AI))[1])
    tk.tokenomics_view("APT", job="morning", now=NOW)
    assert jobs == ["morning"]
