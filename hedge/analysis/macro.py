"""Snapshot angka makro untuk agent Makro."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

import httpx

from hedge.data import coingecko, prices

log = logging.getLogger(__name__)

MACRO_CACHE_KEY = "macro_cache"
MACRO_CACHE_TTL = timedelta(hours=4)

TICKERS = {
    "IHSG": "^JKSE",
    "S&P 500": "^GSPC",
    "Nasdaq": "^IXIC",
    "USD/IDR": "IDR=X",
    "US10Y": "^TNX",
    "BTC": "BTC-USD",
}


def _changes(ticker: str) -> dict | None:
    import yfinance as yf

    try:
        close = yf.Ticker(ticker).history(period="1mo", interval="1d")["Close"].dropna()
    except Exception as e:  # noqa: BLE001
        log.warning("Makro %s gagal: %s", ticker, e)  # log-aman: ticker indeks/kurs publik, bukan posisi
        return None
    if len(close) < 6:
        return None
    last = float(close.iloc[-1])
    return {
        "terakhir": round(last, 4),
        "chg_1h_pct": round((last / float(close.iloc[-2]) - 1) * 100, 2),
        "chg_5h_pct": round((last / float(close.iloc[-6]) - 1) * 100, 2),
    }


def _btc_dominance() -> float | None:
    try:
        r = httpx.get(f"{coingecko.BASE}/global", headers=coingecko.headers(), timeout=20)
        r.raise_for_status()
        return round(float(r.json()["data"]["market_cap_percentage"]["btc"]), 2)
    except Exception as e:  # noqa: BLE001
        log.warning("Dominasi BTC gagal: %s", e)
        return None


def snapshot() -> dict:
    """{nama: {terakhir, chg_1h_pct, chg_5h_pct} | None, 'Dominasi BTC %': float|None, 'fx_to_idr': float|None}."""
    snap: dict = {name: _changes(t) for name, t in TICKERS.items()}
    snap["Dominasi BTC %"] = _btc_dominance()
    usd = snap.get("USD/IDR")
    fx = usd["terakhir"] if usd else None
    if fx is None:
        try:
            fx = prices._usd_idr_spot()
        except Exception as e:  # noqa: BLE001
            log.warning("Kurs cadangan USD/IDR gagal: %s", e)
    snap["fx_to_idr"] = fx
    return snap


def _get_cache():
    if not os.environ.get("SUPABASE_URL"):
        return None
    from hedge.store import db

    return db.get_setting(MACRO_CACHE_KEY)


def _set_cache(value: dict) -> None:
    if not os.environ.get("SUPABASE_URL"):
        return
    from hedge.store import db

    db.set_setting(MACRO_CACHE_KEY, value)


def save_macro_cache(snap: dict, mv, *, now: datetime | None = None) -> None:
    """Simpan snapshot + pandangan makro ke `settings.macro_cache` untuk dipakai ulang 4 jam ke depan."""
    now = now or datetime.now(timezone.utc)
    try:
        _set_cache({"at": now.isoformat(), "snap": snap, "view": {"stance": mv.stance, "notes": mv.notes}})
    except Exception as e:  # noqa: BLE001
        log.info("Simpan cache makro gagal: %s", type(e).__name__)


def cached_macro_view(*, now: datetime | None = None, save: bool = True,
                      fetch_snap=None, ask_mv=None):
    """Kembalikan (snap, MacroView) dari cache 4 jam bila segar; selain itu tarik data + panggil AI makro."""
    from hedge.agents import roles

    now = now or datetime.now(timezone.utc)
    try:
        raw = _get_cache()
        if isinstance(raw, dict) and raw.get("at") and isinstance(raw.get("view"), dict):
            at = datetime.fromisoformat(str(raw["at"]))
            if now - at < MACRO_CACHE_TTL:
                mv = roles.MacroView(**raw["view"])
                snap = raw.get("snap") if isinstance(raw.get("snap"), dict) else {}
                return snap, mv
    except Exception as e:  # noqa: BLE001
        log.info("Baca cache makro gagal: %s", type(e).__name__)
    snap = (fetch_snap or snapshot)()
    mv = (ask_mv or roles.macro_view)(snap)
    if save:
        save_macro_cache(snap, mv, now=now)
    return snap, mv
