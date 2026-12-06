"""Perintah ringan dari bot: /whale, /berita (tanpa AI), /whitepaper (crypto), /bandingkan (satu panggilan AI)."""
import pytest

from hedge.agents import tokenomics
from hedge.intel.normalize import IntelItem
from hedge.pipeline import tasks
from hedge.store import db
from hedge.whale import stocks
from hedge.models import Asset
from hedge.pipeline import check
from tests.test_check import ai  # noqa: F401  (fixture: AI, harga, DB palsu)


@pytest.fixture(autouse=True)
def _assets(monkeypatch):
    """Tanpa screener Nasdaq/daftar online: aset dikenal saja."""
    known = {"BBCA": ("IDX", "Ajaib"), "BBRI": ("IDX", "Ajaib"), "SOL": ("CRYPTO", "Tokocrypto")}

    def lookup(sym):
        m = known.get(sym)
        return [Asset(symbol=sym, market=m[0], tier="BLUECHIP" if m[0] == "IDX" else "MAJOR", venues=[m[1]])] if m else []

    monkeypatch.setattr(check, "lookup", lookup)


@pytest.fixture(autouse=True)
def reads(monkeypatch):
    """Bacaan tim AI palsu: catat (mode, payload), balas sesuai st["reply"]."""
    st = {"calls": [], "reply": tasks.Reading(sinyal="positif", ringkasan="Ringkasan tim", poin=["Poin satu."],
                                               pantau=["Pantau ini"])}

    def fake(mode, payload):
        st["calls"].append((mode, payload))
        if isinstance(st["reply"], Exception):
            raise st["reply"]
        return st["reply"]

    monkeypatch.setattr(tasks, "_ask_read", fake)
    return st


def test_whale_task_lists_whale_lines_without_ai(ai, monkeypatch):
    monkeypatch.setattr(stocks, "whale_view", lambda market, symbol, *, now=None, save=True: stocks.WhaleView(
        market, symbol, lines=["Asing net beli: 5 hari +Rp12 M"], data={"asing_net_5h": 12e9}))
    text = tasks.build_task("whale", "BBCA", "IDX")
    assert text.startswith("<b>🐋 /whale BBCA</b>")
    assert "• Asing net beli: 5 hari +Rp12 M" in text
    assert "tanpa AI" not in text


def test_whale_task_has_ai_reading(ai, reads, monkeypatch):
    monkeypatch.setattr(stocks, "whale_view", lambda market, symbol, *, now=None, save=True: stocks.WhaleView(
        market, symbol, lines=["Asing net beli: 5 hari +Rp12 M"], data={"asing_net_5h": 12e9}))
    text = tasks.build_task("whale", "BBCA", "IDX")
    assert "<b>🧠 Bacaan tim AI</b> · Arah pemain besar: 🟢 akumulasi" in text
    assert "Ringkasan tim" in text and "• Poin satu" in text and "• Pantau: Pantau ini" in text
    mode, payload = reads["calls"][0]
    assert mode == "whale" and payload["whale"] == {"asing_net_5h": 12e9} and "indikator" in payload
    assert "bacaan oleh tim AI" in text


def test_whale_task_when_no_data(ai, reads):
    assert "data tidak tersedia" in tasks.build_task("whale", "BBCA", "IDX")
    assert reads["calls"] == []


def test_ai_down_keeps_data(ai, reads, monkeypatch):
    from hedge.agents.llm import LLMUnavailable

    monkeypatch.setattr(stocks, "whale_view", lambda market, symbol, *, now=None, save=True: stocks.WhaleView(
        market, symbol, lines=["Asing net beli: 5 hari +Rp12 M"], data={"asing_net_5h": 12e9}))
    reads["reply"] = LLMUnavailable("mati")
    text = tasks.build_task("whale", "BBCA", "IDX")
    assert "Asing net beli" in text and "Analisis AI tidak tersedia" in text
    from hedge.agents import budget
    reads["reply"] = budget.BudgetExhausted("cek")
    assert check.QUOTA_TEXT in tasks.build_task("whale", "BBCA", "IDX")


def test_news_task_has_news_and_catalysts(ai, monkeypatch):
    it = IntelItem(kind="fakta_resmi", source="bei", source_url="https://www.idx.co.id/a.pdf",
                   title="BBCA: Jadwal pembagian dividen", importance="tinggi", direction="positif")
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [it])
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [
        {"date": "2026-12-10", "market": "IDX", "symbol": "BBCA", "kind": "dividen", "title": "Cum date BBCA"}])
    text = tasks.build_task("berita", "BBCA", "IDX")
    assert text.startswith("<b>📰 /berita BBCA</b>")
    assert "Jadwal pembagian dividen" in text and "Cum date BBCA" in text
    assert "Sentimen berita: 🟢 positif" in text


