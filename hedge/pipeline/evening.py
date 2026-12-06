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
from hedge.analysis import crypto_mood, macro
from hedge.intel import calendar_alert
from hedge.intel.rotation import IDX_INDEX_PATH, IDX_SECTORS
from hedge.notify import telegram
from hedge.report.format import (esc, fmt_catalyst_line, fmt_day, fmt_intel_line, fmt_num,
                                 fmt_price, fmt_signed_pct, format_crypto_mood)
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
PROMPT = Path(__file__).resolve().parents[1] / "agents" / "prompts" / "evening.md"
HARI = ("Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu")
STATUS_NAME = {"menunggu": "menunggu harga masuk", "aktif": "aktif", "tp1": "TP1 tercapai, sisa jalan"}
FUTURES = {"ES=F": "S&P 500 (ES=F)", "NQ=F": "Nasdaq 100 (NQ=F)"}
SCHEDULE_MODE = {"0 17 * * *": "tengah_malam", "0 13 * * *": "malam", "5 10 * * 1-5": "tengah_malam"}
DISCLOSURE_MAX = 8
INTEL_MAX = 6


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


def _last_weekday(d: date) -> date:
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def _snap_line(snap: dict, key: str, label: str, decimals: int = 2) -> str | None:
    v = snap.get(key)
    if not isinstance(v, dict) or v.get("terakhir") is None:
        return None
    chg = f" ({_pct(v['chg_1h_pct'])})" if v.get("chg_1h_pct") is not None else ""
    return f"{label}: {fmt_num(float(v['terakhir']), decimals)}{chg}"


# ---------- ringkasan ----------

def run_midnight(now: datetime, *, dry_run: bool = False) -> str:
    """Rangkuman jam 00.00 WIB: makro dunia, saham US, crypto, dan saham Indo + insight tim AI (tanpa rekomendasi)."""
    local = now.astimezone(WIB)
    today = local.date()
    utc = now.astimezone(timezone.utc)
    failures: list[str] = []

    snap = _safe(macro.snapshot, {}, "Data makro dunia", failures) or {}
    fut = _safe(us_futures, [], "Futures US", failures)
    mood = _safe(crypto_mood.snapshot, None, "Suasana pasar crypto", failures)
    if mood is not None:
        failures += [f"{n}: gagal" for n in mood.failures]

    idx_ref = _last_weekday(today - timedelta(days=1) if local.hour < 16 else today)
    day = _safe(lambda: idx_day(idx_ref), None, "IHSG & sektor BEI", failures)

    intel = _safe(lambda: db.recent_intel(32), [], "Intel", failures)
    us_intel = top_intel([it for it in intel if _in_market(it, "US") and it.importance in ("tinggi", "sedang")
                          and _when(it) and _when(it) >= utc - timedelta(hours=24)], INTEL_MAX)
    cr_intel = top_intel([it for it in intel if _in_market(it, "CRYPTO") and it.importance in ("tinggi", "sedang")
                          and _when(it) and _when(it) >= utc - timedelta(hours=24)], INTEL_MAX)
    idx_intel = top_intel([it for it in intel if _in_market(it, "IDX")
                           and (it.kind == "fakta_resmi" or it.importance in ("tinggi", "sedang"))
                           and _when(it) and _when(it) >= utc - timedelta(hours=32)], DISCLOSURE_MAX)

    facts = {
        "makro": {k: snap[k] for k in ("S&P 500", "Nasdaq", "US10Y", "USD/IDR", "BTC", "Dominasi BTC %")
                  if snap.get(k) is not None},
        "futures_us": [(n, round(x, 2)) for n, x in fut],
        "ihsg": ({"tgl": idx_ref.isoformat(), "pct": round(day.chg_pct, 2),
                  "sektor": [(n, round(x, 2)) for n, x in day.sectors[:3]]} if day else None),
        "intel_us": [it.title for it in us_intel[:5]],
        "intel_crypto": [it.title for it in cr_intel[:5]],
        "intel_idx": [it.title for it in idx_intel[:5]],
    }
    para = _opening("tengah_malam", facts)

    out = [f"<b>🌃 Rangkuman Tengah Malam (00.00 WIB)</b> · {HARI[local.weekday()]}, {fmt_day(today)}"]
    if para:
        out += ["", f"<b>Insight:</b> {esc(para)}"]

    macro_parts = [x for x in (
        _snap_line(snap, "US10Y", "Yield US 10Y"),
        _snap_line(snap, "USD/IDR", "USD/IDR", 0),
    ) if x]
    if fut:
        macro_parts.append("Futures US: " + ", ".join(f"{esc(n)} {_pct(x)}" for n, x in fut))
    out += ["", "<b>🌍 Makro Dunia</b>"] + (macro_parts or ["• data makro belum tersedia"])

    us_head = [x for x in (_snap_line(snap, "S&P 500", "S&P 500"), _snap_line(snap, "Nasdaq", "Nasdaq")) if x]
    out += ["", "<b>🇺🇸 Saham US</b>" + (f" · {' · '.join(us_head)}" if us_head else "")]
    out += [fmt_intel_line(it) for it in us_intel] or ["• tidak ada berita penting 24 jam terakhir"]

    cr_head = [x for x in (_snap_line(snap, "BTC", "BTC", 0),) if x]
    if snap.get("Dominasi BTC %") is not None:
        cr_head.append(f"Dominasi BTC {fmt_num(float(snap['Dominasi BTC %']), 1)}%")
    out += ["", "<b>🪙 Crypto</b>" + (f" · {' · '.join(cr_head)}" if cr_head else "")]
    if mood is not None:
        out += format_crypto_mood(mood)
    out += [fmt_intel_line(it) for it in cr_intel] or ["• tidak ada berita penting 24 jam terakhir"]

    out += ["", f"<b>🇮🇩 Saham Indonesia</b> ({fmt_day(idx_ref)})"]
    if day is not None:
        out.append(f"IHSG: {fmt_num(day.close, 2)} ({_pct(day.chg_pct)})")
        if day.sectors:
            top = ", ".join(f"{esc(n)} {_pct(x)}" for n, x in day.sectors[:3])
            bottom = ", ".join(f"{esc(n)} {_pct(x)}" for n, x in day.sectors[-3:]) if len(day.sectors) > 3 else ""
            out.append(f"Sektor terkuat: {top}" + (f" · terlemah: {bottom}" if bottom else ""))
    else:
        out.append("• data IHSG hari bursa tersebut belum tersedia (libur bursa)")
    out += [fmt_intel_line(it) for it in idx_intel] or ["• tidak ada keterbukaan/berita penting"]

    text = _finish(out, failures)
    if not dry_run:
        telegram.send(text)
    return text


