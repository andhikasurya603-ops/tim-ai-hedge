"""Laporan kepemilikan saham (≥5% / perubahan ≥1%) dari KSEI lewat pengumuman BEI: isi PDF diurai."""
import httpx
import pytest

from hedge.data import relay
from hedge.intel import ksei
from hedge.intel.normalize import IntelItem

SAMPLE = """LAPORAN KEPEMILIKAN ATAU SETIAP PERUBAHAN
Nama (sesuai SID) : BUDI CONTOH
Anggota Direksi/Dewan Komisaris : Tidak
Jabatan :
Kewarganegaraan : WNI
Nama Perusahaan Tbk : ABCD - CONTOH SEJAHTERA
Tbk, PT
Jumlah Saham Sebelum Transaksi : 13.740.000,00 Unit
Hak Suara Sebelum Transaksi : 1,00%
Jumlah Saham Setelah Transaksi : 68.750.000,00 Unit
Nomor : LK/04122026/0001/1
Hak Suara Setelah Transaksi : 5,00%
Jenis
Transaksi
Tujuan
Transaksi
Pembelian Tidak Langsung - - - 3.390.000,00 Saham Biasa 232,00 02- Sep- 2026 Pembelian
Pembelian Tidak Langsung - - - 6.000.000,00 Saham Biasa 238,00 03- Sep- 2026 Pembelian
Penjualan Langsung - - - 1.000.000,00 Saham Biasa 250,50 30- Nov- 2026 Divestasi
Keterangan Pengendali : Tidak
"""


def test_parse_summary():
    d = ksei.parse(SAMPLE)
    assert d["pemilik"] == "BUDI CONTOH" and d["direksi_komisaris"] is False
    assert (d["sebelum_pct"], d["setelah_pct"]) == (1.0, 5.0)
    assert (d["sebelum_lembar"], d["setelah_lembar"]) == (13_740_000, 68_750_000)
    assert d["beli_lembar"] == 9_390_000 and d["jual_lembar"] == 1_000_000
    assert d["beli_nilai_rp"] == 3_390_000 * 232 + 6_000_000 * 238
    assert d["harga_rata_beli"] == pytest.approx((3_390_000 * 232 + 6_000_000 * 238) / 9_390_000)
    assert d["transaksi_terakhir"] == "2026-11-30"
    assert d["perubahan_lembar"] == 68_750_000 - 13_740_000
    assert d["jenis"] == "kepemilikan"


def test_parse_rejects_other_documents():
    assert ksei.parse("Pengumuman RUPS tahunan") is None


def test_pdf_url_uses_open_domain():
    assert ksei.pdf_url("https://www.idx.co.id/StaticData/X/LK-1.pdf-0.pdf") == \
        "https://www.idx.id/StaticData/X/LK-1.pdf-0.pdf"


def test_enrich_fills_data_and_fails_soft(monkeypatch):
    items = [IntelItem(kind="fakta_resmi", source="bei", source_url=f"https://www.idx.co.id/StaticData/LK-{i}.pdf",
                       title=f"ABCD: LAPORAN KEPEMILIKAN {i}", data={"jenis": "kepemilikan"}) for i in range(3)]
    items.append(IntelItem(kind="fakta_resmi", source="bei", source_url="https://x/rups", title="RUPS",
                           data={"jenis": "suspensi"}))

    def fake_text(url):
        if url.endswith("LK-1.pdf"):
            raise RuntimeError("x")
        return SAMPLE

    monkeypatch.setattr(ksei, "_pdf_text", fake_text)
    monkeypatch.setattr(ksei, "MAX_PER_RUN", 2)
    ksei.enrich(items)
    assert items[0].data["setelah_pct"] == 5.0
    assert items[1].data == {"jenis": "kepemilikan"}  # gagal: tetap judul saja
    assert items[2].data == {"jenis": "kepemilikan"}  # lewat batas per job
    assert items[3].data == {"jenis": "suspensi"}