def test_news_ai_gets_items_and_skips_when_empty(ai, reads, monkeypatch):
    monkeypatch.setattr(tasks.symbol_news, "fetch", lambda asset, since: [])
    tasks.build_task("berita", "BBCA", "IDX")
    assert reads["calls"] == []
    it = IntelItem(kind="berita", source="kontan", source_url="https://kontan.co.id/a",
                   title="Laba BBCA naik", importance="sedang", direction="positif")
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [it])
    tasks.build_task("berita", "BBCA", "IDX")
    mode, payload = reads["calls"][0]
    assert mode == "berita" and payload["intel_7_hari"][0]["judul"] == "Laba BBCA naik"


def test_news_rumor_only_never_positive(ai, reads, monkeypatch):
    monkeypatch.setattr(tasks.symbol_news, "fetch", lambda asset, since: [])
    it = IntelItem(kind="rumor", source="reddit", source_url="https://reddit.com/x", title="Katanya BBCA diakuisisi",
                   importance="sedang", direction="positif", credibility=0.4)
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [it])
    text = tasks.build_task("berita", "BBCA", "IDX")
    assert "Sentimen berita: ⚪ belum jelas" in text and "hanya rumor" in text


def test_whitepaper_only_for_crypto(ai):
    assert "khusus crypto" in tasks.build_task("whitepaper", "BBCA", "IDX")


def test_whitepaper_shows_supply_numbers_from_code(ai, reads, monkeypatch):
    view = tokenomics.TokenomicsView(
        utility="Gas jaringan", supply_notes="Inflasi rendah", score=7, whitepaper_used=True,
        whitepaper_url="https://solana.com/whitepaper.pdf",
        data={"circulating": 500e6, "total": 600e6, "max": None, "fdv_usd": 90e9, "mcap_usd": 75e9, "fdv_mcap": 1.2})
    monkeypatch.setattr(tokenomics, "tokenomics_view", lambda symbol, *, job, now=None: view)
    text = tasks.build_task("whitepaper", "SOL", "CRYPTO")
    assert text.startswith("<b>📄 /whitepaper SOL</b>")
    assert "Suplai beredar: 500 jt dari total 600 jt (83,3%)" in text
    assert "Kapitalisasi US$75 M · FDV US$90 M (FDV/kapitalisasi 1,2×)" in text
    assert "Gas jaringan" in text and "solana.com/whitepaper.pdf" in text
    assert "Kesehatan proyek: 🟢 sehat" in text
    mode, payload = reads["calls"][0]
    assert mode == "whitepaper" and payload["tokenomics"]["utility"] == "Gas jaringan"
    assert payload["data_suplai"]["circulating"] == 500e6


def test_whitepaper_ai_down_still_shows_message(ai, monkeypatch):
    from hedge.agents.llm import LLMUnavailable

    def down(symbol, *, job, now=None):
        raise LLMUnavailable("x")

    monkeypatch.setattr(tokenomics, "tokenomics_view", down)
    assert "Analisis AI tidak tersedia" in tasks.build_task("whitepaper", "SOL", "CRYPTO")


def test_compare_two_assets(ai, monkeypatch):
    seen = {}

    def fake(payload):
        seen.update(payload)
        return tasks.Comparison(pilihan="A", alasan="Tren lebih rapi", kelebihan_a=["laba stabil.", "ROE tinggi"],
                                kelebihan_b=["murah"], risiko_a=["valuasi"], risiko_b=["utang"])

    monkeypatch.setattr(tasks, "_ask_compare", fake)
    text = tasks.build_task("bandingkan", "BBCA,BBRI", "IDX")
    assert text.startswith("<b>⚖️ /bandingkan BBCA vs BBRI</b>")
    assert "Pilihan tim: <b>BBCA</b>" in text and "Tren lebih rapi" in text
    assert "RSI" in text and "/cek BBCA" in text
    assert "• Kelebihan BBCA: laba stabil; ROE tinggi" in text
    assert [a["symbol"] for a in seen["aset"]] == ["BBCA", "BBRI"]


