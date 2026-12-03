"""Metrik fundamental saham dari yfinance (gratis). Gagal → dict kosong."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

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


def metrics(symbol: str, market: str) -> dict:
    import yfinance as yf

    ticker = f"{symbol}.JK" if market == "IDX" else symbol
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception as e:  # noqa: BLE001
        log.warning("Fundamental satu aset gagal: %s", type(e).__name__)
        return {}
    return {k: info.get(v) for k, v in FIELDS.items() if info.get(v) is not None}
