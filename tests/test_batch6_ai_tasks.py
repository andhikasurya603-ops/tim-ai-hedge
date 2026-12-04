"""Tes TDD Batch 6: Backlog #2 (AI alert sentimen naik), #4 (/portofolio), #7 (/tanya)."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from hedge.intel import sentiment_alert
from hedge.intel.normalize import IntelItem
from hedge.models import Asset
from hedge.pipeline import tasks

NOW = datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc)


def _df(vals):
    idx = pd.bdate_range("2026-10-01", periods=len(vals))
    a = np.array(vals, dtype=float)
    return pd.DataFrame({"open": a, "high": a * 1.01, "low": a * 0.99, "close": a, "volume": np.full(len(vals), 1e7)},
                        index=idx)


def test_sentiment_ai_note_included_and_graceful_fallback(monkeypatch):
    asset = Asset("BBCA", "IDX", "L1", name="Bank Central Asia")
    it = IntelItem(kind="fakta_resmi", source="bei", source_market="IDX", source_url="https://idx.co.id/1",
                   title="BBCA raih laba rekor", published_at=NOW, assets=[("IDX", "BBCA")],
                   importance="tinggi", direction="positif")
    cand = sentiment_alert.Candidate(("IDX", "BBCA"), 3.0, [it], 0)
    monkeypatch.setattr(sentiment_alert, "_ask_note",
                        lambda payload: "Kabar laba rekor memperkuat momentum; waspadai profit taking jangka pendek.")
    state, sent = {}, []
    out = sentiment_alert.run(
        NOW, [it], {("IDX", "BBCA"): asset},
        get=lambda k: state.get(k), set_=lambda k, v: state.__setitem__(k, v),
        send=lambda t, **kw: sent.append(t), fetch=lambda a, days=60: _df([9000 + i * 50 for i in range(30)]),
        explain=sentiment_alert.explain_ai,
    )
    assert len(out) == 1 and "Catatan tim AI:" in out[0] and "laba rekor" in out[0]

    # Fallback saat AI error: alert tetap terkirim tanpa catatan AI
    monkeypatch.setattr(sentiment_alert, "_ask_note", lambda payload: (_ for _ in ()).throw(RuntimeError("AI down")))
    state2, sent2 = {}, []
    out2 = sentiment_alert.run(
        NOW, [it], {("IDX", "BBCA"): asset},
        get=lambda k: state2.get(k), set_=lambda k, v: state2.__setitem__(k, v),
        send=lambda t, **kw: sent2.append(t), fetch=lambda a, days=60: _df([9000 + i * 50 for i in range(30)]),
        explain=sentiment_alert.explain_ai,
    )
    assert len(out2) == 1 and "Sentimen naik: BBCA" in out2[0] and "Catatan tim AI:" not in out2[0]


def test_portofolio_computes_exposure_correlation_and_calls_ai(monkeypatch):
    positions = [
        {"market": "IDX", "symbol": "BBCA", "tier": "L1", "qty_open": 500, "entry_price": 9000,
         "last_price": 9500, "stop_current": 8600, "fx_at_entry": 1.0, "quote_ccy": "IDR"},
        {"market": "IDX", "symbol": "BBRI", "tier": "L1", "qty_open": 1000, "entry_price": 4500,
         "last_price": 4750, "stop_current": 4300, "fx_at_entry": 1.0, "quote_ccy": "IDR"},
    ]
    # Dua saham bergerak sangat searah (korelasi ~1.0)
    base = [100 + i * 2 + (i % 3) * 3 for i in range(40)]
    monkeypatch.setattr(tasks.db, "user_positions", lambda: positions)
    monkeypatch.setattr(tasks.db, "get_setting", lambda k: 20_000_000 if k == "capital" else None)
    monkeypatch.setattr(tasks.db, "get_thesis", lambda m, s: {"body": {"story": f"Tesis {s}"}})
    monkeypatch.setattr(tasks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(tasks.prices, "fetch_daily", lambda a, days=60: _df(base))

    seen = {}

    def fake_ask(payload):
        seen.update(payload)
        return tasks.PortfolioReview(
            ringkasan="Portofolio terkonsentrasi penuh di perbankan IDX.",
            konsentrasi=["100% di pasar saham Indo"],
            tesis_melemah=[],
            searah=["BBCA & BBRI bergerak sangat searah"],
            saran=["Pertimbangkan diversifikasi lintas pasar"],
        )

    monkeypatch.setattr(tasks, "_ask_portfolio", fake_ask)
    text = tasks.build_task("portofolio", "ALL", None)
    assert "/portofolio" in text
    assert "BBCA" in text and "BBRI" in text
    assert "terkonsentrasi penuh" in text
    assert seen["eksposur_pasar"]["IDX"]["porsi_pct"] == 100.0
    assert any("BBCA" in p["pasangan"] and "BBRI" in p["pasangan"] for p in seen["pasangan_searah"])


def test_tanya_gathers_context_and_blocks_price_levels(monkeypatch):
    monkeypatch.setattr(tasks.db, "load_assets", lambda m: [Asset("BBCA", "IDX", "L1", name="Bank Central Asia")] if m == "IDX" else [])
    monkeypatch.setattr(tasks.db, "user_positions", lambda: [])
    monkeypatch.setattr(tasks.db, "get_thesis", lambda m, s: {"body": {"story": "Pertumbuhan kredit kuat"}})
    monkeypatch.setattr(tasks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(tasks.db, "catalysts_between", lambda d1, d2, keys=None: [])
    monkeypatch.setattr(tasks.stocks, "whale_view", lambda m, s, **k: None)
    monkeypatch.setattr(tasks.prices, "fetch_daily", lambda a, days=60: _df([9000 + i * 20 for i in range(60)]))

    def fake_ask(payload):
        assert "BBCA" in [x["simbol"] for x in payload["aset_terkait"]]
        return tasks.QaAnswer(
            jawaban="Tesis BBCA masih solid didukung tren naik. Beli di entry Rp9.400 dengan SL Rp9.000 dan TP Rp10.500.",
            poin=["Tren di atas EMA20 dan EMA50"],
            risiko=["Waspadai suku bunga global"],
        )

    monkeypatch.setattr(tasks, "_ask_qa", fake_ask)
    text = tasks.build_task("tanya", "Bagaimana kondisi BBCA sekarang?", None)
    assert "/tanya" in text
    assert "Tesis BBCA masih solid" in text
    # Pagar kode membuang/menyensor kalimat yang mencoba menyebut harga masuk/SL/TP
    assert "SL Rp9.000" not in text and "TP Rp10.500" not in text
    assert "/cek" in text
