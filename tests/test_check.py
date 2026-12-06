import pytest

from hedge.agents import roles
from hedge.agents.llm import LLMUnavailable
from hedge.analysis import fundamentals, macro
from hedge.data import prices
from hedge.models import Asset
from hedge.notify import telegram
from hedge.pipeline import check
from tests.conftest import make_df


def up_df(n=80):
    closes = [100 + i for i in range(n)]
    return make_df(closes, highs=[c + 0.5 for c in closes], lows=[c - 1 for c in closes], volumes=[1e9] * n)


@pytest.fixture
def ai(monkeypatch):
    sent = []
    monkeypatch.setattr(telegram, "send", lambda text, **k: sent.append(text))
    monkeypatch.setattr(macro, "snapshot", lambda: {"fx_to_idr": 16000.0})
    monkeypatch.setattr(macro, "_get_cache", lambda: None)
    monkeypatch.setattr(macro, "_set_cache", lambda v: None)
    monkeypatch.setattr(fundamentals, "metrics", lambda s, m: {"per": 12.0})
    monkeypatch.setattr(roles, "macro_view", lambda snap: roles.MacroView(stance="normal", notes="Pasar tenang"))
    monkeypatch.setattr(roles, "check_analyst", lambda m, payload: roles.CheckAnalystOut(
        tech=roles.TechView(symbol=payload["indikator"]["symbol"], style="swing", quality=8, notes="Tren naik rapi"),
        fund=(None if m == "CRYPTO" else roles.FundView(
            symbol=payload["indikator"]["symbol"], score=7, notes="Laba stabil",
            personas={"buffett": "Bisnis kuat", "graham": "Agak mahal", "lynch": "Tumbuh wajar"})),
    ))
    monkeypatch.setattr(roles, "bear_critique", lambda m, item: "Rawan koreksi")
    monkeypatch.setattr(roles, "check_verdict", lambda m, stance, payload, *, use_pro=False: (
        "Momentum kuat",
        roles.CioPick(symbol=payload["kandidat"]["symbol"], conviction=8, thesis="Tesis bagus",
                      reasons=[{"kind": "teknikal", "ref": "tren"}]),
        thesis.Thesis(story="Cerita tesis"),
    ))
    monkeypatch.setattr(prices, "fetch_daily", lambda asset, days=400: up_df())
    monkeypatch.setattr(prices, "price_source", lambda a: "Yahoo Finance (delay ±15 mnt)")
    monkeypatch.setattr(check, "capital", lambda: 10_000_000.0)
    # konteks intel (Fase 2): hermetis, tanpa jaringan/DB
    from hedge.agents import thesis, tokenomics
    from hedge.store import db
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [])
    monkeypatch.setattr(db, "get_thesis", lambda m, s: None)
    monkeypatch.setattr(thesis, "save_thesis", lambda m, s, t, inputs, *, reason=None, prev=None: t)
    monkeypatch.setattr(tokenomics, "tokenomics_view", lambda symbol, *, job, now=None: tokenomics.TokenomicsView(
        utility="u", score=5))
    from hedge.risk import health

    monkeypatch.setattr(health, "check_health", lambda symbol, now=None: health.Health(
        ok=True, reasons=[], top10_pct=0.2, unlock_30d_pct=0.0, volume_24h_idr=5e9, security_flags={}))
    monkeypatch.setattr(db, "save_health", lambda h: None)
    from hedge.whale import stocks

    monkeypatch.setattr(stocks, "whale_view", lambda market, symbol, *, now=None, save=True: None)
    return sent


def test_check_unknown_symbol_reply(ai, monkeypatch):
    monkeypatch.setattr(check, "lookup", lambda symbol: [])
    monkeypatch.setattr(prices, "fetch_daily", lambda asset, days=400: None)
    text = check.run_check("ZZZQ")
    assert "tidak ditemukan" in text
    assert ai == [text]


def test_check_full_sections_in_order(ai, monkeypatch):
    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="BBCA", market="IDX", tier="L1",
                                                                venues=["aplikasi sekuritas"])])
    text = check.run_check("BBCA")
    order = ["Layak beli", "Teknikal", "Fundamental", "Buffett", "Whale", "Makro", "Bull", "Bear", "Zona masuk",
             "Sumber"]
    pos = [text.index(k) for k in order]
    assert pos == sorted(pos)
    assert text.rstrip().splitlines()[-1].startswith("Sumber")  # baris penutup fase sudah dihapus


def test_check_unlisted_asset_marked_not_recommended(ai, monkeypatch):
    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="TSMX", market="US", tier="L2", venues=[])])
    text = check.run_check("TSMX")
    assert "Tidak tersedia di aplikasimu, tidak direkomendasikan" in text
    assert "Layak beli" not in text


