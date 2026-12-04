"""Arus bersih harian ETF spot AS untuk BTC, ETH, dan SOL dari tabel Farside Investors (gratis, tanpa kunci).

Ini jejak pemain besar untuk koin native: dana institusi masuk/keluar lewat ETF. Exchange netflow on-chain
(CryptoQuant, Glassnode, Arkham) berbayar atau butuh akun, jadi tidak dipakai. Nilai tabel dalam US$ juta,
angka dalam kurung = arus keluar, "-" = belum dilaporkan.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

import httpx

PAGES = {"BTC": "btc", "ETH": "eth", "SOL": "sol"}
URL = "https://farside.co.uk/{page}/"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36"}
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
WINDOWS = (5, 10)
_cache: dict[tuple[str, date], dict] = {}


def _client() -> httpx.Client:
    return httpx.Client(headers=UA, timeout=30, follow_redirects=True)


def _day(s: str) -> date | None:
    m = re.fullmatch(r"(\d{1,2}) ([A-Za-z]{3}) (\d{4})", s.strip())
    if not m or m.group(2).lower() not in MONTHS:
        return None
    return date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))


def _musd(s: str) -> float | None:
    s = s.strip().replace(",", "")
    neg = s.startswith("(") and s.endswith(")")
    try:
        v = float(s.strip("()"))
    except ValueError:
        return None
    return (-v if neg else v) * 1e6


def parse(html: str) -> list[tuple[date, float]]:
    """[(tanggal, arus bersih total US$)] terbaru dulu; kolom terakhir tabel pertama = Total."""
    from selectolax.lexbor import LexborHTMLParser

    tables = LexborHTMLParser(html).css("table")
    if not tables:
        raise ValueError("tabel Farside tidak ditemukan")
    out = []
    for tr in tables[0].css("tr"):
        cells = [c.text(strip=True) for c in tr.css("th,td")]
        if len(cells) < 2:
            continue
        d, total = _day(cells[0]), _musd(cells[-1])
        if d and total is not None:
            out.append((d, total))
    if not out:
        raise ValueError("tabel Farside tanpa baris harian")
    return sorted(out, reverse=True)


def summarize(days: list[tuple[date, float]]) -> dict:
    d: dict = {"tanggal": days[0][0].isoformat(), "net_1h_usd": days[0][1]}
    for n in WINDOWS:
        if len(days) >= n:
            d[f"net_{n}h_usd"] = sum(v for _, v in days[:n])
    sign = days[0][1] > 0
    streak = 0
    for _, v in days:
        if v == 0 or (v > 0) != sign:
            break
        streak += 1
    if streak:
        d["hari_masuk_beruntun" if sign else "hari_keluar_beruntun"] = streak
    return d


def snapshot(base: str, now: datetime | None = None) -> dict | None:
    """Ringkasan arus ETF; None kalau koin tidak punya ETF spot AS. Raise kalau halaman gagal dibaca."""
    page = PAGES.get(base.upper())
    if page is None:
        return None
    key = (page, (now or datetime.now(timezone.utc)).date())
    if key not in _cache:
        with _client() as c:
            r = c.get(URL.format(page=page))
            r.raise_for_status()
            _cache[key] = summarize(parse(r.text))
    return _cache[key]


def lines(base: str, d: dict) -> list[str]:
    from hedge.report.format import BULAN, fmt_big

    def usd(x: float) -> str:
        return fmt_big(x, prefix="US$", signed=True)

    t = date.fromisoformat(d["tanggal"])
    parts = [f"{t.day} {BULAN[t.month]}: {usd(d['net_1h_usd'])}"]
    parts += [f"{n} hari {usd(d[f'net_{n}h_usd'])}" for n in WINDOWS if f"net_{n}h_usd" in d]
    line = f"ETF spot {base.upper()} di AS (Farside), " + " · ".join(parts)
    if d.get("hari_masuk_beruntun", 0) >= 3:
        line += f"; masuk {d['hari_masuk_beruntun']} hari beruntun"
    elif d.get("hari_keluar_beruntun", 0) >= 3:
        line += f"; keluar {d['hari_keluar_beruntun']} hari beruntun"
    return [line]
