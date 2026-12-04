"""Reputasi sumber rumor: rumor yang terbukti menambah `hits`, yang terbantah menambah `misses`.

- Dalam 14 hari ada `fakta_resmi` searah tentang aset yang sama → hit.
- Dibantah fakta resmi (arah berlawanan), atau harga bergerak ≥ 2 ATR berlawanan arah dalam 14 hari → miss.
- Arah rumor dibaca dari `intel_items.direction`. Rumor netral/tanpa arah ditandai selesai tanpa dinilai.
Tiap rumor dinilai sekali (ditandai di `intel_items.data.reputasi`).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import pandas as pd

from hedge.analysis.indicators import atr
from hedge.data import prices
from hedge.models import Asset
from hedge.store import db

log = logging.getLogger(__name__)

WINDOW = timedelta(days=14)
ATR_MOVE = 2.0
OPPOSITE = {"positif": "negatif", "negatif": "positif"}


def _dt(v) -> datetime:
    return v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _price_against(market: str, symbol: str, direction: str, start: datetime, end: datetime) -> bool | None:
    """True kalau harga bergerak ≥ 2 ATR melawan arah rumor dalam jendela; None kalau data tidak ada."""
    df = prices.fetch_daily(Asset(symbol, market, "L1" if market != "CRYPTO" else "ALT"), days=60)
    if df is None or len(df) < 20:
        return None
    idx = df.index if df.index.tz is not None else df.index.tz_localize("UTC")
    df = df.set_axis(idx)
    before = df[df.index < pd.Timestamp(start)]
    after = df[(df.index >= pd.Timestamp(start)) & (df.index <= pd.Timestamp(end))]
    if len(before) < 15 or after.empty:
        return None
    a = atr(before)
    base = float(before["close"].iloc[-1])
    if direction == "positif":
        return base - float(after["low"].min()) >= ATR_MOVE * a
    return float(after["high"].max()) - base >= ATR_MOVE * a


def score_rumor(r: dict, now: datetime) -> str | None:
    """'hit' | 'miss' | 'netral' | None (belum bisa dinilai)."""
    direction = r.get("direction")
    if direction not in OPPOSITE:
        return "netral"
    start = _dt(r["published_at"])
    end = min(start + WINDOW, now)
    verdicts = []
    for market, symbol in r.get("assets") or []:
        for o in db.official_for(market, symbol, start, start + WINDOW):
            if _dt(o["published_at"]) > now:
                continue
            if o.get("direction") == direction:
                verdicts.append("hit")
            elif o.get("direction") == OPPOSITE[direction]:
                verdicts.append("miss")
    if verdicts:
        return verdicts[0]
    if now < start + WINDOW:
        return None  # tunggu sampai jendela 14 hari selesai
    for market, symbol in r.get("assets") or []:
        try:
            if _price_against(market, symbol, direction, start, end):
                return "miss"
        except Exception as e:  # noqa: BLE001
            log.info("Harga untuk reputasi gagal: %s", type(e).__name__)
    return "netral"


def update_reputation(since: datetime, *, now: datetime | None = None) -> dict[str, int]:
    """Nilai rumor yang belum dinilai sejak `since − 14 hari`. Kembalikan jumlah hit/miss."""
    now = now or datetime.now(timezone.utc)
    out = {"hit": 0, "miss": 0}
    for r in db.rumors_unscored(since - WINDOW):
        verdict = score_rumor(r, now)
        if verdict is None:
            continue
        if verdict in out:
            db.add_reputation(r["source"], int(verdict == "hit"), int(verdict == "miss"))
            out[verdict] += 1
        db.mark_rumor_scored(r["id"], verdict)
    return out
