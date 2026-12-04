"""Kalender katalis 30 hari: makro (CSV + rilis inflasi BPS), aksi korporasi dari keterbukaan BEI,
laporan keuangan & dividen (yfinance), token unlock (dataset emissions DefiLlama), listing baru exchange."""
from __future__ import annotations

import csv
import json
import logging
import re
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from hedge.data import coingecko
from hedge.intel.normalize import IntelItem

log = logging.getLogger(__name__)

DATA = Path(__file__).resolve().parents[2] / "data"
MACRO_CSV = DATA / "macro_calendar.csv"
CACHE = DATA / "cache"
EMISSIONS_LIST = "https://defillama-datasets.llama.fi/emissionsProtocolsList"
EMISSIONS_ONE = "https://defillama-datasets.llama.fi/emissions/{slug}"
BPS_URL = "https://www.bps.go.id/id/pressrelease"

Kind = Literal["laporan_keuangan", "dividen", "rups", "ipo", "listing", "unlock", "fomc", "inflasi", "lainnya"]


class Catalyst(BaseModel):
    date: date
    market: Literal["IDX", "US", "CRYPTO"]
    symbol: str | None = None
    kind: Kind
    title: str
    source_url: str | None = None
    data: dict[str, Any] | None = None

    def row(self) -> dict:
        return {"date": self.date.isoformat(), "market": self.market, "symbol": self.symbol, "kind": self.kind,
                "title": self.title, "source_url": self.source_url, "data": self.data}


def _in(d: date, today: date, horizon: int) -> bool:
    return today <= d <= today + timedelta(days=horizon)


# ---------- makro ----------

def _first_weekday(y: int, m: int) -> date:
    d = date(y, m, 1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def load_macro_calendar(today: date, horizon_days: int = 30, path: Path = MACRO_CSV) -> list[Catalyst]:
    out: list[Catalyst] = []
    if path.exists():
        with path.open(encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                try:
                    d = date.fromisoformat(r["date"].strip())
                except (KeyError, ValueError):
                    continue
                if _in(d, today, horizon_days):
                    out.append(Catalyst(date=d, market=r["market"].strip(), kind=r["kind"].strip(),
                                        title=r["title"].strip(), source_url=(r.get("source_url") or "").strip() or None))
    # Rilis inflasi Indonesia: BPS merilis di hari kerja pertama tiap bulan (perkiraan, libur nasional diabaikan).
    y, m = today.year, today.month
    for _ in range(horizon_days // 28 + 2):
        d = _first_weekday(y, m)
        if _in(d, today, horizon_days):
            out.append(Catalyst(date=d, market="IDX", kind="inflasi",
                                title="Rilis inflasi Indonesia (BPS), tanggal perkiraan", source_url=BPS_URL))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# ---------- aksi korporasi dari keterbukaan informasi ----------

BULAN = {"januari": 1, "februari": 2, "maret": 3, "april": 4, "mei": 5, "juni": 6, "juli": 7, "agustus": 8,
         "september": 9, "oktober": 10, "november": 11, "desember": 12}
KEYWORDS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"dividen|dividend|cum date|cum dividen", re.I), "dividen"),
    (re.compile(r"\brups|rapat umum pemegang saham", re.I), "rups"),
    (re.compile(r"right issue|rights issue|hmetd|stock split|pemecahan saham|reverse split", re.I), "lainnya"),
    (re.compile(r"penawaran umum perdana|\bipo\b", re.I), "ipo"),
]


def _dates_in(text: str) -> list[date]:
    out = []
    for y, m, d in re.findall(r"(20\d\d)-(\d\d)-(\d\d)", text):
        try:
            out.append(date(int(y), int(m), int(d)))
        except ValueError:
            pass
    for d, mon, y in re.findall(r"(\d{1,2})\s+(" + "|".join(BULAN) + r")\s+(20\d\d)", text, re.I):
        try:
            out.append(date(int(y), BULAN[mon.lower()], int(d)))
        except ValueError:
            pass
    return out


