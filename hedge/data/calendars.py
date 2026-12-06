"""Kalender hari bursa akurat (BEI/XIDX & US/XNYS) via `pandas_market_calendars` dengan fallback hari kerja."""
from __future__ import annotations

import logging
from datetime import date, timedelta
from functools import lru_cache

log = logging.getLogger(__name__)

CALENDAR_CODE = {"IDX": "XIDX", "US": "XNYS"}


@lru_cache(maxsize=16)
def _trading_days_year(market: str, year: int) -> tuple[date, ...]:
    code = CALENDAR_CODE.get(market)
    if not code:
        return ()
    try:
        import pandas_market_calendars as mcal

        cal = mcal.get_calendar(code)
        days = cal.valid_days(start_date=f"{year}-01-01", end_date=f"{year}-12-31")
        return tuple(d.date() for d in days)
    except Exception as e:  # noqa: BLE001 - fallback aman ke weekday bila kalender gagal dimuat
        log.debug("Kalender %s (%s) gagal: %s", market, year, type(e).__name__)
        return ()


def _trading_days_span(market: str, start_year: int, end_year: int) -> list[date]:
    out: list[date] = []
    for y in range(start_year, end_year + 1):
        out.extend(_trading_days_year(market, y))
    return out


def next_trading_day(d: date, market: str = "IDX") -> date:
    """Hari bursa terdekat >= `d` (memperhitungkan libur nasional BEI/US bila kalender tersedia)."""
    days = _trading_days_span(market, d.year, d.year + 1)
    for td in days:
        if td >= d:
            return td
    cur = d
    while cur.weekday() >= 5:
        cur += timedelta(days=1)
    return cur


def add_trading_days(d: date, n: int, market: str = "IDX") -> date:
    """Maju `n` hari bursa setelah `d` (n=0 mengembalikan `d`)."""
    if n <= 0:
        return d
    days = [td for td in _trading_days_span(market, d.year, d.year + 1) if td > d]
    if len(days) >= n:
        return days[n - 1]
    cur = d
    left = n
    while left > 0:
        cur += timedelta(days=1)
        if cur.weekday() < 5:
            left -= 1
    return cur


def is_trading_day(d: date, market: str = "IDX") -> bool:
    if market == "CRYPTO":
        return True
    days = _trading_days_year(market, d.year)
    if days:
        return d in set(days)
    return d.weekday() < 5