def test_compare_needs_two_different_symbols(ai):
    assert "dua simbol berbeda" in tasks.build_task("bandingkan", "BBCA,BBCA", "IDX")
    assert "dua simbol berbeda" in tasks.build_task("bandingkan", "BBCA", "IDX")


def test_run_task_sends_and_rejects_unknown_mode(ai):
    tasks.run_task("berita", "BBCA", "IDX")
    assert ai and ai[-1].startswith("<b>📰 /berita BBCA</b>")
    with pytest.raises(SystemExit):
        tasks.run_task("bebas", "BBCA", "IDX")


def test_ambiguous_symbol_suggests_same_command_per_market(ai, monkeypatch):
    monkeypatch.setattr(check, "lookup", lambda sym: [Asset(symbol=sym, market=m, tier="MAJOR", venues=["X"])
                                                      for m in ("US", "CRYPTO")])
    text = tasks.build_task("berita", "NVDA", None)
    assert "<code>/berita NVDA us</code> atau <code>/berita NVDA crypto</code>" in text
    text = tasks.build_task("bandingkan", "NVDA,AAPL", None)
    assert "<code>/bandingkan NVDA AAPL us</code>" in text


def test_screen_task_curates_with_cio_and_falls_back_on_quota(ai, monkeypatch):
    from hedge.agents import budget, roles
    from hedge.analysis import screener
    from hedge.models import Levels

    bbca = Asset("BBCA", "IDX", "L1", "Bank Central Asia")
    lv = Levels(entry_low=9400, entry_high=9500, sl=9000, tp1=9900, tp2=10700, rr=2.8, atr=200)
    cands = [screener.ScreenCandidate(
        asset=bbca, strategy="pullback", style="swing", score=0.82, levels=lv,
        metrics={"close": 9500, "rsi14": 46.5, "adx14": 24.0, "clv": 0.78, "cmf20": 0.14, "vol_ratio": 1.4,
                 "rs_20d_pct": 3.5},
    )]
    monkeypatch.setattr(tasks, "_screen_candidates", lambda mkt, strat: (cands, None))
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: [])
    monkeypatch.setattr(db, "get_thesis", lambda m, s: None)
    monkeypatch.setattr(stocks, "whale_view", lambda m, s, save=False: None)
    monkeypatch.setattr(roles, "macro_view", lambda snap: roles.MacroView(stance="normal", notes="ok"))
    monkeypatch.setattr(roles, "curate_screener", lambda m, st, stance, cs, **kw: roles.ScreenedResult(
        picks=[roles.ScreenedPick(
            symbol="BBCA", conviction=8,
            tesis="Pullback sehat di area VWAP dengan arus CMF positif.",
            katalis=["Rilis dividen"], risiko=["IHSG melemah"],
            reasons=[roles.Reason(kind="teknikal", ref="Pullback VWAP")],
        )],
        notes="Fokus bank likuid.",
    ))
    text = tasks.build_task("screen", "pullback", "IDX")
    assert "Screener" in text and "BBCA" in text and "Pullback sehat" in text and "8/10" in text

    # Bila kuota AI habis, hasil kode tetap tampil (tidak kosong)
    monkeypatch.setattr(roles, "curate_screener", lambda *a, **k: (_ for _ in ()).throw(budget.BudgetExhausted("cek")))
    fallback = tasks.build_task("screen", "pullback", "IDX")
    assert "BBCA" in fallback and "1:2,8" in fallback


def test_screen_candidates_crypto_when_btc_in_frames(monkeypatch):
    from hedge.data import prices
    from tests.conftest import make_df

    btc = Asset("BTC", "CRYPTO", "MAJOR")
    sol = Asset("SOL", "CRYPTO", "MAJOR")
    closes = [100.0 + i * 0.4 for i in range(79)] + [132.5]
    df = make_df(closes, highs=[c + 0.5 for c in closes],
                 lows=[c - 1.5 for c in closes], volumes=[1e8] * 79 + [3e8])
    monkeypatch.setattr(db, "load_assets", lambda m: [btc, sol])
    monkeypatch.setattr(prices, "fetch_many", lambda assets, days=400: ({btc.key: df, sol.key: df}, []))
    monkeypatch.setattr(db, "open_keys", lambda: set())
    monkeypatch.setattr(db, "user_position_keys", lambda: set())
    # Sebelumnya crash: ValueError: The truth value of a DataFrame is ambiguous
    cands, rot = tasks._screen_candidates("CRYPTO", "harian")
    assert rot is None
    assert any(c.asset.symbol == "SOL" for c in cands)