def test_check_ambiguous_asks_market(ai, monkeypatch):
    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="SOL", market="US", tier="L3", venues=["Ajaib"]),
                                                          Asset(symbol="SOL", market="CRYPTO", tier="MAJOR",
                                                                venues=["Tokocrypto"])])
    assert "SOL yang mana" in check.run_check("SOL")
    text = check.run_check("SOL", market="CRYPTO")
    assert "Crypto" in text and "Fundamental" not in text


def test_check_ai_down(ai, monkeypatch):
    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="BBCA", market="IDX", tier="L1",
                                                                venues=["aplikasi sekuritas"])])

    def down(*a, **k):
        raise LLMUnavailable("kuota habis")

    monkeypatch.setattr(roles, "macro_view", down)
    text = check.run_check("BBCA")
    assert "Analisis AI tidak tersedia" in text


def test_check_not_saved_as_recommendation(ai, monkeypatch):
    from hedge.store import db

    monkeypatch.setattr(db, "insert_recommendation", lambda *a, **k: (_ for _ in ()).throw(AssertionError()))
    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="BBCA", market="IDX", tier="L1",
                                                                venues=["aplikasi sekuritas"])])
    check.run_check("BBCA")


def test_lookup_fallback_ignores_us_symbol_not_on_us_exchange(monkeypatch, tmp_path):
    from hedge.data import listings, universe

    monkeypatch.delenv("SUPABASE_URL", raising=False)
    idx = tmp_path / "idx.csv"
    idx.write_text("symbol,name,mcap\nBBCA,Bank Central Asia,700000000000000\n")
    us = tmp_path / "us.csv"
    us.write_text("symbol\nBBCA\nCOIN\n")
    cr = tmp_path / "cr.csv"
    cr.write_text("exchange,symbol\n")
    monkeypatch.setattr(check, "IDX_MANUAL", idx)
    monkeypatch.setattr(listings, "US_AVAILABLE", us)
    monkeypatch.setattr(listings, "CRYPTO_MANUAL", cr)
    monkeypatch.setattr(universe, "_nasdaq_screener", lambda: [{"symbol": "COIN", "name": "Coinbase", "price": 200.0,
                                                                "mcap": 5e10}])
    assert [a.market for a in check.lookup("BBCA")] == ["IDX"]
    coin = check.lookup("COIN")
    assert [(a.market, a.tier) for a in coin] == [("US", "L1")]


def test_check_budget_exhausted_reply(ai, monkeypatch):
    from hedge.agents import budget

    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="BBCA", market="IDX", tier="L1",
                                                                venues=["aplikasi sekuritas"])])
    seen = []

    def exhausted(*a, **k):
        seen.append(budget.current_job())
        raise budget.BudgetExhausted("cek")

    monkeypatch.setattr(roles, "macro_view", exhausted)
    text = check.run_check("BBCA")
    assert "Kuota analisis hari ini habis" in text
    assert seen == ["cek"]


def test_check_compact_layout_and_sends_action_buttons(ai, monkeypatch):
    markups = []
    monkeypatch.setattr(telegram, "send", lambda text, reply_markup=None, **k: (ai.append(text), markups.append(reply_markup)))
    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="BBCA", market="IDX", tier="L1",
                                                                venues=["aplikasi sekuritas"])])
    text = check.run_check("BBCA")
    # Persona Buffett/Graham/Lynch diringkas dalam 1 baris, bukan 3 baris terpisah
    persona_line = next(ln for ln in text.splitlines() if "Buffett" in ln)
    assert "Graham" in persona_line and "Lynch" in persona_line
    # Tombol inline detail dikirim agar layar /cek tetap ringkas
    btns = [b["text"] for row in markups[-1]["inline_keyboard"] for b in row]
    assert any("Berita" in b for b in btns) and any("Whale" in b for b in btns)


def test_check_l3_shows_warning_and_blocks_low_conviction(ai, monkeypatch):
    monkeypatch.setattr(check, "lookup", lambda symbol: [Asset(symbol="L3X", market="IDX", tier="L3",
                                                                venues=["aplikasi sekuritas"])])
    monkeypatch.setattr(roles, "check_verdict", lambda m, stance, payload, *, use_pro=False: (
        "Momentum",
        roles.CioPick(symbol="L3X", conviction=6, thesis="Cukup baik", reasons=[{"kind": "teknikal", "ref": "tren"}]),
        None,
    ))
    text = check.run_check("L3X")
    assert "Aset Lapis 3" in text
    assert "Layak beli" not in text  # L3 dengan keyakinan 6 (< 7) tidak boleh Layak beli
