"""Bedah mingguan & evaluasi bulanan: kenapa rekomendasi kena TP atau SL agar kinerja tim selalu diperbaiki.

- Mingguan: jalan setiap Minggu bila minimal ada 1 rekomendasi selesai minggu itu (TP maupun SL).
- Bulanan: jalan sekali per bulan kalender pada minggu pertama bulan baru (mengevaluasi seluruh bulan lalu).
  Status bulan yang sudah dievaluasi disimpan di `settings.monthly_review_done`.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from hedge import config
from hedge.agents import budget
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.agents.roles import load_prompt
from hedge.audit import track_record
from hedge.audit.attribution import rec_r
from hedge.report.format import BULAN, esc, fmt_num, fmt_pct
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
MONTHLY_DONE_KEY = "monthly_review_done"


class PostMortemOut(BaseModel):
    alasan_tp: list[str] = Field(default_factory=list)
    alasan_sl: list[str] = Field(default_factory=list)
    perbaikan: list[str] = Field(default_factory=list)


@dataclass
class PostMortemReport:
    period: str  # "mingguan" | "bulanan"
    label: str
    n_tp: int
    n_sl: int
    win_rate: float
    avg_r: float
    total_r: float
    alasan_tp: list[str] = field(default_factory=list)
    alasan_sl: list[str] = field(default_factory=list)
    perbaikan: list[str] = field(default_factory=list)


def _split_trades(recs: list[dict], events: dict, opinions: dict) -> tuple[list[dict], list[dict], list[float]]:
    wins: list[dict] = []
    losses: list[dict] = []
    rs: list[float] = []
    for rec in recs:
        r = rec_r(rec, events.get(rec["id"], []), fee_pct=config.ROUNDTRIP_FEE_PCT.get(rec["market"], 0.0))
        if r is None:
            continue
        rs.append(r)
        row = {
            "pasar": rec["market"], "simbol": rec["symbol"], "gaya": rec.get("style"), "lapis": rec.get("tier"),
            "status": rec.get("status"), "r": round(r, 2), "tesis": str(rec.get("thesis") or "")[:200],
            "pendapat_agent": [{"agent": o.agent, "sikap": o.stance, "skor": o.score}
                               for o in opinions.get(rec["id"], [])],
        }
        if r > 0:
            wins.append(row)
        else:
            losses.append(row)
    return wins, losses, rs


def _analyze(period: str, label: str, recs: list[dict], events: dict, opinions: dict) -> PostMortemReport | None:
    wins, losses, rs = _split_trades(recs, events, opinions)
    st = track_record.stat(rs)
    if st is None:
        return None
    rep = PostMortemReport(period=period, label=label, n_tp=len(wins), n_sl=len(losses),
                           win_rate=st.win_rate, avg_r=st.avg_r, total_r=st.total_r)
    payload = {
        "periode": f"{period} ({label})",
        "statistik": {"selesai": st.n, "menang_pct": round(st.win_rate * 100, 1),
                      "rata_rata_r": round(st.avg_r, 2), "total_r": round(st.total_r, 2)},
        "menang_tp": wins[:15],
        "kalah_sl": losses[:15],
    }
    try:
        with budget.job("evening"):
            out = ask_json(load_prompt("postmortem"), json.dumps(payload, ensure_ascii=False, default=str),
                           PostMortemOut)
        rep.alasan_tp = [x.strip() for x in out.alasan_tp if x.strip()]
        rep.alasan_sl = [x.strip() for x in out.alasan_sl if x.strip()]
        rep.perbaikan = [x.strip() for x in out.perbaikan if x.strip()]
    except (budget.BudgetExhausted, LLMUnavailable) as e:
        log.info("Bedah TP/SL %s dilewati AI: %s", period, type(e).__name__)
        if wins:
            rep.alasan_tp = [f"{len(wins)} rekomendasi untung (" +
                             ", ".join(f"{w['simbol']} (+{fmt_num(w['r'], 2)}R)" for w in wins[:3]) + ")."]
        if losses:
            rep.alasan_sl = [f"{len(losses)} rekomendasi rugi (" +
                             ", ".join(f"{l['simbol']} ({fmt_num(l['r'], 2)}R)" for l in losses[:3]) + ")."]
    return rep


def weekly_postmortem(now: datetime, *, dry_run: bool = False) -> PostMortemReport | None:
    """Analisis rekomendasi yang selesai (TP maupun SL) 7 hari terakhir."""
    recs = db.finished_recs(now - timedelta(days=7))
    if not recs:
        return None
    ids = [r["id"] for r in recs]
    return _analyze("mingguan", "7 hari terakhir", recs, db.rec_events(ids), db.opinions_for(ids))


def _prev_month_bounds(now: datetime) -> tuple[str, str, datetime, datetime]:
    """(key 'YYYY-MM', label 'Nov 2026', start_utc, end_utc) untuk bulan kalender sebelumnya (WIB)."""
    local = now.astimezone(WIB)
    end_wib = datetime(local.year, local.month, 1, tzinfo=WIB)
    prev_end_date = end_wib.date() - timedelta(days=1)
    start_wib = datetime(prev_end_date.year, prev_end_date.month, 1, tzinfo=WIB)
    key = f"{start_wib.year:04d}-{start_wib.month:02d}"
    label = f"{BULAN[start_wib.month]} {start_wib.year}"
    return key, label, start_wib.astimezone(timezone.utc), end_wib.astimezone(timezone.utc)


def monthly_postmortem(now: datetime, *, dry_run: bool = False) -> PostMortemReport | None:
    """Evaluasi 1 bulan sekali atas seluruh rekomendasi selesai pada bulan kalender sebelumnya."""
    key, label, start_utc, end_utc = _prev_month_bounds(now)
    done = str(db.get_setting(MONTHLY_DONE_KEY) or "")
    if done >= key:
        return None
    rows = db.finished_recs(start_utc)
    month_recs = []
    for r in rows:
        sat = r.get("status_at")
        if sat is None:
            continue
        dt = sat if isinstance(sat, datetime) else datetime.fromisoformat(str(sat).replace("Z", "+00:00"))
        if start_utc <= dt < end_utc:
            month_recs.append(r)
    if not month_recs:
        if not dry_run:
            db.set_setting(MONTHLY_DONE_KEY, key)
        return None
    ids = [r["id"] for r in month_recs]
    rep = _analyze("bulanan", label, month_recs, db.rec_events(ids), db.opinions_for(ids))
    if not dry_run:
        db.set_setting(MONTHLY_DONE_KEY, key)
    return rep


def _r_str(x: float) -> str:
    return ("+" if x > 0 else "") + fmt_num(x, 2).rstrip("0").rstrip(",") + "R"


def format_report(rep: PostMortemReport | None, *, title: str) -> list[str]:
    if rep is None:
        return []
    lines = ["", f"<b>{esc(title)} ({esc(rep.label)})</b>",
             f"Selesai: {rep.n_tp} untung/TP · {rep.n_sl} rugi/SL · menang {fmt_pct(rep.win_rate)} · "
             f"rata-rata {_r_str(rep.avg_r)} (total {_r_str(rep.total_r)})"]
    for a in rep.alasan_tp:
        lines.append(f"• ✅ Kena TP: {esc(a)}")
    for a in rep.alasan_sl:
        lines.append(f"• 🛑 Kena SL: {esc(a)}")
    for p in rep.perbaikan:
        lines.append(f"• 🛠 Perbaikan: {esc(p)}")
    return lines
