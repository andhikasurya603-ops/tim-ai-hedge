"""Hasil laporan keuangan pasca-rilis (Backlog #1).

Sehari setelah tanggal earnings di tabel `catalysts`, kode mengambil laporan kuartalan dari yfinance,
menghitung pertumbuhan pendapatan & laba bersih QoQ dan YoY, lalu satu panggilan AI menilai kualitas laba.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from hedge.agents import budget, roles
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.notify import telegram
from hedge.report.format import MARKET_NAME, _trim, esc, fmt_num, fmt_signed_pct
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
STATE_KEY = "earnings_reported"
KEEP_DAYS = 30
MAX_PER_RUN = 5
KUALITAS_LABEL = {"kuat": "🟢 kuat", "wajar": "🟡 wajar", "lemah": "🔴 lemah"}


class EarningsRead(BaseModel):
    kualitas: Literal["kuat", "wajar", "lemah"]
    ringkasan: str
    risiko: str = ""


def _fetch_quarterly(market: str, symbol: str):
    import yfinance as yf

    ticker = f"{symbol}.JK" if market == "IDX" else symbol
    return yf.Ticker(ticker).quarterly_income_stmt


def _series(df, names: tuple[str, ...]):
    if df is None or df.empty:
        return None
    for n in names:
        if n in df.index:
            s = df.loc[n].dropna()
            if len(s) >= 2:
                return s
    return None


def _pct(new: float, old: float) -> float | None:
    if old == 0:
        return None
    return (new - old) / abs(old) * 100.0


def compute_metrics(inc) -> dict | None:
    """Hitung QoQ & YoY pendapatan dan laba bersih dari DataFrame kuartalan (terbaru di kolom pertama)."""
    rev = _series(inc, ("Total Revenue", "Operating Revenue", "Revenue"))
    ni = _series(inc, ("Net Income", "Net Income Common Stockholders", "Net Income Continuous Operations"))
    if rev is None and ni is None:
        return None
    out: dict = {}
    if rev is not None:
        out["rev_qoq_pct"] = round(_pct(float(rev.iloc[0]), float(rev.iloc[1])), 2) if len(rev) >= 2 else None
        out["rev_yoy_pct"] = round(_pct(float(rev.iloc[0]), float(rev.iloc[4])), 2) if len(rev) >= 5 else None
    if ni is not None:
        out["laba_qoq_pct"] = round(_pct(float(ni.iloc[0]), float(ni.iloc[1])), 2) if len(ni) >= 2 else None
        out["laba_yoy_pct"] = round(_pct(float(ni.iloc[0]), float(ni.iloc[4])), 2) if len(ni) >= 5 else None
    if rev is not None and ni is not None and float(rev.iloc[0]) > 0:
        out["margin_bersih_pct"] = round(float(ni.iloc[0]) / float(rev.iloc[0]) * 100.0, 2)
        if len(rev) >= 2 and len(ni) >= 2 and float(rev.iloc[1]) > 0:
            out["margin_sebelumnya_pct"] = round(float(ni.iloc[1]) / float(rev.iloc[1]) * 100.0, 2)
    return out


def _ask_quality(payload: dict) -> EarningsRead:
    with budget.job("intel"):
        return ask_json(roles.load_prompt("earnings_result"),
                        json.dumps(payload, ensure_ascii=False, default=str), EarningsRead)


def _format_message(market: str, symbol: str, metrics: dict, read: EarningsRead | None) -> str:
    lines = [f"📑 <b>Hasil Laporan Keuangan: {esc(symbol)}</b> · {MARKET_NAME.get(market, market)}"]
    rev_parts = []
    if metrics.get("rev_qoq_pct") is not None:
        rev_parts.append(f"QoQ {fmt_signed_pct(metrics['rev_qoq_pct'], 1)}")
    if metrics.get("rev_yoy_pct") is not None:
        rev_parts.append(f"YoY {fmt_signed_pct(metrics['rev_yoy_pct'], 1)}")
    if rev_parts:
        lines.append("• Pendapatan: " + " · ".join(rev_parts))
    ni_parts = []
    if metrics.get("laba_qoq_pct") is not None:
        ni_parts.append(f"QoQ {fmt_signed_pct(metrics['laba_qoq_pct'], 1)}")
    if metrics.get("laba_yoy_pct") is not None:
        ni_parts.append(f"YoY {fmt_signed_pct(metrics['laba_yoy_pct'], 1)}")
    if ni_parts:
        lines.append("• Laba bersih: " + " · ".join(ni_parts))
    if metrics.get("margin_bersih_pct") is not None:
        m_txt = f"{_trim(fmt_num(metrics['margin_bersih_pct'], 1))}%"
        if metrics.get("margin_sebelumnya_pct") is not None:
            m_txt += f" (kuartal lalu {_trim(fmt_num(metrics['margin_sebelumnya_pct'], 1))}%)"
        lines.append(f"• Margin bersih: {m_txt}")
    if read is not None:
        lines += ["", f"<b>🧠 Kualitas laba</b>: {KUALITAS_LABEL.get(read.kualitas, read.kualitas)}",
                  esc(read.ringkasan)]
        if read.risiko:
            lines.append(f"⚠️ {esc(read.risiko)}")
    lines.append(f"<i>Angka dihitung kode dari laporan kuartalan terbaru. Tinjau level: /cek {esc(symbol)}</i>")
    return "\n".join(lines)


def _pruned(raw, now: datetime) -> dict:
    out = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        try:
            if now - datetime.fromisoformat(str(v)) < timedelta(days=KEEP_DAYS):
                out[k] = v
        except (TypeError, ValueError):
            continue
    return out


def check_post_earnings(now: datetime, tracked_keys: set[tuple[str, str]], *,
                        get=db.get_setting, set_=db.set_setting, send=telegram.send,
                        fetch_quarterly=None, dry_run: bool = False) -> list[str]:
    """Cek katalis earnings kemarin untuk aset pantauan/posisi, hitung QoQ/YoY + penilaian AI, kirim Telegram."""
    equity_keys = {(m, s) for m, s in tracked_keys if m in ("IDX", "US")}
    if not equity_keys:
        return []
    yesterday = now.astimezone(WIB).date() - timedelta(days=1)
    cats = db.catalysts_between(yesterday, yesterday, keys=equity_keys)
    earnings = [c for c in cats if c.get("kind") == "earnings" and c.get("symbol")]
    if not earnings:
        return []
    fetch_q = fetch_quarterly or _fetch_quarterly
    reported = _pruned(get(STATE_KEY), now)
    out: list[str] = []
    for c in earnings[:MAX_PER_RUN]:
        m, s = str(c["market"]), str(c["symbol"])
        key = f"{m}|{s}|{c['date']}"
        if key in reported:
            continue
        try:
            metrics = compute_metrics(fetch_q(m, s))
        except Exception as e:  # noqa: BLE001
            log.info("Laporan keuangan kuartalan %s gagal: %s", m, type(e).__name__)
            continue
        if not metrics:
            continue
        read = None
        try:
            read = _ask_quality({"pasar": m, "simbol": s, "metrik_kuartalan": metrics})
        except (budget.BudgetExhausted, LLMUnavailable) as e:
            log.info("Penilaian AI laporan keuangan dilewati: %s", type(e).__name__)
        except Exception as e:  # noqa: BLE001
            log.info("Penilaian AI laporan keuangan gagal: %s", type(e).__name__)
        text = _format_message(m, s, metrics, read)
        if dry_run:
            print(text)
            out.append(text)
            continue
        try:
            try:
                send(text, reply_markup=telegram.action_buttons(m, s))
            except TypeError:
                send(text)
        except Exception as e:  # noqa: BLE001
            log.warning("Kirim hasil laporan keuangan gagal: %s", type(e).__name__)
            continue
        reported[key] = now.isoformat()
        out.append(text)
    if out and not dry_run:
        set_(STATE_KEY, reported)
    return out
