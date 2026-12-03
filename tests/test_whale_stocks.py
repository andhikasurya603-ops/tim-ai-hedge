import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

from hedge.agents import roles
from hedge.intel import official
from hedge.intel.normalize import IntelItem
from hedge.whale import stocks

FIX = Path(__file__).parent / "fixtures" / "idx_stock_summary.json"
NOW = datetime(2026, 12, 4, 3, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    stocks._MEM.clear()
    monkeypatch.setattr(stocks, "_FAILED_AT", None)
    monkeypatch.setattr(stocks.db, "get_setting", lambda k: None)
    monkeypatch.setattr(stocks.db, "set_setting", lambda k, v: None)


def test_foreign_flow_parse(monkeypatch):
    calls = []

    def get(client, path, params):
        calls.append((path, params))
        return json.loads(FIX.read_text(encoding="utf-8"))

    monkeypatch.setattr(official, "_idx_get", get)
    flows = stocks.idx_foreign_flow(date(2026, 12, 3))
    assert calls[0][0] == "/primary/TradingSummary/GetStockSummary" and calls[0][1]["date"] == "20261203"
    f = flows["AADI"]
    vwap = 339098625000.0 / 31871500.0  # nilai foreign = lembar × harga rata-rata hari itu
    assert f.buy == pytest.approx(5068700 * vwap) and f.sell == pytest.approx(13573600 * vwap)
    assert f.net_value_idr == pytest.approx((5068700 - 13573600) * vwap) and f.net_value_idr < 0
    assert flows["AALI"].net_value_idr > 0
    assert flows["ABBA"].net_value_idr == 0 and flows["ABBA"].volume == 0


def test_foreign_flow_failure_returns_empty(monkeypatch, caplog):
    def boom(client, path, params):
        raise httpx.ConnectError("putus")

    monkeypatch.setattr(official, "_idx_get", boom)
    with caplog.at_level(logging.WARNING, logger="hedge.whale.stocks"):
        assert stocks.idx_foreign_flow(date(2026, 12, 3)) == {}
    assert "Arus asing BEI gagal" in caplog.text


def test_idx_whale_view_windows_and_ownership(monkeypatch):
    flows = {}
    for i in range(25):  # hari kerja mundur dari 3 Des: net +1 miliar/hari, volume naik di hari terakhir
        flows[i] = {"BBCA": stocks.ForeignFlow(1e9, 2e9, 1e9, volume=5e6 if i == 0 else 1e6)}
    days = []

    def flow(d, *, save=True):
        days.append(d)
        return flows.get(len(days) - 1, {})

    monkeypatch.setattr(stocks, "idx_foreign_flow", flow)
    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [
        IntelItem(kind="fakta_resmi", source="bei", source_url="https://idx.co.id/x", title="Laporan Kepemilikan 5% BBCA",
                  published_at=NOW, data={"jenis": "kepemilikan"}),
        IntelItem(kind="fakta_resmi", source="bei", source_url="https://idx.co.id/y", title="Dividen BBCA",
                  published_at=NOW)])
    v = stocks.idx_whale_view("BBCA", now=NOW)
    assert v.data["asing_net_1h"] == 1e9 and v.data["asing_net_5h"] == 5e9 and v.data["asing_net_20h"] == 20e9
    assert v.data["rasio_volume"] == pytest.approx(5e6 / (sum([5e6] + [1e6] * 19) / 20), abs=0.01)
    assert v.data["kepemilikan"] == ["Laporan Kepemilikan 5% BBCA"]
    text = "\n".join(v.lines)
    assert "Asing net beli" in text and "+Rp1 M" in text and "+Rp20 M" in text
    assert "Laporan Kepemilikan 5% BBCA" in text
    assert all(d.weekday() < 5 for d in days) and days[0] == date(2026, 12, 4)


def _f4(code, value, acc):
    return IntelItem(kind="fakta_resmi", source="sec", source_url=f"https://sec.gov/{acc}", title=f"NVDA: 4 {acc}",
                     published_at=NOW, data={"form": "4", "accession": acc, "owner": "Huang",
                                             "transactions": [{"code": code, "value": value}]})


