"""Ringkasan sore (±17.05 WIB, hari bursa; setelah jam sibuk DeepSeek 13.00-17.00 WIB) dan briefing malam (±20.00 WIB).

Jalankan: python -m hedge.pipeline.evening --mode sore|malam [--dry-run]
Log tidak pernah mencetak isi ringkasan, modal, atau posisi.
"""
from __future__ import annotations

import argparse
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from hedge import runlog
from hedge.agents import budget
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.agents.thesis import top_intel
from hedge.intel import calendar_alert
from hedge.intel.rotation import IDX_INDEX_PATH, IDX_SECTORS
from hedge.notify import telegram
from hedge.report.format import esc, fmt_catalyst_line, fmt_day, fmt_intel_line, fmt_num, fmt_price, fmt_signed_pct
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
PROMPT = Path(__file__).resolve().parents[1] / "agents" / "prompts" / "evening.md"
HARI = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
STATUS_NAME = {"menunggu": "menunggu harga masuk", "aktif": "aktif", "tp1": "TP1 tercapai, sisa jalan"}
FUTURES = {"ES=F": "S&P 500 (ES=F)", "NQ=F": "Nasdaq 100 (NQ=F)"}
SCHEDULE_MODE = {"5 10 * * 1-5": "sore", "0 13 * * *": "malam"}
DISCLOSURE_MAX = 10
INTEL_MAX = 8


class Opening(BaseModel):
    paragraph: str


@dataclass
class IdxDay:
    close: float
    chg_pct: float
    sectors: list[tuple[str, float]] = field(default_factory=list)


# ---------- data pasar ----------

def parse_idx_day(data: dict, today: date) -> IdxDay | None:
    """Ringkasan indeks BEI untuk `today`; None kalau tidak ada data hari itu (libur bursa)."""
    rows = [r for r in data.get("data") or [] if str(r.get("Date", ""))[:10] == today.isoformat()]
    by_code = {r.get("IndexCode"): r for r in rows}
    comp = by_code.get("COMPOSITE")
    if not comp or not comp.get("Previous"):
        return None

    def chg(r: dict) -> float:
        return (float(r["Close"]) / float(r["Previous"]) - 1) * 100

    sectors = sorted(((IDX_SECTORS[c], chg(r)) for c, r in by_code.items() if c in IDX_SECTORS and r.get("Previous")),
                     key=lambda x: x[1], reverse=True)
    return IdxDay(close=float(comp["Close"]), chg_pct=chg(comp), sectors=sectors)


def idx_day(today: date) -> IdxDay | None:
    """IHSG & sektor hari ini dari ringkasan indeks resmi BEI; cadangan: candle harian ^JKSE di Yahoo."""
    import httpx

    from hedge.intel import official

    try:
        with httpx.Client(follow_redirects=True) as c:
            data = official._idx_get(c, IDX_INDEX_PATH, {"length": 60, "start": 0, "date": today.strftime("%Y%m%d")})
        return parse_idx_day(data, today)
    except Exception as e:  # noqa: BLE001
        log.warning("Ringkasan indeks BEI gagal: %s; pakai Yahoo", type(e).__name__)
    import yfinance as yf

    close = yf.Ticker("^JKSE").history(period="10d", interval="1d")["Close"].dropna()
    if len(close) < 2 or close.index[-1].date() != today:
        return None
    return IdxDay(close=float(close.iloc[-1]), chg_pct=(float(close.iloc[-1]) / float(close.iloc[-2]) - 1) * 100)


def us_futures() -> list[tuple[str, float]]:
    import yfinance as yf

    out = []
    for t, name in FUTURES.items():
        close = yf.Ticker(t).history(period="5d", interval="1d")["Close"].dropna()
        if len(close) >= 2:
            out.append((name, (float(close.iloc[-1]) / float(close.iloc[-2]) - 1) * 100))
    return out


# ---------- bantuan ----------

def _pct(x: float) -> str:
    return fmt_signed_pct(x, 2)


def _safe(fn, default, what: str, failures: list[str]):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", what, type(e).__name__)
        failures.append(f"{what}: gagal")
        return default


def _when(it) -> datetime | None:
    return it.published_at or it.fetched_at


def _in_market(it, market: str) -> bool:
    return it.source_market == market or any(m == market for m, _ in it.assets)


