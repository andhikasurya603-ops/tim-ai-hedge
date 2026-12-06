"""Daftar aset per pasar beserta tier."""
from __future__ import annotations

import csv
import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from hedge import config
from hedge.data import coingecko, listings
from hedge.data.listings import CryptoListings, norm_us
from hedge.models import Asset

log = logging.getLogger(__name__)

DATA_DIR = listings.DATA_DIR
IDX_MANUAL = DATA_DIR / "idx_manual.csv"
CG_OVERRIDE = DATA_DIR / "coingecko_override.csv"
STABLECOINS = frozenset({"USDT", "USDC", "DAI", "BUSD", "FDUSD", "TUSD", "USDE", "PYUSD", "USDD", "IDRT",
                         "BIDR", "USDP", "RLUSD", "USD1", "USDS", "EURC", "XSGD", "IDRX", "USDY"})
IDX_VENUES = ["aplikasi sekuritas"]


def classify_tier(market: str, mcap: float | None, symbol: str) -> str:
    if market == "CRYPTO":
        if symbol.upper() in config.CRYPTO_MAJORS:
            return "MAJOR"
        return "ALT" if mcap and mcap >= config.CRYPTO_ALT_MCAP else "MICIN"
    if market == "IDX":
        if mcap and mcap >= config.IDX_L1_MCAP:
            return "L1"
        return "L2" if mcap and mcap >= config.IDX_L2_MCAP else "L3"
    if mcap and mcap >= config.US_L1_MCAP:
        return "L1"
    return "L2" if mcap and mcap >= config.US_L2_MCAP else "L3"


# ---------- IDX ----------

def _bei_list() -> list[dict]:
    r = httpx.get("https://www.idx.co.id/primary/StockData/GetSecuritiesStock",
                  params={"start": 0, "length": 9999}, headers=listings.UA, timeout=25)
    r.raise_for_status()
    rows = r.json()["data"]  # gagal kalau Cloudflare mengirim HTML
    return [{"symbol": x["Code"], "name": x.get("Name", ""), "mcap": None} for x in rows]


def _yf_idx_screen() -> list[dict]:
    import yfinance as yf
    from yfinance import EquityQuery

    q = EquityQuery("eq", ["exchange", "JKT"])
    out: list[dict] = []
    offset = 0
    while True:
        res = yf.screen(q, offset=offset, size=250, sortField="intradaymarketcap", sortAsc=False)
        quotes = res.get("quotes", [])
        for x in quotes:
            sym = str(x.get("symbol", "")).removesuffix(".JK")
            if sym:
                out.append({"symbol": sym, "name": x.get("longName") or x.get("shortName") or "",
                            "mcap": x.get("marketCap")})
        if len(quotes) < 250:
            break
        offset += 250
    if not out:
        raise RuntimeError("screener yfinance JKT kosong")
    return out


def _rows_to_idx_assets(rows: list[dict]) -> list[Asset]:
    seen: set[str] = set()
    out: list[Asset] = []
    for r in rows:
        sym = r["symbol"].upper()
        if sym in seen:
            continue
        seen.add(sym)
        mcap = float(r["mcap"]) if r.get("mcap") not in (None, "") else None
        out.append(Asset(symbol=sym, market="IDX", tier=classify_tier("IDX", mcap, sym), name=r.get("name") or "",
                         venues=list(IDX_VENUES), mcap=mcap))
    return out


def idx_universe(cache_loader: Callable[[], list[Asset]] | None = None, manual_path: Path = IDX_MANUAL,
                 warnings: list[str] | None = None) -> list[Asset]:
    """Urutan sumber: situs BEI → screener yfinance → cache DB → data/idx_manual.csv."""
    for name, fn in (("situs BEI", _bei_list), ("screener Yahoo", _yf_idx_screen)):
        try:
            rows = fn()
            if rows:
                return _rows_to_idx_assets(rows)
        except Exception as e:  # noqa: BLE001
            log.warning("Daftar emiten dari %s gagal: %s", name, e)
    if cache_loader is not None:
        try:
            cached = cache_loader()
            if cached:
                if warnings is not None:
                    warnings.append("Daftar emiten IDX memakai cache database")
                return cached
        except Exception as e:  # noqa: BLE001
            log.warning("Cache emiten IDX gagal: %s", e)
    if warnings is not None:
        warnings.append("Daftar emiten IDX memakai data/idx_manual.csv")
    with manual_path.open(newline="", encoding="utf-8") as f:
        return _rows_to_idx_assets(list(csv.DictReader(f)))


# ---------- US ----------

def _nasdaq_screener() -> list[dict]:
    r = httpx.get("https://api.nasdaq.com/api/screener/stocks",
                  params={"tableonly": "true", "limit": 10000, "download": "true"},
                  headers={**listings.UA, "Accept": "application/json"}, timeout=40)
    r.raise_for_status()
    out = []
    for x in r.json()["data"]["rows"]:
        try:
            price = float(str(x["lastsale"]).replace("$", "").replace(",", ""))
            mcap = float(str(x["marketCap"]).replace(",", "") or 0)
        except (ValueError, KeyError):
            continue
        out.append({"symbol": x["symbol"].strip(), "name": x.get("name", ""), "price": price, "mcap": mcap})
    return out