def from_disclosures(items: Iterable[IntelItem], today: date, horizon_days: int = 30) -> list[Catalyst]:
    out = []
    for it in items:
        if it.kind != "fakta_resmi" or not it.assets:
            continue
        text = f"{it.title} {it.summary or ''}"
        kind = next((k for pat, k in KEYWORDS if pat.search(text)), None)
        if not kind:
            continue
        future = [d for d in _dates_in(text) if _in(d, today, horizon_days)]
        if not future:
            continue  # tanggal pelaksanaan tidak diketahui: tidak dijadikan katalis
        for market, sym in it.assets:
            out.append(Catalyst(date=min(future), market=market, symbol=sym, kind=kind, title=it.title[:300],
                                source_url=it.source_url))
    return out


def from_listings(items: Iterable[IntelItem]) -> list[Catalyst]:
    out = []
    for it in items:
        d = it.data or {}
        if d.get("jenis") == "listing_baru" and d.get("symbol"):
            when = (it.published_at or it.fetched_at).date()
            out.append(Catalyst(date=when, market="CRYPTO", symbol=d["symbol"], kind="listing", title=it.title,
                                source_url=it.source_url))
    return out


# ---------- laporan keuangan & dividen (yfinance) ----------

def earnings_calendar(keys: Iterable[tuple[str, str]], today: date, horizon_days: int = 30) -> list[Catalyst]:
    import yfinance as yf

    out = []
    for market, sym in keys:
        if market not in ("IDX", "US"):
            continue
        ticker = f"{sym}.JK" if market == "IDX" else sym
        try:
            cal = yf.Ticker(ticker).calendar or {}
        except Exception as e:  # noqa: BLE001
            log.info("Kalender satu emiten gagal: %s", type(e).__name__)
            continue
        url = f"https://finance.yahoo.com/quote/{ticker}"
        for d in cal.get("Earnings Date") or []:
            if isinstance(d, date) and _in(d, today, horizon_days):
                out.append(Catalyst(date=d, market=market, symbol=sym, kind="laporan_keuangan",
                                    title=f"{sym}: jadwal laporan keuangan", source_url=url))
                break
        ex = cal.get("Ex-Dividend Date")
        if isinstance(ex, date) and _in(ex, today, horizon_days):
            out.append(Catalyst(date=ex, market=market, symbol=sym, kind="dividen",
                                title=f"{sym}: tanggal ex-dividen", source_url=url))
    return out


# ---------- token unlock ----------

def _emissions_fetch(slug: str) -> dict:
    with httpx.Client(timeout=60, follow_redirects=True) as c:
        r = c.get(EMISSIONS_ONE.format(slug=slug))
        r.raise_for_status()
        return r.json()


def _emissions_protocols() -> list[str]:
    with httpx.Client(timeout=30, follow_redirects=True) as c:
        r = c.get(EMISSIONS_LIST)
        r.raise_for_status()
        return list(r.json())