def _rec_line(r: dict) -> str:
    ccy = r.get("quote_ccy") or "IDR"
    p = lambda x: fmt_price(float(x), ccy)  # noqa: E731
    line = (f"• <b>{esc(r['symbol'])}</b> · {STATUS_NAME.get(r['status'], esc(r['status']))} · zona "
            f"{p(r['entry_low'])}–{p(r['entry_high'])} · SL {p(r.get('stop_current') or r['sl'])} · TP1 {p(r['tp1'])}")
    if r.get("last_price"):
        line += f" · terakhir {p(r['last_price'])}"
    return line


def _opening(kind: str, facts: dict) -> str | None:
    """Satu panggilan AI (anggaran "evening") untuk paragraf pembuka; kuota habis/AI mati → dilewati."""
    try:
        with budget.job("evening"):
            res = ask_json(PROMPT.read_text(encoding="utf-8"),
                           json.dumps({"jenis": kind, "fakta": facts}, ensure_ascii=False, default=str), Opening)
        return res.paragraph.strip() or None
    except (budget.BudgetExhausted, LLMUnavailable) as e:
        log.info("Paragraf pembuka dilewati: %s", type(e).__name__)
        return None


REMINDED_KEY = "calendar_reminded"
REMINDED_KEEP = timedelta(days=7)


def _reminded(now: datetime) -> dict:
    out = {}
    for k, v in (db.get_setting(REMINDED_KEY) or {}).items():
        try:
            if now - datetime.fromisoformat(v) < REMINDED_KEEP:
                out[k] = v
        except (TypeError, ValueError):
            continue
    return out


def _calendar(now: datetime, failures: list[str]) -> tuple[str | None, list[str], dict]:
    """Pengingat kalender (pesan terpisah); satu panggilan AI anggaran "evening" untuk sentimen."""
    reminded = _safe(lambda: _reminded(now), {}, "Daftar pengingat kalender", failures)
    with budget.job("evening"):
        text, keys = _safe(lambda: calendar_alert.build(now, reminded=set(reminded), failures=failures),
                           (None, []), "Pengingat kalender", failures)
    return text, keys, reminded


def _finish(out: list[str], failures: list[str]) -> str:
    if failures:
        out += ["", "<b>Sumber yang gagal:</b>"] + [f"• {esc(f)}" for f in failures]
    out += ["", "<i>Bukan nasihat keuangan berlisensi. Keputusan dan eksekusi di tanganmu.</i>"]
    return "\n".join(out)


