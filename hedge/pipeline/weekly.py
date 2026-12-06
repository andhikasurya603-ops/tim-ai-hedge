"""Rapor mingguan (Minggu ±19.00 WIB).

Urutan: statistik per pasar/lapis/gaya dan per agent → kurva portofolio simulasi 12 minggu (PNG) → disiplin
jurnal → temuan Auditor → reputasi sumber → catatan keterbatasan → usulan aturan dengan tombol (pesan terpisah).
Bagian yang gagal disebut di rapor; rapor tetap terkirim.

Jalankan: python -m hedge.pipeline.weekly [--dry-run]
Log tidak pernah mencetak isi rapor, modal, atau posisi.
"""
from __future__ import annotations

import argparse
import io
import logging
from datetime import date, datetime, timedelta, timezone

from hedge import runlog
from hedge.audit import attribution, auditor, discipline, postmortem, reputation, sentiment_accuracy, track_record
from hedge.audit.auditor import AuditResult
from hedge.backtest.report import LIMITATION
from hedge.notify import telegram
from hedge.report.format import MARKET_NAME, STYLE_NAME, TIER_NAME, esc, fmt_day, fmt_pct, fmt_signed_pct
from hedge.store import db

log = logging.getLogger(__name__)

WEEK = timedelta(days=7)
CURVE_WEEKS = 12
EMPTY = "Belum ada cukup rekomendasi yang selesai minggu ini."


def _safe(fn, default, what: str, failures: list[str]):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", what, type(e).__name__)
        failures.append(f"{what}: gagal")
        return default


def _r(x: float | None) -> str:
    if x is None:
        return "-"
    from hedge.report.format import fmt_num

    return ("+" if x > 0 else "") + fmt_num(x, 2).rstrip("0").rstrip(",") + "R"


def _pct(x: float | None) -> str:
    return "-" if x is None else fmt_pct(x)


def format_stats(perf: list[attribution.PerfStat], agents: list[attribution.AgentStat], now: datetime) -> str:
    d = now.date()
    lines = [f"📅 <b>Rapor mingguan</b> (7 hari sampai {fmt_day(d)} {d.year})"]
    if not perf:
        lines.append(EMPTY)
    else:
        lines.append("<b>Per pasar, lapis, gaya</b>")
        for p in perf:
            name = f"{MARKET_NAME.get(p.market, p.market)} · {TIER_NAME.get(p.tier, p.tier)} · " \
                   f"{STYLE_NAME.get(p.style, p.style)}"
            lines.append(f"• {esc(name)}: {p.n} selesai, menang {_pct(p.win_rate)}, rata-rata {_r(p.avg_r)}")
    if agents:
        lines.append("<b>Per agent</b> (saat mendukung / saat menolak)")
        for a in agents:
            lines.append(f"• {esc(a.agent)}: {a.n} dinilai, menang {_pct(a.win_rate_when_dukung)} rata-rata "
                         f"{_r(a.avg_r_when_dukung)} / menang {_pct(a.win_rate_when_tolak)}")
    return "\n".join(lines)


def format_discipline(d: discipline.Discipline | None) -> list[str]:
    lines = ["<b>Disiplin jurnal</b>"]
    if d is None:
        return lines + ["Tidak tersedia."]
    if d.n_positions == 0:
        return lines + ["Tidak ada posisi baru minggu ini."]
    lines.append(f"• Posisi baru: {d.n_positions}")
    if d.without_rec:
        lines.append("• Dibeli tanpa rekomendasi: " + ", ".join(map(esc, d.without_rec)))
    if d.held_after_sl:
        lines.append("• Masih ditahan lebih dari 24 jam setelah alert SL: " + ", ".join(map(esc, d.held_after_sl)))
    if d.sold_before_tp1:
        lines.append("• Dijual sebelum TP1 tanpa alert: " + ", ".join(map(esc, d.sold_before_tp1)))
    if d.avg_entry_gap_pct is not None:
        lines.append(f"• Rata-rata harga beli dibanding zona masuk: {fmt_signed_pct(d.avg_entry_gap_pct, 2)}")
    if not (d.without_rec or d.held_after_sl or d.sold_before_tp1):
        lines.append("• Semua posisi mengikuti rekomendasi dan alert.")
    return lines