run_afternoon = run_midnight  # alias kompatibilitas ke belakang


def run_night(now: datetime, *, dry_run: bool = False) -> str:
    """Briefing malam ringkas (20.00 WIB): agenda/katalis besok + status seluruh rekomendasi terbuka + futures US."""
    local = now.astimezone(WIB)
    today = local.date()
    tomorrow = today + timedelta(days=1)
    failures: list[str] = []
    fut = _safe(us_futures, [], "Futures US", failures)
    recs = _safe(db.open_recommendations, [], "Rekomendasi terbuka", failures)
    cats = _safe(lambda: db.catalysts_between(tomorrow, tomorrow), [], "Katalis besok", failures)[:10]

    has_activity = bool(recs or cats or any(abs(x) >= 1.0 for _, x in fut))
    facts = {"futures_pct": [(n, round(x, 2)) for n, x in fut],
             "katalis_besok": [c["title"] for c in cats],
             "rekomendasi": [(r["market"], r["symbol"], r["status"]) for r in recs]}
    para = _opening("malam", facts) if has_activity else None

    out = [f"<b>🌙 Briefing Malam Ringkas (20.00 WIB)</b> · {HARI[local.weekday()]}, {fmt_day(today)}"]
    if para:
        out += ["", esc(para)]
    out += ["", "<b>Futures indeks US</b>: " + (" · ".join(f"{esc(n)} {_pct(x)}" for n, x in fut) or "tidak tersedia")]
    out += ["", "<b>Status rekomendasi terbuka</b>"] + ([_rec_line(r) for r in recs] or ["• tidak ada"])
    out += ["", f"<b>Agenda &amp; katalis besok</b> ({fmt_day(tomorrow)})"]
    out += [fmt_catalyst_line(c) for c in cats] or ["• tidak ada"]
    cal_text, cal_keys, reminded = _calendar(now, failures)
    if cal_text:
        out += ["", cal_text]
    text = _finish(out, failures)
    if dry_run:
        return text
    telegram.send(text)
    if cal_text:
        stamp = now.isoformat()
        _safe(lambda: db.set_setting(REMINDED_KEY, {**reminded, **{k: stamp for k in cal_keys}}), None,
              "Simpan pengingat kalender", [])
    return text


def mode_for(schedule: str, requested: str) -> str:
    """Mode dari jadwal cron workflow; workflow_dispatch memakai input `mode`."""
    raw = (requested or "").strip() or SCHEDULE_MODE.get((schedule or "").strip(), "")
    if raw == "sore":
        raw = "tengah_malam"
    if raw not in ("tengah_malam", "malam"):
        raise SystemExit(f"mode tidak dikenal: {raw!r} (jadwal {schedule!r})")
    return raw


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="")
    ap.add_argument("--schedule", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    mode = mode_for(a.schedule, a.mode)
    run = run_midnight if mode == "tengah_malam" else run_night
    now = datetime.now(timezone.utc)
    if a.dry_run:
        print(run(now, dry_run=True))
        return
    with runlog.guard("evening"):
        run(now)
        log.info("Ringkasan %s selesai", mode)


if __name__ == "__main__":
    main()