def _next_weekday(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


# ---------- ringkasan ----------

def run_afternoon(now: datetime, *, dry_run: bool = False) -> str:
    """Ringkasan sore saham Indo. Akhir pekan atau tanpa candle IHSG hari itu (libur bursa) → dilewati ("")."""
    local = now.astimezone(WIB)
    today = local.date()
    if today.weekday() >= 5:
        log.info("Akhir pekan: ringkasan sore dilewati")
        return ""
    day = idx_day(today)
    if day is None:
        log.info("Tidak ada candle IHSG hari ini (libur bursa): ringkasan sore dilewati")
        return ""
    failures: list[str] = []
    recs = [r for r in _safe(db.open_recommendations, [], "Rekomendasi terbuka", failures) if r["market"] == "IDX"]
    intel = _safe(lambda: db.recent_intel(30), [], "Intel", failures)
    disclosures = top_intel([it for it in intel if it.kind == "fakta_resmi" and _in_market(it, "IDX")
                             and _when(it) and _when(it).astimezone(WIB).date() == today], DISCLOSURE_MAX)
    nd = _next_weekday(today)
    cats = [c for c in _safe(lambda: db.catalysts_between(nd, nd), [], "Katalis", failures)
            if c["market"] == "IDX" or not c.get("symbol")][:10]

    facts = {"ihsg_pct": round(day.chg_pct, 2), "sektor": [(n, round(x, 2)) for n, x in day.sectors],
             "keterbukaan": [it.title for it in disclosures], "katalis_besok": [c["title"] for c in cats],
             "rekomendasi": [(r["symbol"], r["status"]) for r in recs]}
    para = _opening("sore", facts)

    out = [f"<b>🌇 Ringkasan Sore</b> · {HARI[today.weekday()]}, {fmt_day(today)}"]
    if para:
        out += ["", esc(para)]
    out += ["", f"IHSG: {fmt_num(day.close, 2)} ({_pct(day.chg_pct)})"]
    if day.sectors:
        top = ", ".join(f"{esc(n)} {_pct(x)}" for n, x in day.sectors[:3])
        bottom = ", ".join(f"{esc(n)} {_pct(x)}" for n, x in day.sectors[-3:]) if len(day.sectors) > 3 else ""
        out.append(f"Sektor terkuat: {top}" + (f" · terlemah: {bottom}" if bottom else ""))
    out += ["", "<b>Rekomendasi saham Indo terbuka</b>"] + ([_rec_line(r) for r in recs] or ["• tidak ada"])
    out += ["", "<b>Keterbukaan informasi penting hari ini</b>"]
    out += [fmt_intel_line(it) for it in disclosures] or ["• tidak ada"]
    out += ["", f"<b>Katalis besok</b> ({fmt_day(nd)})"] + ([fmt_catalyst_line(c) for c in cats] or ["• tidak ada"])
    text = _finish(out, failures)
    if not dry_run:
        telegram.send(text)
    return text


def run_night(now: datetime, *, dry_run: bool = False) -> str:
    """Briefing malam: futures US, rekomendasi & intel US, kabar crypto 12 jam terakhir."""
    local = now.astimezone(WIB)
    failures: list[str] = []
    fut = _safe(us_futures, [], "Futures US", failures)
    recs = _safe(db.open_recommendations, [], "Rekomendasi terbuka", failures)
    intel = _safe(lambda: db.recent_intel(30), [], "Intel", failures)
    utc = now.astimezone(timezone.utc)
    us_intel = top_intel([it for it in intel if _in_market(it, "US") and it.importance in ("tinggi", "sedang")
                          and _when(it) and _when(it) >= utc - timedelta(hours=24)], INTEL_MAX)
    cr_intel = top_intel([it for it in intel if _in_market(it, "CRYPTO")
                          and _when(it) and _when(it) >= utc - timedelta(hours=12)], INTEL_MAX)
    us_recs = [r for r in recs if r["market"] == "US"]
    cr_recs = [r for r in recs if r["market"] == "CRYPTO"]

    facts = {"futures_pct": [(n, round(x, 2)) for n, x in fut], "intel_us": [it.title for it in us_intel],
             "kabar_crypto": [it.title for it in cr_intel],
             "rekomendasi": [(r["market"], r["symbol"], r["status"]) for r in us_recs + cr_recs]}
    para = _opening("malam", facts)

    out = [f"<b>🌙 Briefing Malam</b> · {HARI[local.weekday()]}, {fmt_day(local.date())}"]
    if para:
        out += ["", esc(para)]
    out += ["", "<b>Futures indeks US</b>: " + (" · ".join(f"{esc(n)} {_pct(x)}" for n, x in fut) or "tidak tersedia")]
    out += ["", "<b>Rekomendasi saham US terbuka</b>"] + ([_rec_line(r) for r in us_recs] or ["• tidak ada"])
    out += ["<b>Intel US penting</b> (24 jam)"] + ([fmt_intel_line(it) for it in us_intel] or ["• tidak ada"])
    out += ["", "<b>Kabar crypto 12 jam terakhir</b>"] + ([fmt_intel_line(it) for it in cr_intel] or ["• tidak ada"])
    out += ["<b>Rekomendasi crypto terbuka</b>"] + ([_rec_line(r) for r in cr_recs] or ["• tidak ada"])
    cal_text, cal_keys, reminded = _calendar(now, failures)
    text = _finish(out, failures)
    if dry_run:
        return text + (f"\n\n{cal_text}" if cal_text else "")
    telegram.send(text)
    if cal_text:
        try:
            telegram.send(cal_text)
        except Exception as e:  # noqa: BLE001 - briefing sudah terkirim; pengingat dicoba lagi besok
            log.warning("Kirim pengingat kalender gagal: %s", type(e).__name__)
            return text
        stamp = now.isoformat()
        _safe(lambda: db.set_setting(REMINDED_KEY, {**reminded, **{k: stamp for k in cal_keys}}), None,
              "Simpan pengingat kalender", [])
    return text


def mode_for(schedule: str, requested: str) -> str:
    """Mode dari jadwal cron workflow; workflow_dispatch memakai input `mode`."""
    mode = (requested or "").strip() or SCHEDULE_MODE.get((schedule or "").strip(), "")
    if mode not in ("sore", "malam"):
        raise SystemExit(f"mode tidak dikenal: {mode!r} (jadwal {schedule!r})")
    return mode


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="")
    ap.add_argument("--schedule", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    mode = mode_for(a.schedule, a.mode)
    run = run_afternoon if mode == "sore" else run_night
    now = datetime.now(timezone.utc)
    if a.dry_run:
        print(run(now, dry_run=True))
        return
    with runlog.guard("evening"):
        run(now)
        log.info("Ringkasan %s selesai", mode)


if __name__ == "__main__":
    main()
