from datetime import datetime, timezone

from hedge.agents import budget, roles, thesis, tokenomics
from hedge.intel.normalize import IntelItem
from hedge.models import Asset
from hedge.pipeline import check
from hedge.store import db
from tests.test_check import ai  # noqa: F401  (fixture)

TS = datetime(2026, 12, 3, 2, tzinfo=timezone.utc)
CLOSING = "Aspek whale on-chain dan kesehatan koin aktif mulai Fase 3."


def _intel(monkeypatch):
    items = [IntelItem(kind="berita", source="coindesk", source_url="https://coindesk.com/apt", title="APT naik",
                       published_at=TS, importance="sedang"),
             IntelItem(kind="rumor", source="tg_watcherguru", source_url="https://t.me/x/1",
                       title="Rumor APT ETF", published_at=TS, credibility=0.72)]
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: items)
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [
        {"date": "2026-12-11", "market": "CRYPTO", "symbol": "APT", "kind": "unlock",
         "title": "Unlock APT", "data": {"amount": 11_000_000, "pct_circ": 2.1}}])


def test_check_crypto_includes_tokenomics(ai, monkeypatch):  # noqa: F811
    _intel(monkeypatch)
    monkeypatch.setattr(check, "lookup", lambda s: [Asset(symbol="APT", market="CRYPTO", tier="ALT",
                                                          venues=["Tokocrypto"])])
    jobs = {}

    def tv(symbol, *, job, now=None):
        jobs["tok"] = (job, budget.current_job())
        return tokenomics.TokenomicsView(utility="Gas jaringan Aptos", score=6, red_flags=["Unlock tim besar"],
                                         whitepaper_used=True)

    def ut(market, symbol, inputs, *, job, reason=None):
        jobs["thesis"] = job
        assert inputs.tokenomics and inputs.tokenomics["utility"] == "Gas jaringan Aptos"
        return thesis.Thesis(story="Ekosistem Aptos tumbuh.", invalidation=[
            thesis.Rule(kind="unlock_besar", description="Unlock > 2% suplai")])

    monkeypatch.setattr(tokenomics, "tokenomics_view", tv)
    monkeypatch.setattr(thesis, "update_thesis", ut)
    text = check.run_check("APT")
    order = ["Teknikal", "Tokenomics & whitepaper", "Gas jaringan Aptos", "Unlock tim besar",
             "Berita & keterbukaan informasi", "APT naik", "Rumor", "Rumor APT ETF", "Katalis", "Unlock APT",
             "Tesis", "Ekosistem Aptos tumbuh.", "Unlock &gt; 2% suplai", "Zona masuk", "Sumber", CLOSING]
    pos = [text.index(k) for k in order]
    assert pos == sorted(pos)
    assert "skor 0,72" in text
    assert "Fundamental" not in text
    assert jobs == {"tok": ("cek", "cek"), "thesis": "cek"}


def test_check_budget_exhausted_message(ai, monkeypatch):  # noqa: F811
    _intel(monkeypatch)
    monkeypatch.setattr(check, "lookup", lambda s: [Asset(symbol="APT", market="CRYPTO", tier="ALT",
                                                          venues=["Tokocrypto"])])

    def out(*a, **k):
        raise budget.BudgetExhausted("cek")

    monkeypatch.setattr(roles, "technical_views", out)
    monkeypatch.setattr(thesis, "update_thesis", out)
    text = check.run_check("APT")
    assert "Kuota analisis hari ini habis, coba lagi besok setelah 07.00 WIB" in text
    # bagian tanpa AI tetap tampil
    for k in ("Zona masuk", "TP1", "APT naik", "Rumor APT ETF", "Unlock APT", CLOSING):
        assert k in text, k
    assert ai == [text]
