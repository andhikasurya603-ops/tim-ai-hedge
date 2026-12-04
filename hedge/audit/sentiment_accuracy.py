"""Rapor akurasi alert sentimen (Backlog #9): evaluasi return 1/3/5 hari setelah tiap alert dibanding indeks."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

import pandas as pd

from hedge.data import prices
from hedge.intel import sentiment_alert
from hedge.models import Asset
from hedge.report.format import fmt_num, fmt_pct, fmt_signed_pct
from hedge.store import db

log = logging.getLogger(__name__)

BENCHMARK = {
    "IDX": Asset("^JKSE", "IDX", "L1"),
    "US": Asset("SPY", "US", "L1"),
    "CRYPTO": Asset("BTC", "CRYPTO", "MAJOR"),
}
EVAL_AFTER_DAYS = 5
REPORT_WINDOW_DAYS = 30
MIN_SAMPLE_TUNE = 10


@dataclass
class SentimentReport:
    evaluated_now: int = 0
    up_n: int = 0
    up_win_5d: float | None = None
    up_alpha_1d: float | None = None
    up_alpha_3d: float | None = None
    up_alpha_5d: float | None = None
    down_n: int = 0
    down_win_5d: float | None = None
    down_alpha_5d: float | None = None
    suggested_min_score: float | None = None


def _forward_returns(df: pd.DataFrame | None, alert_date: pd.Timestamp) -> tuple[float | None, float | None, float | None]:
    if df is None or df.empty:
        return None, None, None
    s = df["close"].dropna().sort_index()
    idx = s.index
    # Hilangkan timezone bila perlu supaya perbandingan tanggal konsisten
    if getattr(idx, "tz", None) is not None:
        s = s.copy()
        s.index = idx.tz_localize(None)
    day = alert_date.tz_localize(None).normalize() if alert_date.tzinfo else alert_date.normalize()
    pos = s.index.searchsorted(day, side="left")
    if pos >= len(s):
        return None, None, None
    p0 = float(s.iloc[pos])
    if p0 <= 0:
        return None, None, None

    def ret(offset: int) -> float | None:
        if pos + offset >= len(s):
            return None
        return (float(s.iloc[pos + offset]) / p0) - 1.0

    return ret(1), ret(3), ret(5)


def evaluate(now: datetime, *, fetch=None, db_mod=db, dry_run: bool = False) -> SentimentReport:
    """Evaluasi alert sentimen yang sudah berumur >= 5 hari, simpan hasil, dan hitung statistik 30 hari."""
    import os

    if db_mod is db and not os.environ.get("SUPABASE_URL"):
        return SentimentReport()
    fetch = fetch or prices.fetch_daily
    rep = SentimentReport()
    bench_cache: dict[str, pd.DataFrame | None] = {}
    asset_cache: dict[tuple[str, str], pd.DataFrame | None] = {}

    def get_bench(market: str):
        if market not in bench_cache:
            try:
                bench_cache[market] = fetch(BENCHMARK[market], days=60)
            except Exception as e:  # noqa: BLE001
                log.info("Indeks pembanding %s gagal: %s", market, type(e).__name__)
                bench_cache[market] = None
        return bench_cache[market]

    def get_asset(market: str, symbol: str):
        k = (market, symbol)
        if k not in asset_cache:
            try:
                asset_cache[k] = fetch(Asset(symbol, market, "L1"), days=60)
            except Exception as e:  # noqa: BLE001
                log.info("Harga evaluasi sentimen gagal: %s", type(e).__name__)
                asset_cache[k] = None
        return asset_cache[k]

    if not dry_run and hasattr(db_mod, "unevaluated_sentiment_alerts"):
        rows = db_mod.unevaluated_sentiment_alerts(now - timedelta(days=EVAL_AFTER_DAYS))
        for r in rows:
            ts = pd.Timestamp(str(r["alerted_at"]))
            r1, r3, r5 = _forward_returns(get_asset(r["market"], r["symbol"]), ts)
            if r5 is None:
                continue  # belum cukup 5 hari bursa
            b1, b3, b5 = _forward_returns(get_bench(r["market"]), ts)
            patch = {
                "evaluated": True,
                "ret_1d": None if r1 is None else round(r1, 6),
                "ret_3d": None if r3 is None else round(r3, 6),
                "ret_5d": round(r5, 6),
                "bench_1d": None if b1 is None else round(b1, 6),
                "bench_3d": None if b3 is None else round(b3, 6),
                "bench_5d": None if b5 is None else round(b5, 6),
                "evaluated_at": now.isoformat(),
            }
            db_mod.update_sentiment_alert_eval(r["id"], patch)
            rep.evaluated_now += 1

    hist = (db_mod.recent_evaluated_sentiment_alerts(now - timedelta(days=REPORT_WINDOW_DAYS))
            if hasattr(db_mod, "recent_evaluated_sentiment_alerts") else [])
    up = [r for r in hist if r.get("direction") == "naik" and r.get("ret_5d") is not None]
    down = [r for r in hist if r.get("direction") == "turun" and r.get("ret_5d") is not None]

    def alpha(r: dict, k_r: str, k_b: str) -> float | None:
        if r.get(k_r) is None:
            return None
        return float(r[k_r]) - float(r.get(k_b) or 0.0)

    if up:
        rep.up_n = len(up)
        a1 = [x for r in up if (x := alpha(r, "ret_1d", "bench_1d")) is not None]
        a3 = [x for r in up if (x := alpha(r, "ret_3d", "bench_3d")) is not None]
        a5 = [x for r in up if (x := alpha(r, "ret_5d", "bench_5d")) is not None]
        rep.up_alpha_1d = sum(a1) / len(a1) if a1 else None
        rep.up_alpha_3d = sum(a3) / len(a3) if a3 else None
        rep.up_alpha_5d = sum(a5) / len(a5) if a5 else None
        rep.up_win_5d = sum(1 for x in a5 if x > 0) / len(a5) if a5 else None
        if rep.up_n >= MIN_SAMPLE_TUNE and rep.up_win_5d is not None:
            cur = sentiment_alert.MIN_SCORE
            if rep.up_win_5d < 0.45 and cur < 5.0:
                rep.suggested_min_score = min(5.0, cur + 0.5)
            elif rep.up_win_5d >= 0.65 and cur > 3.0:
                rep.suggested_min_score = max(3.0, cur - 0.5)

    if down:
        rep.down_n = len(down)
        a5 = [x for r in down if (x := alpha(r, "ret_5d", "bench_5d")) is not None]
        rep.down_alpha_5d = sum(a5) / len(a5) if a5 else None
        rep.down_win_5d = sum(1 for x in a5 if x < 0) / len(a5) if a5 else None
    return rep


def format_report(rep: SentimentReport | None) -> list[str]:
    if rep is None or (rep.up_n == 0 and rep.down_n == 0):
        return []
    lines = ["", "<b>Akurasi alert sentimen</b> (30 hari, dibanding indeks)"]
    if rep.up_n:
        parts = [f"{rep.up_n} alert naik"]
        if rep.up_win_5d is not None:
            parts.append(f"menang 5 hari {fmt_pct(rep.up_win_5d)}")
        rel = [f"{lbl} {fmt_signed_pct(v * 100, 1)}"
               for lbl, v in (("1h", rep.up_alpha_1d), ("3h", rep.up_alpha_3d), ("5h", rep.up_alpha_5d))
               if v is not None]
        if rel:
            parts.append("relatif: " + ", ".join(rel))
        lines.append("• " + " · ".join(parts))
    if rep.down_n:
        parts = [f"{rep.down_n} alert turun"]
        if rep.down_win_5d is not None:
            parts.append(f"tepat 5 hari {fmt_pct(rep.down_win_5d)}")
        if rep.down_alpha_5d is not None:
            parts.append(f"relatif 5 hari {fmt_signed_pct(rep.down_alpha_5d * 100, 1)}")
        lines.append("• " + " · ".join(parts))
    if rep.suggested_min_score is not None:
        lines.append(f"• Saran ambang skor sentimen (MIN_SCORE): {fmt_num(sentiment_alert.MIN_SCORE, 1)} → "
                     f"{fmt_num(rep.suggested_min_score, 1)} (ubah manual bila disetujui).")
    return lines