def test_relay_get_bytes_direct_then_relay(monkeypatch):
    monkeypatch.setenv("IDX_RELAY_URLS", "https://relai.test/r")
    monkeypatch.setenv("IDX_RELAY_SECRET", "s")
    seen = []

    def h(req):
        seen.append(req.url.host)
        if req.url.host == "www.idx.id":
            return httpx.Response(403, text="<html>blok</html>")
        return httpx.Response(200, content=b"%PDF-1.7 isi")

    c = httpx.Client(transport=httpx.MockTransport(h))
    assert relay.get_bytes("https://www.idx.id/a.pdf", magic=b"%PDF-", client=c) == b"%PDF-1.7 isi"
    assert seen == ["www.idx.id", "relai.test"]


def test_relay_get_bytes_rejects_html(monkeypatch):
    monkeypatch.delenv("IDX_RELAY_URLS", raising=False)
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html>tantangan</html>")))
    with pytest.raises(relay.Blocked):
        relay.get_bytes("https://www.idx.id/a.pdf", magic=b"%PDF-", client=c)


def test_whale_line_shows_parsed_ownership(monkeypatch):
    from datetime import datetime, timezone

    from hedge.whale import stocks

    it = IntelItem(kind="fakta_resmi", source="bei", source_url="https://www.idx.co.id/LK.pdf",
                   title="ABCD: LAPORAN KEPEMILIKAN", data={**ksei.parse(SAMPLE)})
    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [it])
    monkeypatch.setattr(stocks, "_trading_days", lambda sym, now, save: [])
    v = stocks.idx_whale_view("ABCD", now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    text = "\n".join(v.lines)
    assert "BUDI CONTOH: 1% → 5%" in text
    # angka utama = selisih kepemilikan resmi; harga rata-rata dari baris transaksi yang terbaca
    assert "tambah 55 jt lembar (rata-rata beli Rp236)" in text
    assert v.data["kepemilikan"][0]["pemilik"] == "BUDI CONTOH"
    assert v.data["kepemilikan"][0]["setelah_pct"] == 5.0


def test_collect_idx_enriches_ownership(monkeypatch):
    from datetime import datetime, timezone

    from hedge.intel import official

    it = IntelItem(kind="fakta_resmi", source="bei", source_url="https://www.idx.co.id/LK.pdf",
                   title="ABCD: LAPORAN KEPEMILIKAN", data={"jenis": "kepemilikan"})
    monkeypatch.setattr(official, "backfill_since", lambda s, now: now)
    monkeypatch.setattr(official, "mark_ok", lambda s, now: None)
    monkeypatch.setattr(official, "_idx_fetch", lambda since, client, now: ([it], False))
    monkeypatch.setattr(ksei, "_pdf_text", lambda url: SAMPLE)
    out = official.collect_idx(datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert out[0].data["pemilik"] == "BUDI CONTOH"


def test_parse_reads_rows_after_page_break_text():
    text = SAMPLE.replace("Penjualan Langsung", "biaya Penjualan Tidak Langsung")
    assert ksei.parse(text)["jual_lembar"] == 1_000_000


def test_whale_line_sale_uses_official_delta(monkeypatch):
    from datetime import datetime, timezone

    from hedge.whale import stocks

    d = {"jenis": "kepemilikan", "pemilik": "PT CONTOH", "direksi_komisaris": False, "sebelum_pct": 25.0,
         "setelah_pct": 24.0, "sebelum_lembar": 313_250_000, "setelah_lembar": 303_250_000,
         "perubahan_lembar": -10_000_000, "jual_lembar": 6_864_000, "harga_rata_jual": 72.1}
    it = IntelItem(kind="fakta_resmi", source="bei", source_url="https://www.idx.co.id/LK.pdf",
                   title="ABCD: LAPORAN KEPEMILIKAN", data=d)
    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [it])
    monkeypatch.setattr(stocks, "_trading_days", lambda sym, now, save: [])
    text = "\n".join(stocks.idx_whale_view("ABCD", now=datetime(2026, 12, 4, tzinfo=timezone.utc)).lines)
    assert "PT CONTOH: 25% → 24%, kurangi 10 jt lembar (rata-rata jual Rp72)" in text