def us_universe(available: set[str] | None = None, warnings: list[str] | None = None) -> list[Asset]:
    """Saham AS harga ≥ US$1, mcap ≥ US$300 jt, dan tersedia di Ajaib.

    Kalau daftar Ajaib tidak diketahui (scrape dan CSV gagal/kosong), pasar US dilewati.
    """
    if available is None:
        available = listings.us_available()
    if not available:
        if warnings is not None:
            warnings.append("Saham US dilewati: daftar saham Ajaib tidak tersedia")
        return []
    avail = {norm_us(s) for s in available}
    out: list[Asset] = []
    for r in _nasdaq_screener():
        sym = norm_us(r["symbol"])
        if sym not in avail or r["price"] < config.US_MIN_PRICE or r["mcap"] < config.US_L3_MCAP:
            continue
        out.append(Asset(symbol=sym, market="US", tier=classify_tier("US", r["mcap"], sym), name=r["name"],
                         venues=["Ajaib"], mcap=r["mcap"]))
    return out


# ---------- Crypto ----------

def _read_overrides(path: Path = CG_OVERRIDE) -> dict[str, str]:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {r["symbol"].strip().upper(): r["coingecko_id"].strip() for r in csv.DictReader(f)
                if (r.get("symbol") or "").strip() and (r.get("coingecko_id") or "").strip()}


def _coingecko_mcaps(pages: int = 8) -> dict[str, float]:
    """Simbol → mcap USD. Simbol ganda: ambil mcap terbesar, kecuali ada override coin ID."""
    overrides = _read_overrides()
    best: dict[str, float] = {}
    by_id: dict[str, float] = {}
    with httpx.Client(timeout=30, headers=listings.UA) as c:
        for page in range(1, pages + 1):
            for attempt in range(3):
                r = c.get(f"{coingecko.BASE}/coins/markets", headers=coingecko.headers(),
                          params={"vs_currency": "usd", "order": "market_cap_desc", "per_page": 250, "page": page})
                if r.status_code == 429:
                    time.sleep(20 * (attempt + 1))
                    continue
                r.raise_for_status()
                break
            else:
                break
            rows = r.json()
            if not rows:
                break
            for x in rows:
                sym, mcap = str(x.get("symbol", "")).upper(), float(x.get("market_cap") or 0)
                by_id[x["id"]] = mcap
                if mcap > best.get(sym, -1):
                    best[sym] = mcap
            time.sleep(2.5)
    for sym, cid in overrides.items():
        if cid in by_id:
            best[sym] = by_id[cid]
    return best


MCAP_CACHE_KEY = "coingecko_mcaps_cache"
MCAP_CACHE_TTL = timedelta(days=7)


def _db_get(key: str):
    if not os.environ.get("SUPABASE_URL"):
        return None
    try:
        from hedge.store import db

        return db.get_setting(key)
    except Exception as e:  # noqa: BLE001
        log.debug("Baca cache mcap crypto gagal: %s", type(e).__name__)
        return None


def _db_set(key: str, value) -> None:
    if not os.environ.get("SUPABASE_URL"):
        return
    try:
        from hedge.store import db

        db.set_setting(key, value)
    except Exception as e:  # noqa: BLE001
        log.debug("Simpan cache mcap crypto gagal: %s", type(e).__name__)


def _cached_mcaps(now: datetime) -> dict[str, float] | None:
    raw = _db_get(MCAP_CACHE_KEY)
    if not isinstance(raw, dict) or not isinstance(raw.get("data"), dict):
        return None
    ts = raw.get("ts")
    if not ts:
        return None
    try:
        at = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    if now - at > MCAP_CACHE_TTL:
        return None
    return {str(k).upper(): float(v) for k, v in raw["data"].items() if v is not None}


def crypto_universe(cl: CryptoListings | None = None, warnings: list[str] | None = None) -> list[Asset]:
    cl = cl or listings.crypto_listings()
    if warnings is not None:
        warnings.extend(cl.warnings)
    now = datetime.now(timezone.utc)
    mcaps: dict[str, float] = {}
    try:
        mcaps = _coingecko_mcaps()
        if mcaps:
            _db_set(MCAP_CACHE_KEY, {"ts": now.isoformat(), "data": mcaps})
    except Exception as e:  # noqa: BLE001
        log.warning("Mcap CoinGecko gagal: %s", e)
    if not mcaps:
        cached = _cached_mcaps(now)
        if cached:
            mcaps = cached
            if warnings is not None:
                warnings.append("Mcap crypto memakai cache database")
        elif warnings is not None:
            warnings.append("Mcap crypto (CoinGecko) gagal; tier selain majors dianggap micin")
    out: list[Asset] = []
    for sym, venues in sorted(cl.by_symbol.items()):
        if sym in STABLECOINS:
            continue
        mcap = mcaps.get(sym)
        out.append(Asset(symbol=sym, market="CRYPTO", tier=classify_tier("CRYPTO", mcap, sym), name=sym,
                         venues=list(venues), mcap=mcap))
    return out
