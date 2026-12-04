"""Tes TDD Batch 7: Backlog #1 (earnings pasca-rilis), #3 (penjelasan alert monitor), #5 (AI on-chain non-kilat), #6 (PDF keterbukaan)."""
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from hedge.intel import disclosure_pdf, earnings_result
from hedge.intel.normalize import IntelItem
from hedge.onchain import anomaly
from hedge.pipeline import onchain, tasks

NOW = datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc)


def test_earnings_result_computes_qoq_yoy_and_sends_telegram(monkeypatch):
    # 5 kuartal (terbaru di kolom pertama, sama seperti yfinance quarterly_income_stmt)
    cols = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
    inc = pd.DataFrame({
        cols[0]: [1200.0, 240.0],
        cols[1]: [1000.0, 200.0],
        cols[2]: [950.0, 180.0],
        cols[3]: [900.0, 170.0],
        cols[4]: [1000.0, 160.0],
    }, index=["Total Revenue", "Net Income"])

    monkeypatch.setattr(earnings_result.db, "catalysts_between", lambda d1, d2, keys=None: [
        {"date": "2026-12-03", "market": "IDX", "symbol": "BBCA", "kind": "earnings", "title": "Rilis LK Q3 BBCA"}
    ])
    monkeypatch.setattr(earnings_result, "_ask_quality", lambda payload: earnings_result.EarningsRead(
        kualitas="kuat", ringkasan="Laba dan pendapatan tumbuh serempak dengan margin stabil.", risiko="Waspadai biaya dana."
    ))
    state, sent = {}, []
    out = earnings_result.check_post_earnings(
        NOW, {("IDX", "BBCA")},
        get=lambda k: state.get(k), set_=lambda k, v: state.__setitem__(k, v),
        send=lambda t, **kw: sent.append(t), fetch_quarterly=lambda m, s: inc,
    )
    assert len(out) == 1
    assert "BBCA" in out[0] and "+20%" in out[0] and "+50%" in out[0]  # rev QoQ +20%, laba YoY +50%
    assert "kuat" in out[0].lower() and "serempak" in out[0]
    # Dedup: panggilan kedua pada hari yang sama tidak kirim ulang
    out2 = earnings_result.check_post_earnings(
        NOW, {("IDX", "BBCA")},
        get=lambda k: state.get(k), set_=lambda k, v: state.__setitem__(k, v),
        send=lambda t, **kw: sent.append(t), fetch_quarterly=lambda m, s: inc,
    )
    assert out2 == []


def test_alert_explain_mode_explains_monitor_alert(monkeypatch):
    monkeypatch.setattr(tasks.db, "intel_for", lambda m, s, days=7: [
        IntelItem(kind="berita", source="Kontan", source_market="IDX", source_url="https://kontan.co.id/1",
                  title="BBCA terdampak arus keluar asing", published_at=NOW, assets=[("IDX", "BBCA")],
                  importance="tinggi", direction="negatif")
    ])
    monkeypatch.setattr(tasks.symbol_news, "fetch", lambda a, since: [])
    monkeypatch.setattr(tasks.db, "catalysts_between", lambda d1, d2, keys=None: [])
    monkeypatch.setattr(tasks, "_ask_alert_explain", lambda payload: tasks.AlertExplain(
        penjelasan="Tekanan jual dipicu arus keluar asing pada sektor perbankan hari ini.",
        risiko="Volatilitas masih tinggi hingga penutupan sesi.",
    ))
    text = tasks.build_task("alert_explain", "BBCA|sl", "IDX")
    assert "BBCA" in text and "Stop Loss" in text
    assert "arus keluar asing" in text


def test_onchain_non_flash_ai_reading_respects_cap(monkeypatch):
    state = {}
    monkeypatch.setattr(onchain.db, "get_setting", lambda k: state.get(k))
    monkeypatch.setattr(onchain.db, "set_setting", lambda k, v: state.__setitem__(k, v))
    monkeypatch.setattr(onchain, "_ask_onchain_read", lambda payload: ("akumulasi", "Tiga dompet membeli bertahap dari DEX."))
    sig = anomaly.Signal(kind="akumulasi_berulang", chain="ethereum", addresses=["0x1", "0x2"],
                         strength=0.05, summary="Pembelian berulang 5% volume")
    note = onchain.read_anomaly_ai("PEPE", sig, smart_present=False, now=NOW)
    assert note is not None and "akumulasi" in note and "bertahap" in note
    # Saat cap harian habis -> None tanpa error
    state["onchain_ai_count"] = {"date": "2026-12-04", "n": onchain.MAX_AI_READS_PER_DAY}
    assert onchain.read_anomaly_ai("PEPE", sig, smart_present=False, now=NOW) is None


def test_disclosure_pdf_summarizes_material_bei_for_tracked(monkeypatch):
    item_material = IntelItem(
        kind="fakta_resmi", source="bei", source_market="IDX",
        source_url="https://www.idx.co.id/StaticData/NewsAndAnnouncement/ANNOUNCEMENTSTOCK/akuisisi.pdf",
        title="BBCA: Rencana Akuisisi Bank Digital", published_at=NOW, assets=[("IDX", "BBCA")],
        data={},
    )
    item_untracked = IntelItem(
        kind="fakta_resmi", source="bei", source_market="IDX",
        source_url="https://www.idx.co.id/StaticData/NewsAndAnnouncement/ANNOUNCEMENTSTOCK/lain.pdf",
        title="ABCD: Rencana Akuisisi", published_at=NOW, assets=[("IDX", "ABCD")],
        data={},
    )
    item_ksei = IntelItem(
        kind="fakta_resmi", source="bei", source_market="IDX",
        source_url="https://www.idx.co.id/StaticData/NewsAndAnnouncement/ANNOUNCEMENTSTOCK/ksei.pdf",
        title="BBCA: Laporan Kepemilikan Saham", published_at=NOW, assets=[("IDX", "BBCA")],
        data={"jenis": "kepemilikan"},
    )
    monkeypatch.setattr(disclosure_pdf, "_fetch_text", lambda it: "Perseroan akan mengakuisisi 60% saham senilai Rp1,5 triliun.")
    monkeypatch.setattr(disclosure_pdf, "_summarize_ai", lambda it, text: "Akuisisi 60% saham bank digital senilai Rp1,5 triliun.")
    done = disclosure_pdf.enrich([item_material, item_untracked, item_ksei], tracked={("IDX", "BBCA")})
    assert done == 1
    assert "Rp1,5 triliun" in item_material.summary
    assert not item_untracked.summary
    assert not item_ksei.summary
