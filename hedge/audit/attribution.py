"""Atribusi agent: pendapat tiap agent per rekomendasi, lalu rapor menang/kalah per agent dan per kelompok.

Pendapat hanya ditulis oleh rapat pagi dan rapat kilat (bukan `/cek`). R terealisasi =
0,5 × R di TP1 + 0,5 × R di harga keluar sisa posisi; tanpa TP1 seluruh posisi di harga keluar.
Rekomendasi `tidak_terisi` tidak dihitung.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from hedge.backtest.engine import realized_r
from hedge.store import db

log = logging.getLogger(__name__)

Stance = Literal["dukung", "netral", "tolak"]
FINISHED = ("tp2", "trailing", "sl", "kedaluwarsa")
SUPPORT_MIN, REJECT_MAX = 7, 4


@dataclass(frozen=True)
class Opinion:
    agent: str
    stance: Stance
    score: float | None = None
    notes: str = ""


@dataclass(frozen=True)
class AgentStat:
    agent: str
    n: int
    win_rate_when_dukung: float | None
    avg_r_when_dukung: float | None
    win_rate_when_tolak: float | None


@dataclass(frozen=True)
class PerfStat:
    market: str
    tier: str
    style: str
    n: int
    win_rate: float
    avg_r: float


def _by_score(score: float) -> Stance:
    return "dukung" if score >= SUPPORT_MIN else "tolak" if score <= REJECT_MAX else "netral"


def _sign(x) -> Stance | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return "dukung" if v > 0 else "tolak" if v < 0 else "netral"


def whale_stance(market: str, data: dict | None) -> Stance | None:
    """Arah sinyal whale dari data `hedge.whale.stocks` (None = tidak ada data)."""
    if not data:
        return None
    if market == "IDX":
        return _sign(data.get("asing_net_5h", data.get("asing_net_1h")))
    if market == "US":
        f4 = data.get("form4_90h") or {}
        return _sign(f4.get("bersih_usd"))
    buys = data.get("smart_money_beli_7h")
    if buys:
        return "dukung"
    signals = data.get("sinyal_onchain_7h") or []
    if signals:
        titles = " ".join(map(str, signals)).lower()
        # whale ke exchange / dompet tim bergerak = tekanan jual; akumulasi / dompet baru membeli = beli
        return "tolak" if "exchange" in titles or "tim memindahkan" in titles else "dukung"
    return None


def opinions_for(an, whale: dict | None = None) -> list[Opinion]:
    """Pendapat semua agent yang ikut menilai satu pilihan (`roles.Analyzed`)."""
    ops = [Opinion("teknikal", _by_score(an.tech.quality), an.tech.quality, an.tech.notes[:300])]
    if an.fund is not None:
        ops.append(Opinion("fundamental", _by_score(an.fund.score), an.fund.score, an.fund.notes[:300]))
    tok = an.tokenomics or {}
    if tok.get("score") is not None:
        ops.append(Opinion("tokenomics", _by_score(float(tok["score"])), float(tok["score"]),
                           "; ".join(map(str, tok.get("red_flags") or []))[:300]))
    if an.bull and an.bull != "-":
        ops.append(Opinion("bull", "dukung", None, an.bull[:300]))
    if an.bear and an.bear != "-":
        ops.append(Opinion("bear", "tolak", None, an.bear[:300]))
    ws = whale_stance(an.asset.market, whale)
    if ws is not None:
        ops.append(Opinion("whale", ws))
    return ops


def write_opinions(rec_id: str, ops: list[Opinion]) -> None:
    if ops:
        db.insert_opinions(rec_id, ops)


def rec_r(rec: dict, events: list[tuple[str, float]], *, fee_pct: float = 0.0) -> float | None:
    """R terealisasi rekomendasi yang selesai; None kalau tidak terisi / belum selesai. `fee_pct` = biaya pulang-pergi."""
    if rec.get("status") not in FINISHED or rec.get("fill_price") is None:
        return None
    final = [p for k, p in events if k in FINISHED]
    if not final:
        return None
    return realized_r(entry=float(rec["fill_price"]), sl=float(rec["sl"]), tp1_hit=any(k == "tp1" for k, _ in events),
                      tp1=float(rec["tp1"]), exit_price=float(final[-1]), fee_pct=fee_pct)


def _rate(rs: list[float]) -> float | None:
    return sum(r > 0 for r in rs) / len(rs) if rs else None


def _mean(rs: list[float]) -> float | None:
    return sum(rs) / len(rs) if rs else None


def agent_stats(recs: list[dict], events: dict[str, list[tuple[str, float]]],
                opinions: dict[str, list[Opinion]]) -> list[AgentStat]:
    sup: dict[str, list[float]] = defaultdict(list)
    rej: dict[str, list[float]] = defaultdict(list)
    n: dict[str, int] = defaultdict(int)
    for rec in recs:
        r = rec_r(rec, events.get(rec["id"], []))
        if r is None:
            continue
        for op in opinions.get(rec["id"], []):
            n[op.agent] += 1
            if op.stance == "dukung":
                sup[op.agent].append(r)
            elif op.stance == "tolak":
                rej[op.agent].append(r)
    return [AgentStat(a, n[a], _rate(sup[a]), _mean(sup[a]), _rate(rej[a])) for a in sorted(n)]


def perf_stats(recs: list[dict], events: dict[str, list[tuple[str, float]]]) -> list[PerfStat]:
    g: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for rec in recs:
        r = rec_r(rec, events.get(rec["id"], []))
        if r is not None:
            g[(rec["market"], rec["tier"], rec["style"])].append(r)
    return [PerfStat(m, t, s, len(rs), _rate(rs) or 0.0, _mean(rs) or 0.0) for (m, t, s), rs in sorted(g.items())]


def agent_report(since: datetime) -> list[AgentStat]:
    recs = db.finished_recs(since)
    ids = [r["id"] for r in recs]
    return agent_stats(recs, db.rec_events(ids), db.opinions_for(ids))


def performance_report(since: datetime) -> list[PerfStat]:
    recs = db.finished_recs(since)
    return perf_stats(recs, db.rec_events([r["id"] for r in recs]))
