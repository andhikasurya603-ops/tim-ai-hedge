"""Metrik fundamental saham dari yfinance (gratis) dengan cache 7 hari di DB. Gagal → dict kosong."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

CACHE_KEY = "fundamental_cache"
CACHE_TTL = timedelta(days=7)
CACHE_MAX = 400

FIELDS = {
    "laba_bersih": "netIncomeToCommon",
    "eps": "trailingEps",
    "pertumbuhan_pendapatan": "revenueGrowth",
    "pertumbuhan_laba": "earningsGrowth",
    "der": "debtToEquity",
    "per": "trailingPE",
    "pbv": "priceToBook",
    "roe": "returnOnEquity",
    "margin_laba": "profitMargins",
    "arus_kas_bebas": "freeCashflow",
    "dividen_yield": "dividendYield",
    "sektor": "sector",
}


def _db_get(key: str):
    if not os.environ.get("SUPABASE_URL"):
        return None
    try:
        from hedge.store import db

        return db.get_setting(key)
    except Exception as e:  # noqa: BLE001
        log.debug("Baca cache fundamental gagal: %s", type(e).__name__)
        return None


def _db_set(key: str, value) -> None:
    if not os.environ.get("SUPABASE_URL"):
        return
    try:
        from hedge.store import db

        db.set_setting(key, value)
    except Exception as e:  # noqa: BLE001
        log.debug("Simpan cache fundamental gagal: %s", type(e).__name__)


def _fresh(entry: object, now: datetime) -> dict | None:
    if not isinstance(entry, dict) or not isinstance(entry.get("data"), dict):
        return None
    ts = entry.get("ts")
    if not ts:
        return None
    try:
        at = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return entry["data"] if now - at <= CACHE_TTL else None


def _prune(cache: dict, now: datetime) -> dict:
    fresh = {k: v for k, v in cache.items() if _fresh(v, now) is not None}
    if len(fresh) <= CACHE_MAX:
        return fresh
    ordered = sorted(fresh.items(), key=lambda kv: str(kv[1].get("ts", "")), reverse=True)[:CACHE_MAX]
    return dict(ordered)


def metrics(symbol: str, market: str, *, use_cache: bool = True, now: datetime | None = None) -> dict:
    import yfinance as yf

    now = now or datetime.now(timezone.utc)
    ckey = f"{market.upper()}:{symbol.upper()}"
    cache: dict = {}
    if use_cache:
        raw = _db_get(CACHE_KEY)
        if isinstance(raw, dict):
            cache = raw
            hit = _fresh(cache.get(ckey), now)
            if hit is not None:
                return dict(hit)

    ticker = f"{symbol}.JK" if market == "IDX" else symbol
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception as e:  # noqa: BLE001
        log.warning("Fundamental satu aset gagal: %s", type(e).__name__)
        return {}
    out = {k: info.get(v) for k, v in FIELDS.items() if info.get(v) is not None}
    if use_cache and out:
        nxt = _prune({**cache, ckey: {"ts": now.isoformat(), "data": out}}, now)
        _db_set(CACHE_KEY, nxt)
    return out
