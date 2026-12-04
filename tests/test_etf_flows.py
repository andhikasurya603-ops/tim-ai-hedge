"""Arus bersih ETF spot AS untuk BTC/ETH/SOL dari tabel Farside (US$ juta, kurung = keluar)."""
from datetime import date, datetime, timezone

import httpx
import pytest

from hedge.data import etf_flows
from hedge.data.etf_flows import snapshot as real_snapshot


def _page(rows):
    body = "".join(f"<tr><td>{d}</td><td>1.0</td><td>{t}</td></tr>" for d, t in rows)
    return ("<html><table><tr><th></th><th></th><th>Total</th></tr><tr><td></td><td>IBIT</td><td></td></tr>"
            "<tr><td>Fee</td><td>0.25%</td><td></td></tr>" + body +
            "<tr><td>Total</td><td>60,476</td><td>50,005</td></tr><tr><td>Average</td><td>1</td><td>68.8</td></tr>"
            "</table><table><tr><td>lain</td></tr></table></html>")


ROWS = [("24 Nov 2026", "100.0"), ("25 Nov 2026", "(50.0)"), ("26 Nov 2026", "10.0"), ("27 Nov 2026", "20.0"),
        ("28 Nov 2026", "30.0"), ("01 Dec 2026", "40.0"), ("02 Dec 2026", "190.2"), ("03 Dec 2026", "(715.6)"),
        ("04 Dec 2026", "-")]


def test_parse_daily_totals_newest_first():
    days = etf_flows.parse(_page(ROWS))
    assert days[0] == (date(2026, 12, 3), -715.6e6)  # baris "-" (belum dilaporkan) dilewati
    assert days[1] == (date(2026, 12, 2), 190.2e6)
    assert len(days) == 8


def test_summary_windows_and_streak():
    d = etf_flows.summarize(etf_flows.parse(_page(ROWS)))
    assert d["tanggal"] == "2026-12-03"
    assert d["net_1h_usd"] == pytest.approx(-715.6e6)
    assert d["net_5h_usd"] == pytest.approx((-715.6 + 190.2 + 40 + 30 + 20) * 1e6)
    assert d["hari_keluar_beruntun"] == 1 and "hari_masuk_beruntun" not in d


def test_lines_indonesian():
    d = etf_flows.summarize(etf_flows.parse(_page(ROWS)))
    text = "\n".join(etf_flows.lines("BTC", d))
    assert "ETF spot BTC di AS (Farside), 3 Des: −US$715,6 jt" in text
    assert "5 hari −US$435,4 jt" in text


def test_snapshot_unknown_coin_is_none():
    assert real_snapshot("PEPE") is None


def test_snapshot_fetches_page(monkeypatch):
    etf_flows._cache.clear()
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(200, text=_page(ROWS))

    monkeypatch.setattr(etf_flows, "_client", lambda: httpx.Client(transport=httpx.MockTransport(h)))
    d = real_snapshot("eth", now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert seen == ["https://farside.co.uk/eth/"]
    assert d["net_1h_usd"] == pytest.approx(-715.6e6)
    real_snapshot("ETH", now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert len(seen) == 1  # sekali per hari per koin


def test_snapshot_without_table_raises(monkeypatch):
    etf_flows._cache.clear()
    monkeypatch.setattr(etf_flows, "_client",
                        lambda: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>cek</html>"))))
    with pytest.raises(ValueError):
        real_snapshot("BTC", now=datetime(2026, 12, 4, tzinfo=timezone.utc))


def test_crypto_whale_view_includes_etf(monkeypatch):
    from hedge.whale import stocks

    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(stocks.db, "activity", lambda sym, since: [])
    monkeypatch.setattr(stocks.etf_flows, "snapshot", lambda base: etf_flows.summarize(etf_flows.parse(_page(ROWS))))
    v = stocks.crypto_whale_view("BTC", now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert v.data["etf_spot_as"]["net_1h_usd"] == pytest.approx(-715.6e6)
    assert any("ETF spot BTC" in line for line in v.lines)


def test_crypto_whale_view_survives_etf_failure(monkeypatch):
    from hedge.whale import stocks

    def boom(base):
        raise ValueError("x")

    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(stocks.db, "activity", lambda sym, since: [])
    monkeypatch.setattr(stocks.etf_flows, "snapshot", boom)
    v = stocks.crypto_whale_view("BTC", now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert "etf_spot_as" not in v.data
    assert any("ETF spot: data Farside gagal" in line for line in v.lines)
