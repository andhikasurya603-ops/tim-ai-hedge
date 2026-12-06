"""Rekam jejak sejak awal: performa nyata dalam satuan R, kalibrasi keyakinan, dan pembanding indeks.

Semua angka dihitung kode dari rekomendasi yang sudah selesai (tanpa AI, Rp0). R terealisasi sudah dikurangi
estimasi biaya transaksi pulang-pergi (`config.ROUNDTRIP_FEE_PCT`), sama dengan backtest. Micin dipisah supaya
satu kali untung atau rugi ekstrem tidak menutupi kualitas rata-rata.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

import pandas as pd

from hedge import config
from hedge.audit.attribution import rec_r
from hedge.report.format import MARKET_NAME, STYLE_NAME, esc, fmt_day, fmt_num, fmt_pct, fmt_signed_pct
from hedge.store import db

log = logging.getLogger(__name__)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
MIN_EVIDENCE = 30  # di bawah ini hasil belum bisa disimpulkan (dipakai juga gerbang Auditor)
CONVICTION_BUCKETS = (("5–6", 5, 6), ("7–8", 7, 8), ("9–10", 9, 10))


@dataclass(frozen=True)
class Stat:
    n: int
    win_rate: float
    avg_r: float
    profit_factor: float | None  # None bila belum ada transaksi rugi
    max_dd_r: float
    total_r: float


@dataclass
class TrackRecord:
    core: Stat | None = None  # semua kecuali micin
    by_market: dict[str, Stat] = field(default_factory=dict)
    by_style: dict[str, Stat] = field(default_factory=dict)
    outcomes: dict[str, int] = field(default_factory=dict)
    micin: Stat | None = None
    conviction: dict[str, Stat] = field(default_factory=dict)
    first_day: date | None = None
    sim_return: float | None = None
    bench: dict[str, float] = field(default_factory=dict)  # pasar → return indeks pada periode yang sama
    quant_metrics: dict[str, float] = field(default_factory=dict)


def equity_risk_metrics(snaps: list[dict]) -> dict[str, float]:
    """Sharpe, Sortino, Calmar, dan Tail Ratio dari kurva ekuitas harian (`empyrical-reloaded`)."""
    pts = [float(s["sim_equity"]) for s in snaps if s.get("sim_equity") is not None]
    if len(pts) < 5:
        return {}
    rets = pd.Series(pts).pct_change().dropna()
    if len(rets) < 4 or float(rets.std()) <= 1e-12:
        return {}
    try:
        import empyrical as emp

        out: dict[str, float] = {}
        for key, fn in (("sharpe", emp.sharpe_ratio), ("sortino", emp.sortino_ratio), ("calmar", emp.calmar_ratio)):
            v = fn(rets)
            if v is not None and not pd.isna(v) and abs(float(v)) < 1e6:
                out[key] = round(float(v), 2)
        try:
            import quantstats as qs

            tr = qs.stats.tail_ratio(rets)
            if tr is not None and not pd.isna(tr) and abs(float(tr)) < 1e6:
                out["tail_ratio"] = round(float(tr), 2)
        except Exception:  # noqa: BLE001
            pass
        return out
    except Exception:  # noqa: BLE001
        return {}


def stat(rs: list[float]) -> Stat | None:
    """Statistik dari daftar R yang urut waktu tutup."""
    if not rs:
        return None
    gains = sum(r for r in rs if r > 0)
    losses = -sum(r for r in rs if r < 0)
    cum = peak = dd = 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return Stat(n=len(rs), win_rate=sum(r > 0 for r in rs) / len(rs), avg_r=sum(rs) / len(rs),
                profit_factor=(gains / losses) if losses > 0 else None, max_dd_r=dd, total_r=sum(rs))


def closed_r(recs: list[dict], events: dict[str, list[tuple[str, float]]]) -> list[tuple[dict, float]]:
    """(rekomendasi, R bersih biaya) untuk yang selesai dan terisi, urut waktu selesai."""
    out = []
    for rec in sorted(recs, key=lambda r: str(r.get("status_at") or "")):
        r = rec_r(rec, events.get(rec["id"], []), fee_pct=config.ROUNDTRIP_FEE_PCT.get(rec["market"], 0.0))
        if r is not None:
            out.append((rec, r))
    return out


def build(recs: list[dict], events: dict[str, list[tuple[str, float]]]) -> TrackRecord:
    rows = closed_r(recs, events)
    core = [(rec, r) for rec, r in rows if rec.get("tier") != "MICIN"]
    tr = TrackRecord(core=stat([r for _, r in core]),
                     micin=stat([r for rec, r in rows if rec.get("tier") == "MICIN"]))
    by_m: dict[str, list[float]] = defaultdict(list)
    by_s: dict[str, list[float]] = defaultdict(list)
    outcomes: dict[str, int] = defaultdict(int)
    for rec, r in core:
        by_m[rec["market"]].append(r)
        if rec.get("style"):
            by_s[str(rec["style"])].append(r)
        if rec.get("status"):
            st = str(rec["status"])
            outcomes[st] += 1
    tr.by_market = {m: s for m in ("IDX", "US", "CRYPTO") if (s := stat(by_m.get(m, [])))}
    tr.by_style = {st: s for st in ("harian", "swing", "investasi") if (s := stat(by_s.get(st, [])))}
    tr.outcomes = dict(outcomes)
    for label, lo, hi in CONVICTION_BUCKETS:
        s = stat([r for rec, r in core if rec.get("conviction") is not None and lo <= int(rec["conviction"]) <= hi])
        if s:
            tr.conviction[label] = s
    return tr


def _bench_return(market: str, start: date, fetch) -> float | None:
    from hedge.audit.sentiment_accuracy import BENCHMARK

    days = max(30, (datetime.now(timezone.utc).date() - start).days + 10)
    df = fetch(BENCHMARK[market], days=days)
    if df is None or df.empty:
        return None
    s = df["close"].dropna().sort_index()
    if getattr(s.index, "tz", None) is not None:
        s.index = s.index.tz_localize(None)
    s = s[s.index.normalize() >= pd.Timestamp(start)]
    if len(s) < 2 or float(s.iloc[0]) <= 0:
        return None
    return float(s.iloc[-1]) / float(s.iloc[0]) - 1.0


def add_benchmark(tr: TrackRecord, snaps: list[dict], fetch=None) -> None:
    """Return portofolio simulasi sejak snapshot pertama vs indeks tiap pasar pada periode yang sama."""
    pts = [(str(s["date"])[:10], float(s["sim_equity"])) for s in snaps if s.get("sim_equity")]
    if len(pts) < 2 or pts[0][1] <= 0:
        return
    tr.first_day = date.fromisoformat(pts[0][0])
    tr.sim_return = pts[-1][1] / pts[0][1] - 1.0
    if fetch is None:
        from hedge.data.prices import fetch_daily as fetch
    for m in ("IDX", "US", "CRYPTO"):
        try:
            r = _bench_return(m, tr.first_day, fetch)
        except Exception as e:  # noqa: BLE001 — satu indeks gagal tidak menghentikan rapor
            log.info("Indeks pembanding %s gagal: %s", m, type(e).__name__)
            r = None
        if r is not None:
            tr.bench[m] = r


def load(now: datetime | None = None, *, with_benchmark: bool = True,
         origins: tuple[str, ...] | None = None) -> TrackRecord:
    recs = db.finished_recs(START)
    if origins is not None:
        allowed = set(origins)
        recs = [r for r in recs if (r.get("origin") or "morning") in allowed]
    tr = build(recs, db.rec_events([r["id"] for r in recs]))
    if with_benchmark:
        snaps = db.equity_since(START.date())
        add_benchmark(tr, snaps)
        tr.quant_metrics = equity_risk_metrics(snaps)
    return tr


def evidence_n() -> int:
    """Jumlah rekomendasi pagi non-micin yang sudah selesai (untuk gerbang Auditor agar bebas bias manual)."""
    tr = load(with_benchmark=False, origins=("morning",))
    return tr.core.n if tr.core else 0


# ---------- format ----------

def _r(x: float) -> str:
    return ("+" if x > 0 else "") + fmt_num(x, 2).rstrip("0").rstrip(",") + "R"


def _pf(x: float | None) -> str:
    return "∞ (belum ada rugi)" if x is None else fmt_num(x, 2)


def _line(name: str, s: Stat) -> str:
    return f"• {esc(name)}: {s.n} selesai, menang {fmt_pct(s.win_rate)}, rata-rata {_r(s.avg_r)}, total {_r(s.total_r)}"


def format_record(tr: TrackRecord) -> list[str]:
    lines = ["<b>📈 Rekam jejak sejak awal</b> (R bersih biaya transaksi, tanpa micin)"]
    s = tr.core
    if s is None:
        lines.append("Belum ada rekomendasi yang selesai. Rekam jejak mulai terisi setelah rekomendasi kena TP/SL.")
    else:
        lines.append(f"Selesai {s.n} · menang {fmt_pct(s.win_rate)} · expectancy {_r(s.avg_r)}/transaksi · "
                     f"total {_r(s.total_r)}")
        lines.append(f"Profit factor {_pf(s.profit_factor)} · drawdown terdalam {_r(-s.max_dd_r)}")
        for m, ms in tr.by_market.items():
            lines.append(_line(MARKET_NAME.get(m, m), ms))
        if tr.by_style:
            lines.append("<b>Per gaya</b>")
            for st, ss in tr.by_style.items():
                lines.append(_line(STYLE_NAME.get(st, st), ss))
        if tr.outcomes:
            lbls = (("tp2", "TP2"), ("trailing", "Trailing"), ("sl", "SL"), ("kedaluwarsa", "Kedaluwarsa"))
            parts = [f"{name} {tr.outcomes[k]}" for k, name in lbls if tr.outcomes.get(k)]
            if parts:
                lines.append("• Hasil keluar: " + " · ".join(parts))
        if s.n < MIN_EVIDENCE:
            lines.append(f"⚠️ Sampel baru {s.n} dari minimal {MIN_EVIDENCE}: hasil belum bisa disimpulkan. "
                         "Tetap pakai porsi kecil.")
        elif s.avg_r <= 0:
            lines.append("⚠️ Expectancy belum positif: sistem belum terbukti punya keunggulan. Kecilkan porsi.")
        else:
            lines.append("✅ Expectancy positif dengan sampel cukup.")
    if tr.micin:
        lines.append(_line("Micin (dipisah)", tr.micin))
    if tr.conviction:
        lines.append("<b>🎯 Kalibrasi keyakinan</b> (skor tinggi harus lebih sering menang)")
        for label, cs in tr.conviction.items():
            lines.append(_line(f"Keyakinan {label}", cs))
        lo, hi = tr.conviction.get("5–6"), tr.conviction.get("7–8") or tr.conviction.get("9–10")
        if lo and hi and min(lo.n, hi.n) >= 10:
            if hi.avg_r > lo.avg_r:
                lines.append("✅ Keyakinan tinggi menghasilkan R lebih baik: skor bermakna.")
            else:
                lines.append("⚠️ Keyakinan tinggi tidak lebih baik dari keyakinan rendah: skor belum bermakna, "
                             "jangan menambah porsi karena skor.")
        else:
            lines.append("Kalibrasi butuh minimal 10 transaksi per kelompok.")
    if tr.sim_return is not None and tr.first_day:
        bench = " · ".join(f"{n} {fmt_signed_pct(tr.bench[m] * 100, 1)}"
                           for m, n in (("IDX", "IHSG"), ("US", "S&P 500"), ("CRYPTO", "BTC")) if m in tr.bench)
        lines.append(f"<b>⚖️ Pembanding</b> sejak {fmt_day(tr.first_day)} {tr.first_day.year}: portofolio simulasi "
                     f"{fmt_signed_pct(tr.sim_return * 100, 1)}" + (f" vs {bench}" if bench else ""))
    if tr.quant_metrics:
        qm = tr.quant_metrics
        parts = [f"{lbl} {fmt_num(qm[k], 2)}"
                 for k, lbl in (("sharpe", "Sharpe"), ("sortino", "Sortino"), ("calmar", "Calmar"), ("tail_ratio", "Tail"))
                 if k in qm]
        if parts:
            lines.append("• Metrik risiko simulasi: " + " · ".join(parts))
    return lines