def format_rest(d, audit: AuditResult, rep: dict | None, failures: list[str], *, dry_run: bool,
                sent_rep: sentiment_accuracy.SentimentReport | None = None,
                pm_week: postmortem.PostMortemReport | None = None,
                pm_month: postmortem.PostMortemReport | None = None) -> str:
    lines = format_discipline(d) + ["", "<b>Auditor</b>"]
    lines += [f"• {esc(f)}" for f in audit.findings] or ["• Tidak ada temuan."]
    if audit.proposals:
        lines.append(f"• {len(audit.proposals)} usulan perubahan aturan diuji backtest; yang lolos dikirim "
                     "terpisah dengan tombol Setuju/Tolak.")
    lines += postmortem.format_report(pm_week, title="🔍 Bedah TP & SL minggu ini")
    lines += postmortem.format_report(pm_month, title="📆 Evaluasi bulanan")
    lines += ["", "<b>Reputasi sumber rumor</b>"]
    if dry_run:
        lines.append("Mode kering: reputasi tidak diperbarui.")
    elif rep is not None:
        lines.append(f"{rep.get('hit', 0)} terbukti, {rep.get('miss', 0)} meleset.")
    lines += sentiment_accuracy.format_report(sent_rep)
    if failures:
        lines += ["", "⚠️ Bagian yang gagal: " + "; ".join(failures)]
    lines += ["", LIMITATION]
    return "\n".join(lines)


def equity_chart(rows: list[dict]) -> bytes | None:
    """PNG kurva ekuitas portofolio simulasi; None kalau titiknya kurang dari 2."""
    pts = [(date.fromisoformat(str(r["date"])[:10]), float(r["sim_equity"])) for r in rows
           if r.get("sim_equity") is not None]
    if len(pts) < 2:
        return None
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(8, 4), dpi=110)
    try:
        ax.plot([p[0] for p in pts], [p[1] / 1e6 for p in pts], color="#1f6feb", linewidth=2)
        ax.set_title(f"Portofolio simulasi {CURVE_WEEKS} minggu")
        ax.set_ylabel("Juta rupiah")
        ax.grid(alpha=0.3)
        fig.autofmt_xdate()
        buf = io.BytesIO()
        fig.savefig(buf, format="png", bbox_inches="tight")
        return buf.getvalue()
    finally:
        plt.close(fig)


def run_weekly(now: datetime, *, dry_run: bool = False) -> str:
    since = now - WEEK
    failures: list[str] = []
    perf = _safe(lambda: attribution.performance_report(since), [], "Rapor performa", failures)
    agents = _safe(lambda: attribution.agent_report(since), [], "Rapor agent", failures)
    snaps = _safe(lambda: db.equity_since(now.date() - timedelta(weeks=CURVE_WEEKS)), [], "Kurva portofolio",
                  failures)
    png = _safe(lambda: equity_chart(snaps), None, "Gambar kurva", failures)
    disc = _safe(lambda: discipline.discipline_report(since, now=now), None, "Disiplin jurnal", failures)
    audit = _safe(lambda: auditor.audit_week(now), AuditResult(["Auditor tidak berjalan minggu ini."]), "Auditor",
                  failures)
    pm_week = _safe(lambda: postmortem.weekly_postmortem(now, dry_run=dry_run), None, "Bedah TP/SL mingguan",
                    failures)
    pm_month = _safe(lambda: postmortem.monthly_postmortem(now, dry_run=dry_run), None, "Evaluasi bulanan",
                     failures)
    rep = None if dry_run else _safe(lambda: reputation.update_reputation(since, now=now), None, "Reputasi sumber",
                                     failures)
    sent_rep = _safe(lambda: sentiment_accuracy.evaluate(now, dry_run=dry_run), None, "Akurasi alert sentimen",
                     failures) if hasattr(db, "recent_evaluated_sentiment_alerts") else None
    head = format_stats(perf, agents, now)
    tr = _safe(lambda: track_record.load(now), None, "Rekam jejak", failures)
    if tr is not None:
        head += "\n\n" + "\n".join(track_record.format_record(tr))
    rest = format_rest(disc, audit, rep, failures, dry_run=dry_run, sent_rep=sent_rep,
                       pm_week=pm_week, pm_month=pm_month)
    if dry_run:
        return head + ("\n\n[kurva PNG]\n\n" if png else "\n\n") + rest
    telegram.send(head)
    if png:
        telegram.send_photo(png, f"Kurva portofolio simulasi {CURVE_WEEKS} minggu")
    telegram.send(rest)
    if audit.proposals:
        auditor.submit_proposals(audit, now=now, current_result=audit.backtest)
    return head + "\n\n" + rest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    now = datetime.now(timezone.utc)
    if a.dry_run:
        print(run_weekly(now, dry_run=True))
        return
    with runlog.guard("weekly"):
        run_weekly(now)
        log.info("Rapor mingguan selesai")


if __name__ == "__main__":
    main()
