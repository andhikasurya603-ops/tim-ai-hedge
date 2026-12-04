"""Perintah ringan dari bot (lewat workflow `cek`, input `mode`):

- /whale KODE: jejak pemain besar (kode) + bacaan tim AI (satu panggilan).
- /berita KODE: berita, keterbukaan informasi, rumor, dan katalis 30 hari (kode) + bacaan tim AI.
- /whitepaper KODE: tokenomics & whitepaper crypto (penilaian tokenomics disimpan 30 hari) + kesimpulan tim AI.
- /bandingkan A B: dua aset berdampingan; angka dari kode, penilaian dari satu panggilan AI.

Bacaan tim AI tidak pernah memuat harga masuk, TP, SL, atau porsi modal (itu hitungan kode lewat /cek).
Rumor tidak pernah jadi satu-satunya dasar: berita yang isinya hanya rumor dipaksa "belum jelas" oleh kode.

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
AI_NOTE = "<i>Angka dihitung kode; bacaan oleh tim AI (DeepSeek/Gemini/Groq), bukan rekomendasi beli.</i>"
READ_PROMPT = {"whale": "read_whale", "berita": "read_news", "whitepaper": "read_project"}
READ_LABEL = {
    "whale": ("Arah pemain besar", {"positif": "🟢 akumulasi", "negatif": "🔴 distribusi"}),
    "berita": ("Sentimen berita", {"positif": "🟢 positif", "negatif": "🔴 negatif"}),
    "whitepaper": ("Kesehatan proyek", {"positif": "🟢 sehat", "negatif": "🔴 lemah"}),
}
READ_COMMON = {"campuran": "🟡 campuran", "belum_jelas": "⚪ belum jelas"}


class Reading(BaseModel):
    """Bacaan tim AI untuk /whale, /berita, /whitepaper."""
    sinyal: Literal["positif", "negatif", "campuran", "belum_jelas"]
    ringkasan: str
    poin: list[str] = Field(default_factory=list)
    pantau: list[str] = Field(default_factory=list)


class Comparison(BaseModel):
    pilihan: Literal["A", "B", "keduanya", "tidak_keduanya"]
    alasan: str
    kelebihan_a: list[str] = Field(default_factory=list)
    kelebihan_b: list[str] = Field(default_factory=list)
    risiko_a: list[str] = Field(default_factory=list)
    risiko_b: list[str] = Field(default_factory=list)


def _header(icon: str, cmd: str, asset) -> str:
    return f"<b>{icon} /{cmd} {esc(asset.symbol)}</b> · {MARKET_NAME[asset.market]}"


def _ask_read(mode: str, payload: dict) -> Reading:
    return ask_json(roles.load_prompt(READ_PROMPT[mode]), json.dumps(payload, ensure_ascii=False, default=str),
                    Reading)


def _clean(x: str) -> str:
    return x.strip().rstrip(".;")


def _reading(mode: str, payload: dict, *, rumor_only: bool = False) -> list[str]:
    """Seksi 'Bacaan tim AI'. AI mati/kuota habis: data kode tetap tampil, seksi ini diganti pemberitahuan."""
    try:
        res = _ask_read(mode, payload)
    except budget.BudgetExhausted:
        return ["", check.QUOTA_TEXT]
    except LLMUnavailable as e:
        return ["", f"Analisis AI tidak tersedia saat ini: {esc(e)}"]
    sinyal = "belum_jelas" if rumor_only else res.sinyal
    label, names = READ_LABEL[mode]
    out = ["", f"<b>🧠 Bacaan tim AI</b> · {label}: {({**names, **READ_COMMON})[sinyal]}", esc(res.ringkasan)]
    if rumor_only:
        out.append("• Isinya hanya rumor: belum cukup jadi dasar keputusan")
    out += [f"• {esc(_clean(p))}" for p in res.poin[:3] if p.strip()]
    pantau = [_clean(p) for p in res.pantau[:2] if p.strip()]
    if pantau:
        out.append(f"• Pantau: {esc('; '.join(pantau))}")
    return out


def _indicators(asset, df) -> dict | None:
    if df is None:
        return None
    try:
        return roles.indicator_summary(asset, df)
    except Exception as e:  # noqa: BLE001 - riwayat harga pendek: bacaan tetap jalan tanpa indikator
        log.info("Indikator gagal: %s", type(e).__name__)
        return None


def _base(asset, df) -> dict:
    out = {"simbol": asset.symbol, "pasar": asset.market}
    ind = _indicators(asset, df)
    if ind:
        out["indikator"] = ind
    return out


def _whale(symbol: str, market: str | None) -> str:
    r = check.resolve(symbol, market, f"/whale {symbol}")
    if isinstance(r, str):
        return r
    asset, df = r
    view = stocks.whale_view(asset.market, asset.symbol)
    if view is None:
        return "\n".join([_header("🐋", "whale", asset), "• data tidak tersedia saat ini"])
    lines = [_header("🐋", "whale", asset), *stocks.whale_lines(view)[1:]]
    lines += _reading("whale", {**_base(asset, df), "whale": view.data})
    return "\n".join([*lines, "", AI_NOTE])


def _news(symbol: str, market: str | None) -> str:
    r = check.resolve(symbol, market, f"/berita {symbol}")
    if isinstance(r, str):
        return r
    asset, df = r
    now = datetime.now(timezone.utc)
    intel = check._safe_list(lambda: db.intel_for(asset.market, asset.symbol, days=7), "Intel")
    intel = symbol_news.merge(intel, check._safe_list(
        lambda: symbol_news.fetch(asset, now - timedelta(days=7)), "Berita per aset"))
    today = now.date()
    cats = check._safe_list(lambda: db.catalysts_between(today, today + timedelta(days=30),
                                                         keys={(asset.market, asset.symbol)}), "Katalis")
    lines = [_header("📰", "berita", asset), *check._intel_sections(intel, cats)[1:]]
    if not intel and not cats:
        return "\n".join(lines)
    rumor_only = not cats and all(getattr(i, "kind", "") == "rumor" for i in intel)
    lines += _reading("berita", {**_base(asset, df), "intel_7_hari": thesis.intel_brief(intel, 15),
                                 "katalis_30_hari": thesis.catalyst_brief(cats)}, rumor_only=rumor_only)
    return "\n".join([*lines, "", AI_NOTE])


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
    asset, df = r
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
    payload = {**_base(asset, df), "tokenomics": tok.model_dump(exclude={"data", "whitepaper_url", "defillama"}),
               "data_suplai": tok.data, "data_defillama": tok.defillama}
    view = stocks.whale_view(asset.market, asset.symbol)
    if view is not None and view.data:
        payload["whale"] = view.data
    today = datetime.now(timezone.utc).date()
    cats = check._safe_list(lambda: db.catalysts_between(today, today + timedelta(days=30),
                                                         keys={(asset.market, asset.symbol)}), "Katalis")
    if cats:
        payload["katalis_30_hari"] = thesis.catalyst_brief(cats)
    lines += _reading("whitepaper", payload)
    lines += ["", "<i>Sumber: CoinGecko, DefiLlama, whitepaper resmi; penilaian tokenomics disimpan 30 hari, "
                  "kesimpulan tim AI dibuat tiap permintaan. Bukan rekomendasi beli.</i>"]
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
