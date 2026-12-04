"""Perintah ringan dari bot (lewat workflow `cek`, input `mode`):

- /whale KODE: seksi whale saja, tanpa AI.
- /berita KODE: berita, keterbukaan informasi, rumor, dan katalis 30 hari, tanpa AI.
- /whitepaper KODE: tokenomics & whitepaper crypto (analisis AI disimpan 30 hari, jadi sering tanpa biaya).
- /bandingkan A B: dua aset berdampingan; angka dari kode, penilaian dari satu panggilan AI.

Jalankan: python -m hedge.pipeline.check --mode whale|berita|whitepaper|bandingkan --symbol KODE[,KODE2]
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, Field

from hedge.agents import budget, roles, thesis, tokenomics
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.analysis import fundamentals
from hedge.intel import symbol_news
from hedge.notify import telegram
from hedge.pipeline import check
from hedge.report.format import MARKET_NAME, _trim, esc, fmt_big, fmt_link, fmt_num, fmt_price, fmt_signed_pct
from hedge.store import db
from hedge.whale import stocks

log = logging.getLogger(__name__)

MODES = ("whale", "berita", "whitepaper", "bandingkan")
FREE_NOTE = "<i>Data dihitung kode, tanpa AI (tanpa biaya).</i>"


class Comparison(BaseModel):
    pilihan: Literal["A", "B", "keduanya", "tidak_keduanya"]
    alasan: str
    kelebihan_a: list[str] = Field(default_factory=list)
    kelebihan_b: list[str] = Field(default_factory=list)
    risiko_a: list[str] = Field(default_factory=list)
    risiko_b: list[str] = Field(default_factory=list)


def _header(icon: str, cmd: str, asset) -> str:
    return f"<b>{icon} /{cmd} {esc(asset.symbol)}</b> · {MARKET_NAME[asset.market]}"


def _whale(symbol: str, market: str | None) -> str:
    r = check.resolve(symbol, market, f"/whale {symbol}")
    if isinstance(r, str):
        return r
    asset, _ = r
    view = stocks.whale_view(asset.market, asset.symbol)
    body = stocks.whale_lines(view)
    body = body[1:] if view is not None else ["• data tidak tersedia saat ini"]
    return "\n".join([_header("🐋", "whale", asset), *body, "", FREE_NOTE])


def _news(symbol: str, market: str | None) -> str:
    r = check.resolve(symbol, market, f"/berita {symbol}")
    if isinstance(r, str):
        return r
    asset, _ = r
    now = datetime.now(timezone.utc)
    intel = check._safe_list(lambda: db.intel_for(asset.market, asset.symbol, days=7), "Intel")
    intel = symbol_news.merge(intel, check._safe_list(
        lambda: symbol_news.fetch(asset, now - timedelta(days=7)), "Berita per aset"))
    today = now.date()
    cats = check._safe_list(lambda: db.catalysts_between(today, today + timedelta(days=30),
                                                         keys={(asset.market, asset.symbol)}), "Katalis")
    return "\n".join([_header("📰", "berita", asset), *check._intel_sections(intel, cats)[1:], "", FREE_NOTE])


def _supply_lines(d: dict) -> list[str]:
    lines = []
    circ, cap = d.get("circulating"), d.get("max") or d.get("total")
    if circ:
        line = f"Suplai beredar: {fmt_big(circ, prefix='')}"
        if cap:
            label = "maks" if d.get("max") else "total"
            line += f" dari {label} {fmt_big(cap, prefix='')} ({_trim(fmt_num(circ / cap * 100, 1))}%)"
        lines.append(line)
    if d.get("mcap_usd"):
        line = f"Kapitalisasi {fmt_big(d['mcap_usd'], prefix='US$')}"
        if d.get("fdv_usd"):
            line += f" · FDV {fmt_big(d['fdv_usd'], prefix='US$')}"
            if d.get("fdv_mcap"):
                line += f" (FDV/kapitalisasi {_trim(fmt_num(d['fdv_mcap'], 2))}×)"
        lines.append(line)
    return [f"• {x}" for x in lines]


def _whitepaper(symbol: str, market: str | None) -> str:
    r = check.resolve(symbol, market, f"/whitepaper {symbol}")
    if isinstance(r, str):
        return r
    asset, _ = r
    if asset.market != "CRYPTO":
        return (f"/whitepaper khusus crypto. Untuk {esc(asset.symbol)} pakai "
                f"<code>/cek {esc(asset.symbol)}</code> atau <code>/berita {esc(asset.symbol)}</code>.")
    head = _header("📄", "whitepaper", asset)
    try:
        tok = tokenomics.tokenomics_view(asset.symbol, job="cek")
    except budget.BudgetExhausted:
        return f"{head}\n\n{check.QUOTA_TEXT}"
    except LLMUnavailable as e:
        return f"{head}\n\nAnalisis AI tidak tersedia saat ini: {esc(e)}"
    lines = [head, *_supply_lines(tok.data), "", *check._tokenomics_lines(tok)]
    if tok.whitepaper_url:
        lines.append(f"• Dokumen: {fmt_link('whitepaper/dokumen resmi', tok.whitepaper_url)}")
    lines += ["", "<i>Sumber: CoinGecko, DefiLlama, whitepaper resmi; penilaian AI disimpan 30 hari.</i>"]
    return "\n".join(lines)


def _ask_compare(payload: dict) -> Comparison:
    return ask_json(roles.load_prompt("compare"), json.dumps(payload, ensure_ascii=False, default=str), Comparison)


def _profile(asset, df) -> tuple[dict, str]:
    """Data satu aset untuk AI dan satu baris angka hitungan kode."""
    s = roles.indicator_summary(asset, df)
    item = {"symbol": asset.symbol, "pasar": asset.market, "indikator": s}
    if asset.market == "CRYPTO":
        try:
            tok = tokenomics.tokenomics_view(asset.symbol, job="cek")
            item["tokenomics"] = tok.model_dump(exclude={"whitepaper_url"})
        except (LLMUnavailable, budget.BudgetExhausted):
            raise
        except Exception as e:  # noqa: BLE001
            log.info("Tokenomics gagal: %s", type(e).__name__)
    else:
        try:
            item["fundamental"] = fundamentals.metrics(asset.symbol, asset.market)
        except Exception as e:  # noqa: BLE001
            log.info("Fundamental gagal: %s", type(e).__name__)
    view = stocks.whale_view(asset.market, asset.symbol)
    if view is not None and view.data:
        item["whale"] = view.data
    intel = check._safe_list(lambda: db.intel_for(asset.market, asset.symbol, days=7), "Intel")
    if intel:
        item["intel_7_hari"] = thesis.intel_brief(intel, 5)
    close = float(df["close"].iloc[-1])
    parts = [f"harga {fmt_price(close, asset.quote_ccy or 'IDR')}"]
    for key, label in (("chg_5h_pct", "5 hari"), ("chg_20h_pct", "20 hari")):
        if s.get(key) is not None:
            parts.append(f"{label} {fmt_signed_pct(s[key], 1)}")
    parts += [f"RSI {_trim(fmt_num(s['rsi14'], 1))}", f"volume {_trim(fmt_num(s['rasio_volume'], 2))}× rata-rata"]
    where = ", ".join(asset.venues) or "tidak ada di aplikasimu"
    line = f"<b>{esc(asset.symbol)}</b> ({MARKET_NAME[asset.market]} · beli di: {esc(where)}): {' · '.join(parts)}"
    return item, line


def _compare(symbols: str, market: str | None) -> str:
    syms = [x.strip().upper() for x in symbols.replace(" ", ",").split(",") if x.strip()]
    if len(syms) != 2 or syms[0] == syms[1]:
        return "Sebutkan dua simbol berbeda, mis. <code>/bandingkan BBCA BBRI</code>."
    got = []
    for sym in syms:
        r = check.resolve(sym, market, f"/bandingkan {' '.join(syms)}")
        if isinstance(r, str):
            return r
        got.append(r)
    (a, _), (b, _) = got
    head = f"<b>⚖️ /bandingkan {esc(a.symbol)} vs {esc(b.symbol)}</b>"
    try:
        profiles = [_profile(asset, df) for asset, df in got]
        res = _ask_compare({"aset": [p[0] for p in profiles], "keterangan": "aset pertama = A, kedua = B"})
    except budget.BudgetExhausted:
        return f"{head}\n\n{check.QUOTA_TEXT}"
    except LLMUnavailable as e:
        return f"{head}\n\nAnalisis AI tidak tersedia saat ini: {esc(e)}"
    choice = {"A": f"<b>{esc(a.symbol)}</b>", "B": f"<b>{esc(b.symbol)}</b>",
              "keduanya": "keduanya layak", "tidak_keduanya": "belum ada yang layak"}[res.pilihan]
    lines = [head, "", *[p[1] for p in profiles], "", f"Pilihan tim: {choice}", esc(res.alasan)]
    for label, xs in ((f"Kelebihan {a.symbol}", res.kelebihan_a), (f"Kelebihan {b.symbol}", res.kelebihan_b),
                      (f"Risiko {a.symbol}", res.risiko_a), (f"Risiko {b.symbol}", res.risiko_b)):
        if xs:
            lines.append(f"• {esc(label)}: {esc('; '.join(x.strip().rstrip('.;') for x in xs))}")
    lines += ["", f"Untuk zona masuk, TP, SL, dan porsi modal: <code>/cek {esc(a.symbol)}</code> atau "
                  f"<code>/cek {esc(b.symbol)}</code>."]
    return "\n".join(lines)


BUILDERS = {"whale": _whale, "berita": _news, "whitepaper": _whitepaper, "bandingkan": _compare}


def build_task(mode: str, symbol: str, market: str | None = None) -> str:
    if mode not in BUILDERS:
        raise SystemExit(f"mode tidak dikenal: {mode!r}")
    return BUILDERS[mode](symbol, market)


def run_task(mode: str, symbol: str, market: str | None = None, *, dry_run: bool = False) -> str:
    if mode not in BUILDERS:
        raise SystemExit(f"mode tidak dikenal: {mode!r}")
    with budget.job("cek"):
        text = build_task(mode, symbol, market)
    if not dry_run:
        telegram.send(text)
    return text
