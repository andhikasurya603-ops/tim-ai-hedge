"""Isi laporan kepemilikan saham (≥5% atau perubahan ≥1%) yang diteruskan KSEI lewat pengumuman BEI.

Lampiran PDF ada di www.idx.co.id (403 untuk bot); berkas yang sama tersedia di www.idx.id. Pengurai membaca
nama pemilik, hak suara sebelum/sesudah, dan baris transaksi beli/jual. Gagal → item tetap berisi judul saja.
"""
from __future__ import annotations

import io
import logging
import re
from datetime import date

from hedge.data import relay

log = logging.getLogger(__name__)

MAX_PER_RUN = 25
MAX_PAGES = 6
BULAN = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7, "agu": 8, "agt": 8,
         "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "des": 12, "dec": 12}
NUM = r"(\d[\d.]*(?:,\d+)?)"
# baris bisa diawali sisa teks kolom lain kalau terpotong pergantian halaman, jadi tidak dikunci ke awal baris
ROW = re.compile(r"\b(Pembelian|Penjualan)\s+(?:Tidak\s+)?Langsung\b[^\n]*?\s" + NUM + r"\s+Saham\b[^\d\n]*?" + NUM +
                 r"\s+(\d{1,2})-\s*([A-Za-z]{3})-\s*(\d{4})")


def _num(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


def _field(text: str, label: str) -> str | None:
    m = re.search(re.escape(label) + r"\s*:[ \t]*([^\n]*)", text)
    return m.group(1).strip() if m else None


def _field_num(text: str, label: str) -> float | None:
    v = _field(text, label)
    m = re.match(NUM, v or "")
    return _num(m.group(1)) if m else None


def parse(text: str) -> dict | None:
    """Ringkasan laporan; None kalau teks bukan laporan kepemilikan KSEI."""
    after = _field_num(text, "Hak Suara Setelah Transaksi")
    if after is None:
        return None
    d: dict = {"jenis": "kepemilikan", "pemilik": _field(text, "Nama (sesuai SID)") or None}
    dk = (_field(text, "Anggota Direksi/Dewan Komisaris") or "").lower()
    d["direksi_komisaris"] = dk.startswith("ya") if dk else None
    jab = _field(text, "Jabatan")
    if jab:
        d["jabatan"] = jab
    d["sebelum_pct"] = _field_num(text, "Hak Suara Sebelum Transaksi")
    d["setelah_pct"] = after
    for key, label in (("sebelum_lembar", "Jumlah Saham Sebelum Transaksi"),
                       ("setelah_lembar", "Jumlah Saham Setelah Transaksi")):
        v = _field_num(text, label)
        d[key] = round(v) if v is not None else None
    buy = sell = buy_val = sell_val = 0.0
    dates: list[date] = []
    for m in ROW.finditer(text):
        qty, price = _num(m.group(2)), _num(m.group(3))
        if m.group(1) == "Pembelian":
            buy, buy_val = buy + qty, buy_val + qty * price
        else:
            sell, sell_val = sell + qty, sell_val + qty * price
        mon = BULAN.get(m.group(5).lower())
        if mon:
            try:
                dates.append(date(int(m.group(6)), mon, int(m.group(4))))
            except ValueError:
                pass
    # angka resmi = selisih kepemilikan; baris transaksi bisa tidak lengkap (teks PDF terpotong antarhalaman),
    # jadi jumlah beli/jual dari baris hanya dipakai untuk harga rata-rata
    if d["sebelum_lembar"] is not None and d["setelah_lembar"] is not None:
        d["perubahan_lembar"] = d["setelah_lembar"] - d["sebelum_lembar"]
    d["beli_lembar"], d["jual_lembar"] = round(buy), round(sell)
    d["beli_nilai_rp"], d["jual_nilai_rp"] = round(buy_val), round(sell_val)
    d["harga_rata_beli"] = buy_val / buy if buy else None
    d["harga_rata_jual"] = sell_val / sell if sell else None
    d["transaksi_terakhir"] = max(dates).isoformat() if dates else None
    pengendali = (_field(text, "Keterangan Pengendali") or "").lower()
    if pengendali:
        d["pengendali"] = pengendali.startswith("ya")
    return d


def pdf_url(url: str) -> str:
    """www.idx.co.id menolak bot (403); domain www.idx.id menyajikan berkas yang sama."""
    return re.sub(r"^https?://(www\.)?idx\.co\.id/", "https://www.idx.id/", url)


def extract_pdf_bytes(data: bytes, max_pages: int = MAX_PAGES, max_chars: int = 200_000) -> str:
    """Ekstrak teks PDF dengan menjaga tata letak tabel (`pdfplumber`), fallback aman ke `pypdf`."""
    try:
        import pdfplumber

        parts: list[str] = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages[:max_pages]:
                txt = page.extract_text(layout=True) or ""
                if not txt.strip():
                    txt = page.extract_text() or ""
                if txt:
                    parts.append(txt)
                if sum(map(len, parts)) > max_chars:
                    break
        out = "\n".join(parts).strip()
        if out:
            return out
    except Exception as e:  # noqa: BLE001
        log.debug("pdfplumber gagal, fallback pypdf: %s", type(e).__name__)
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    parts = []
    for p in reader.pages[:max_pages]:
        parts.append(p.extract_text() or "")
        if sum(map(len, parts)) > max_chars:
            break
    return "\n".join(parts)


def _pdf_text(url: str) -> str:
    data = relay.get_bytes(pdf_url(url), magic=b"%PDF-")
    return extract_pdf_bytes(data, max_pages=MAX_PAGES)


def enrich(items: list) -> int:
    """Isi `data` item kepemilikan dengan hasil urai PDF (maks MAX_PER_RUN per job). Kembalikan jumlah gagal."""
    failed = tried = 0
    for it in items:
        if (it.data or {}).get("jenis") != "kepemilikan" or "setelah_pct" in it.data:
            continue
        if tried >= MAX_PER_RUN:
            break
        tried += 1
        try:
            parsed = parse(_pdf_text(it.source_url))
        except Exception as e:  # noqa: BLE001 - PDF gagal: item tetap berisi judul saja
            log.info("Laporan KSEI gagal: %s", type(e).__name__)
            failed += 1
            continue
        if parsed:
            it.data = {**it.data, **parsed}
    return failed