def test_form4_net_buy_summary(monkeypatch):
    items = [_f4("P", 2_000_000, "a1"), _f4("S", 500_000, "a2"), _f4("A", 9_000_000, "a3"),
             IntelItem(kind="fakta_resmi", source="sec", source_url="https://sec.gov/13d", title="NVDA: SC 13D Fund X",
                       published_at=NOW, data={"form": "SC 13D", "accession": "b1"})]
    seen = {}

    def intel_for(m, s, days=7):
        seen["args"] = (m, s, days)
        return items

    monkeypatch.setattr(stocks.db, "intel_for", intel_for)
    v = stocks.us_whale_view("NVDA")
    assert seen["args"] == ("US", "NVDA", 90)
    f4 = v.data["form4_90h"]
    assert f4 == {"beli_usd": 2_000_000, "jual_usd": 500_000, "bersih_usd": 1_500_000, "transaksi_beli": 1,
                  "transaksi_jual": 1}
    assert v.data["13d_13g"] == ["NVDA: SC 13D Fund X"]
    text = "\n".join(v.lines)
    assert "bersih" in text and "US$1,5 jt" in text
    assert "tidak ada data 13F" in text


def test_whale_reason_accepted_by_cio_schema():
    raw = roles.CioPicks.model_validate({"picks": [{"symbol": "BBCA", "conviction": 7, "thesis": "Asing akumulasi",
                                                    "reasons": [{"kind": "whale", "ref": "asing net beli 5 hari"}]}]})
    pick = roles.CioPick.model_validate(raw.picks[0].model_dump())
    assert pick.reasons[0].kind == "whale"
    prompt = (Path(roles.__file__).parent / "prompts" / "cio.md").read_text(encoding="utf-8")
    assert '"whale"' in prompt


def test_crypto_whale_view_signals_and_smart_money(monkeypatch):
    sig = IntelItem(kind="onchain", source="onchain", source_url="https://etherscan.io/address/0x1?sinyal=a",
                    title="NEWC: akumulasi berulang", summary="satu dompet membeli 3 kali", published_at=NOW,
                    data={"jenis": "akumulasi_berulang"})
    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [sig])
    monkeypatch.setattr(stocks.db, "activity", lambda sym, since: [
        {"chain": "ethereum", "address": "0xs", "symbol": "NEWC", "direction": "beli", "amount": 10,
         "tx_hash": "0x1", "at": NOW.isoformat()},
        {"chain": "ethereum", "address": "0xz", "symbol": "NEWC", "direction": "beli", "amount": 10,
         "tx_hash": "0x2", "at": NOW.isoformat()}])
    monkeypatch.setattr(stocks.labels, "label_of", lambda c, a: "smart_money" if a == "0xs" else None)
    v = stocks.crypto_whale_view("NEWC", now=NOW)
    assert v.data["sinyal_onchain_7h"] == ["NEWC: akumulasi berulang"]
    assert v.data["smart_money_beli_7h"] == 1
    assert "akumulasi berulang" in "\n".join(v.lines) and "Smart money" in "\n".join(v.lines)


def test_top_foreign_uses_last_completed_trading_day(monkeypatch):
    asked = []

    def flow(d, *, save=True):
        asked.append(d)
        if d == date(2026, 12, 3):
            return {"BBCA": stocks.ForeignFlow(4.5e11, 5e11, 5e10), "TLKM": stocks.ForeignFlow(-1.2e11, 1e10, 1.3e11),
                    "GOTO": stocks.ForeignFlow(1e9, 2e9, 1e9), "ZERO": stocks.ForeignFlow(0, 0, 0)}
        return {}

    monkeypatch.setattr(stocks, "idx_foreign_flow", flow)
    day, buys, sells = stocks.top_foreign(NOW, n=2)
    assert asked[0] == date(2026, 12, 3)  # hari ini (4 Des) belum selesai: mulai dari kemarin
    assert day == "2026-12-03" and buys == [("BBCA", 4.5e11), ("GOTO", 1e9)] and sells == [("TLKM", -1.2e11)]
    monkeypatch.setattr(stocks, "idx_foreign_flow", lambda d, *, save=True: {})
    assert stocks.top_foreign(NOW) == (None, [], [])
