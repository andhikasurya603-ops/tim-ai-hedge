"""Disiplin jurnal: seberapa patuh posisi user terhadap rekomendasi dan alert."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from hedge.store import db

SL_GRACE = timedelta(hours=24)  # masih wajar kalau dijual dalam 24 jam setelah alert SL
STOP_KINDS = ("sl", "trailing")
ALERT_KINDS = ("sl", "trailing", "tp2", "kedaluwarsa")


@dataclass
class Discipline:
    n_positions: int = 0
    without_rec: list[str] = field(default_factory=list)
    held_after_sl: list[str] = field(default_factory=list)
    sold_before_tp1: list[str] = field(default_factory=list)
    avg_entry_gap_pct: float | None = None  # + = beli di atas zona masuk, − = di bawah


def _dt(v) -> datetime | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _gap_pct(price: float, low: float, high: float) -> float:
    if price > high:
        return (price - high) / high * 100
    if price < low:
        return (price - low) / low * 100
    return 0.0


def evaluate(positions: list[dict], recs: dict[str, dict], events: dict[str, list[tuple[str, datetime]]],
             now: datetime) -> Discipline:
    d = Discipline(n_positions=len(positions))
    gaps: list[float] = []
    for p in positions:
        sym = p["symbol"]
        rec = recs.get(p.get("rec_id") or "")
        if not p.get("rec_id"):
            d.without_rec.append(sym)
        elif rec:
            gaps.append(_gap_pct(float(p["entry_price"]), float(rec["entry_low"]), float(rec["entry_high"])))
        ev = sorted(((k, _dt(t)) for k, t in events.get(p["id"], [])), key=lambda x: x[1])
        closed = _dt(p.get("closed_at"))
        stops = [t for k, t in ev if k in STOP_KINDS]
        if stops:
            limit = stops[0] + SL_GRACE
            if (closed is None and now > limit) or (closed is not None and closed > limit):
                d.held_after_sl.append(sym)
        if p.get("status") == "ditutup" and not p.get("tp1_hit") and p.get("rec_id"):
            alerted = any(k in ALERT_KINDS and (closed is None or t <= closed) for k, t in ev)
            if not alerted:
                d.sold_before_tp1.append(sym)
    d.avg_entry_gap_pct = sum(gaps) / len(gaps) if gaps else None
    return d


def discipline_report(since: datetime, *, now: datetime | None = None) -> Discipline:
    now = now or datetime.now(timezone.utc)
    positions = db.user_positions_since(since)
    rec_ids = sorted({p["rec_id"] for p in positions if p.get("rec_id")})
    return evaluate(positions, db.recs_by_ids(rec_ids), db.position_events([p["id"] for p in positions]), now)
