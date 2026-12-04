"""Snapshot angka makro untuk agent Makro."""
from __future__ import annotations

import logging

import httpx

from hedge.data import coingecko, prices

log = logging.getLogger(__name__)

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