def unlocks(today: date, horizon_days: int, *, listed: dict[str, str], circulating: dict[str, float],
            protocols: list[str] | None = None, fetch: Callable[[str], dict] = _emissions_fetch,
            max_fetch: int = 80) -> list[Catalyst]:
    """Unlock cliff terjadwal untuk koin yang bisa dibeli (listed: coingecko_id → simbol).

    `pct_circ` = jumlah / suplai beredar × 100; None ("tidak diketahui") kalau suplai beredar tidak ada.
    Hanya protokol yang slug-nya sama dengan coingecko_id koin listed yang diunduh (dataset per protokol besar).
    """
    protocols = _emissions_protocols() if protocols is None else protocols
    wanted = [p for p in protocols if p in listed][:max_fetch]
    out: list[Catalyst] = []
    for slug in wanted:
        try:
            d = fetch(slug)
        except Exception as e:  # noqa: BLE001
            log.info("Emissions %s gagal: %s", slug, type(e).__name__)
            continue
        gid = d.get("gecko_id") or slug
        sym = listed.get(gid) or listed.get(slug)
        if not sym:
            continue
        per_day: dict[date, float] = {}
        for ev in (d.get("metadata") or {}).get("events") or []:
            if ev.get("unlockType") != "cliff" or ev.get("kind", "scheduled") != "scheduled":
                continue
            when = datetime.fromtimestamp(int(ev.get("timestamp") or 0), tz=timezone.utc).date()
            if not _in(when, today, horizon_days):
                continue
            per_day[when] = per_day.get(when, 0.0) + sum(float(x) for x in ev.get("noOfTokens") or [])
        circ = circulating.get(gid) or circulating.get(slug)
        for when, amount in sorted(per_day.items()):
            amt = int(round(amount)) if amount >= 1000 else round(amount, 4)
            pct = round(amount / circ * 100, 3) if circ else None
            out.append(Catalyst(date=when, market="CRYPTO", symbol=sym, kind="unlock",
                                title=f"{sym}: unlock token terjadwal", data={"amount": amt, "pct_circ": pct},
                                source_url=f"https://defillama.com/unlocks/{slug}"))
    return out


def coingecko_listed(symbols: set[str]) -> tuple[dict[str, str], dict[str, float]]:
    """(coingecko_id → simbol, coingecko_id → suplai beredar) untuk simbol yang bisa dibeli. Cache harian."""
    path = CACHE / "coingecko_markets.json"
    rows: list[dict] = []
    try:
        if path.exists() and datetime.now().timestamp() - path.stat().st_mtime < 86400:
            rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    if not rows:
        with httpx.Client(timeout=30) as c:
            for page in (1, 2, 3, 4):
                r = c.get(f"{coingecko.BASE}/coins/markets", headers=coingecko.headers(),
                          params={"vs_currency": "usd", "order": "market_cap_desc", "per_page": 250, "page": page})
                if r.status_code != 200:
                    break
                rows += [{"id": x["id"], "symbol": x["symbol"], "circulating_supply": x.get("circulating_supply")}
                         for x in r.json()]
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            path.write_bytes(json.dumps(rows).encode())
        except OSError:
            pass
    listed, circ = {}, {}
    for x in rows:
        s = (x.get("symbol") or "").upper()
        if s in symbols and x["id"] not in listed and s not in listed.values():
            listed[x["id"]] = s
            if x.get("circulating_supply"):
                circ[x["id"]] = float(x["circulating_supply"])
    return listed, circ


# ---------- gabungan ----------

def collect_catalysts(today: date, horizon_days: int = 30, *, focus: set[tuple[str, str]] | None = None,
                      intel_items: list[IntelItem] | None = None, crypto_symbols: set[str] | None = None,
                      failures: list[str] | None = None) -> list[Catalyst]:
    failures = failures if failures is not None else []
    out: list[Catalyst] = []

    def safe(label, fn):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            log.warning("Katalis %s gagal: %s", label, type(e).__name__)
            failures.append(f"Katalis {label}: {type(e).__name__}")
            return []

    out += safe("makro", lambda: load_macro_calendar(today, horizon_days))
    out += safe("aksi korporasi", lambda: from_disclosures(intel_items or [], today, horizon_days))
    out += safe("listing", lambda: from_listings(intel_items or []))
    if focus:
        out += safe("laporan keuangan", lambda: earnings_calendar(focus, today, horizon_days))
    if crypto_symbols:
        def _unl():
            listed, circ = coingecko_listed(crypto_symbols)
            return unlocks(today, horizon_days, listed=listed, circulating=circ)
        out += safe("unlock", _unl)
    seen, uniq = set(), []
    for c in out:
        k = (c.date, c.market, c.symbol, c.kind, c.title)
        if k not in seen:
            seen.add(k)
            uniq.append(c)
    return sorted(uniq, key=lambda c: (c.date, c.market, c.symbol or ""))
