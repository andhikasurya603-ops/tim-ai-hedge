"""Mesin siklus rekomendasi (fungsi murni), port dari supabase/functions/_shared/lifecycle.ts.

Aturan IDENTIK dengan versi TypeScript, dijaga fixture bersama tests/fixtures/lifecycle_cases.json:
menunggu → aktif → (tp1 → tp2 | trailing) | sl | kedaluwarsa; menunggu → tidak_terisi.
Dalam satu bar: SL dicek dulu, baru TP (konservatif). Gap melewati SL keluar di open.
Dipakai backtester supaya hasil simulasi memakai logika yang sama dengan monitor.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, replace
from datetime import datetime
from typing import Literal

Status = Literal["menunggu", "aktif", "tp1", "tp2", "trailing", "sl", "kedaluwarsa", "tidak_terisi"]
EventKind = Literal["aktif", "tp1", "tp2", "trailing", "sl", "kedaluwarsa", "tidak_terisi"]

OPEN_STATUSES: tuple[str, ...] = ("menunggu", "aktif", "tp1")
FINAL_STATUSES: tuple[str, ...] = ("tp2", "trailing", "sl", "kedaluwarsa", "tidak_terisi")


@dataclass(frozen=True)
class Bar:
    open: float
    high: float
    low: float
    close: float
    last_t: float | None = None  # ms, awal candle terakhir yang tercakup (tidak dipakai step)


@dataclass(frozen=True)
class Event:
    kind: EventKind
    price: float


@dataclass(frozen=True)
class RecState:
    status: Status
    entry_low: float
    entry_high: float
    sl: float
    tp1: float
    tp2: float
    atr: float
    trail_mult: float
    high_since: float
    stop_current: float
    expires_at: datetime | str
    entry_price: float | None = None
    fill_price: float | None = None
    filled_at: str | None = None
    last_price: float | None = None
    force_exit_reason: str | None = None

    @classmethod
    def from_dict(cls, d: dict) -> "RecState":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})


def _ts(x: datetime | str) -> float:
    if isinstance(x, datetime):
        return x.timestamp()
    return datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp()


def _iso(x: datetime | str) -> str:
    return x if isinstance(x, str) else x.isoformat()


def is_open(status: str) -> bool:
    return status in OPEN_STATUSES


def step(rec: RecState, bar: Bar | None, now: datetime | str) -> tuple[RecState, list[Event]]:
    r = rec
    events: list[Event] = []
    if not is_open(r.status):
        return r, events

    # Kedaluwarsa (atau tutup paksa, mis. delist) diproses lebih dulu, sebelum TP/SL dari bar sesudahnya.
    if r.force_exit_reason or _ts(now) >= _ts(r.expires_at):
        price = next(p for p in (bar.close if bar else None, r.last_price, r.entry_price, r.entry_high)
                     if p is not None)
        kind: EventKind = "tidak_terisi" if r.status == "menunggu" else "kedaluwarsa"
        return replace(r, status=kind), [Event(kind, price)]
    if bar is None:
        return r, events

    just_filled = False
    if r.status == "menunggu":
        if bar.low > r.entry_high:
            return r, events
        fill = min(r.entry_high, bar.open)
        r = replace(r, status="aktif", entry_price=fill, fill_price=fill, filled_at=_iso(now), high_since=fill)
        events.append(Event("aktif", fill))
        just_filled = True

    # SL / trailing stop dulu.
    if bar.low <= r.stop_current:
        kind = "trailing" if r.status == "tp1" else "sl"
        entry = r.entry_price if r.entry_price is not None else r.stop_current
        # Bar pengisian: keluar tidak mungkin di atas harga isi (gap di bawah SL → keluar di open).
        price = min(r.stop_current, entry) if just_filled else min(r.stop_current, bar.open)
        events.append(Event(kind, price))
        return replace(r, status=kind), events
    if just_filled:
        # Urutan di dalam bar tidak diketahui: TP tidak dihitung pada bar pengisian.
        return r, events

    tp1_this_bar = False
    if r.status == "aktif" and bar.high >= r.tp1:
        tp1_this_bar = True
        events.append(Event("tp1", r.tp1))
        entry = r.entry_price if r.entry_price is not None else r.stop_current
        r = replace(r, status="tp1", stop_current=max(r.stop_current, entry))
    if r.status == "tp1" and bar.high >= r.tp2:
        events.append(Event("tp2", r.tp2))
        return replace(r, status="tp2"), events

    r = replace(r, high_since=max(r.high_since, bar.high))
    # Trailing mulai bar berikutnya setelah TP1 (urutan di dalam bar TP1 tidak diketahui).
    if r.status == "tp1" and not tp1_this_bar:
        r = replace(r, stop_current=max(r.stop_current, r.high_since - r.trail_mult * r.atr))
    return r, events
