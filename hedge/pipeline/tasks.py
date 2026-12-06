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
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, Field

from hedge import config
from hedge.agents import budget, roles, thesis, tokenomics
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.analysis import basis, fundamentals, macro, screener
from hedge.data import prices, universe
from hedge.intel import rotation, symbol_news
from hedge.models import Asset
from hedge.notify import telegram
from hedge.pipeline import check
from hedge.report.format import (MARKET_NAME, _trim, esc, fmt_big, fmt_idr, fmt_link, fmt_num, fmt_price, fmt_rr,
                                 fmt_signed_pct)
from hedge.risk.sizing import open_risk_idr
from hedge.store import db
from hedge.whale import stocks

log = logging.getLogger(__name__)

MODES = ("whale", "berita", "whitepaper", "bandingkan", "portofolio", "tanya", "alert_explain", "rapor", "screen")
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


class PortfolioReview(BaseModel):
    ringkasan: str
    konsentrasi: list[str] = Field(default_factory=list)
    tesis_melemah: list[str] = Field(default_factory=list)
    searah: list[str] = Field(default_factory=list)
    saran: list[str] = Field(default_factory=list)


class QaAnswer(BaseModel):
    jawaban: str
    poin: list[str] = Field(default_factory=list)
    risiko: list[str] = Field(default_factory=list)


def _ask_portfolio(payload: dict) -> PortfolioReview:
    return ask_json(roles.load_prompt("portfolio"), json.dumps(payload, ensure_ascii=False, default=str),
                    PortfolioReview)


def _ask_qa(payload: dict) -> QaAnswer:
    return ask_json(roles.load_prompt("qa"), json.dumps(payload, ensure_ascii=False, default=str), QaAnswer)


_LEVEL_SENTENCE_RE = re.compile(
    r"([^.!?\n]*\b(?:entry|zona\s+beli|harga\s+masuk|take\s+profit|stop\s+loss|tp\s*1?|tp\s*2|sl|porsi\s+modal)\b[^.!?\n]*(?:rp|us\$|\$|\d)[^.!?\n]*[.!?]?)",
    re.IGNORECASE,
)


def _sanitize_no_levels(text: str) -> str:
    """Pagar kode (Backlog #7): buang kalimat yang mencoba menyebut angka entry/TP/SL/porsi dari jawaban /tanya."""
    cleaned = _LEVEL_SENTENCE_RE.sub("", text)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned or "Gunakan /cek KODE untuk melihat level harga masuk, TP, SL, dan porsi modal hitungan kode."


def _portfolio_returns(positions: list[dict]) -> dict[tuple[str, str], object]:
    unique = []
    seen = set()
    for p in positions:
        k = (p["market"], p["symbol"])
        if k not in seen:
            seen.add(k)
            unique.append(k)
    if len(unique) < 2:
        return {}
    rets: dict[tuple[str, str], object] = {}
    for m, s in unique[:12]:
        try:
            df = prices.fetch_daily(Asset(s, m, "L1"), days=60)
            if df is not None and len(df) >= 20:
                sr = df["close"].pct_change().dropna().tail(30)
                if len(sr) >= 15:
                    sr.index = sr.index.normalize()
                    rets[(m, s)] = sr
        except Exception as e:  # noqa: BLE001
            log.info("Harga korelasi portofolio gagal: %s", type(e).__name__)
    return rets


def _pairwise_correlations(positions: list[dict], rets: dict | None = None) -> list[dict]:
    """Hitung korelasi return 30 hari antar aset yang dipegang; laporkan pasangan dengan korelasi >= 0,70."""
    rets = _portfolio_returns(positions) if rets is None else rets
    keys = list(rets)
    pairs = []
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = keys[i], keys[j]
            joined = rets[a].align(rets[b], join="inner")
            if len(joined[0]) < 12:
                continue
            corr = float(joined[0].corr(joined[1]))
            if corr >= 0.70:
                pairs.append({"pasangan": f"{a[1]} & {b[1]}", "korelasi": round(corr, 2)})
    return sorted(pairs, key=lambda x: -x["korelasi"])


def _portfolio(_symbol: str = "ALL", _market: str | None = None) -> str:
    """Backlog #4: /portofolio — eksposur & korelasi dihitung kode, 1 panggilan AI menilai risiko & tesis."""
    positions = check._safe_list(db.user_positions, "Posisi pengguna")
    if not positions:
        return "<b>📊 /portofolio</b>\nBelum ada posisi terbuka. Catat pembelian dengan <code>/beli</code>."
    capital = float((db.get_setting("capital") if hasattr(db, "get_setting") else None) or config.SIM_START_CAPITAL)
    by_market: dict[str, float] = {}
    by_asset: dict[str, float] = {}
    total_val = 0.0
    total_cost = 0.0
    pos_briefs = []
    for p in positions:
        fx = float(p.get("fx_at_entry") or 1.0)
        qty = float(p.get("qty_open") or 0.0)
        entry = float(p.get("entry_price") or 0.0)
        last = float(p.get("last_price") or entry)
        val = qty * last * fx
        cost = qty * entry * fx
        total_val += val
        total_cost += cost
        m = str(p["market"])
        s = str(p["symbol"])
        by_market[m] = by_market.get(m, 0.0) + val
        by_asset[f"{s} ({m})"] = by_asset.get(f"{s} ({m})", 0.0) + val
        pnl_pct = ((last / entry) - 1.0) * 100 if entry > 0 else 0.0
        th = None
        try:
            t = db.get_thesis(m, s)
            if t and isinstance(t.get("body"), dict):
                th = str(t["body"].get("story") or "")[:240]
        except Exception:  # noqa: BLE001
            pass
        intel = check._safe_list(lambda m=m, s=s: db.intel_for(m, s, days=7), "Intel")
        neg = sum(1 for i in intel if i.direction == "negatif")
        pos_n = sum(1 for i in intel if i.direction == "positif")
        pos_briefs.append({
            "pasar": m, "simbol": s, "lapis": p.get("tier"), "porsi_portofolio_pct": 0.0,
            "pnl_pct": round(pnl_pct, 2), "ada_sl": p.get("stop_current") is not None,
            "tesis": th, "intel_7h_positif": pos_n, "intel_7h_negatif": neg,
            "intel_ringkas": thesis.intel_brief(intel, 3) if intel else [],
        })
    for pb in pos_briefs:
        k = f"{pb['simbol']} ({pb['pasar']})"
        pb["porsi_portofolio_pct"] = round(by_asset.get(k, 0.0) / total_val * 100, 1) if total_val else 0.0
    exp_market = {m: {"nilai_idr": round(v), "porsi_pct": round(v / total_val * 100, 1) if total_val else 0.0}
                  for m, v in sorted(by_market.items(), key=lambda kv: -kv[1])}
    total_pnl = total_val - total_cost
    total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0.0
    risk_idr = open_risk_idr(positions)
    risk_pct = (risk_idr / capital * 100) if capital > 0 else 0.0
    rets_map = _portfolio_returns(positions)
    pairs = _pairwise_correlations(positions, rets_map)
    hrp_risk: dict = {}
    if len(rets_map) >= 2 and total_val > 0:
        try:
            from hedge.analysis.portfolio_risk import analyze_portfolio_risk

            sym_rets = {f"{s} ({m})": sr for (m, s), sr in rets_map.items()}
            w_cur = {k: v / total_val for k, v in by_asset.items()}
            hrp_risk = analyze_portfolio_risk(sym_rets, w_cur)
        except Exception as e:  # noqa: BLE001
            log.debug("HRP portofolio gagal: %s", type(e).__name__)

    lines = [
        "<b>📊 /portofolio</b> · Tinjauan Posisi Nyata",
        f"Nilai total: {fmt_idr(total_val)} ({_trim(fmt_num(total_val / capital * 100, 1))}% dari modal) · "
        f"Untung/rugi: {fmt_idr(total_pnl)} ({fmt_signed_pct(total_pnl_pct, 1)})",
        f"Total risiko terbuka ke SL: {fmt_idr(risk_idr)} ({_trim(fmt_num(risk_pct, 1))}% modal)",
        "Sebaran pasar: " + " · ".join(f"{MARKET_NAME.get(m, m)} {_trim(fmt_num(d['porsi_pct'], 1))}%"
                                       for m, d in exp_market.items()),
    ]
    if hrp_risk:
        lines.append(
            f"Volatilitas tahunan: {_trim(fmt_num(hrp_risk['volatilitas_tahunan_pct'], 1))}% · "
            f"Rasio diversifikasi: {fmt_num(hrp_risk['rasio_diversifikasi'], 2)}"
        )
    if pairs:
        lines.append("Pasangan searah (korelasi ≥ 0,70): " + ", ".join(
            f"{esc(p['pasangan'])} ({fmt_num(p['korelasi'], 2)})" for p in pairs[:5]))

    payload = {
        "jumlah_posisi": len(positions),
        "terpakai_dari_modal_pct": round(total_val / capital * 100, 1) if capital else 0.0,
        "pnl_total_pct": round(total_pnl_pct, 2),
        "risiko_terbuka_pct_modal": round(risk_pct, 2),
        "eksposur_pasar": exp_market,
        "pasangan_searah": pairs,
        **({"risiko_hrp": hrp_risk} if hrp_risk else {}),
        "posisi": pos_briefs,
    }
    try:
        res = _ask_portfolio(payload)
        lines += ["", "<b>🧠 Tinjauan tim AI</b>", esc(res.ringkasan)]
        for lbl, xs in (("Konsentrasi", res.konsentrasi), ("Tesis melemah", res.tesis_melemah),
                        ("Bergerak searah", res.searah), ("Catatan", res.saran)):
            if xs:
                lines.append(f"• <b>{lbl}</b>: " + esc("; ".join(_clean(x) for x in xs[:3] if x.strip())))
    except budget.BudgetExhausted:
        lines += ["", check.QUOTA_TEXT]
    except LLMUnavailable as e:
        lines += ["", f"Analisis AI tidak tersedia saat ini: {esc(e)}"]
    lines += ["", AI_NOTE]
    return "\n".join(lines)


def _detect_symbols(question: str) -> list[Asset]:
    """Cari simbol aset yang disebut dalam pertanyaan bebas (maks 3 aset)."""
    tokens = set(re.findall(r"\b[A-Za-z0-9]{2,10}\b", question.upper()))
    found: list[Asset] = []
    seen = set()
    for m in config.MARKETS:
        try:
            assets = db.load_assets(m)
        except Exception:  # noqa: BLE001
            assets = []
        for a in assets:
            if a.symbol in tokens and a.key not in seen:
                seen.add(a.key)
                found.append(a)
                if len(found) >= 3:
                    return found
    return found


def _tanya(question: str, _market: str | None = None) -> str:
    """Backlog #7: /tanya — 1 panggilan AI menjawab pertanyaan bebas berbasis data tersimpan, tanpa angka level."""
    q = (question or "").strip()
    if not q:
        return "Tulis pertanyaan setelah perintah, mis. <code>/tanya kenapa BBCA turun minggu ini?</code>"
    matched = _detect_symbols(q)
    today = datetime.now(timezone.utc).date()
    aset_ctx = []
    for a in matched:
        ctx: dict = {"simbol": a.symbol, "pasar": a.market, "nama": a.name}
        try:
            df = prices.fetch_daily(a, days=60)
            if df is not None and len(df) >= 20:
                ind = _indicators(a, df)
                if ind:
                    ctx["indikator"] = ind
        except Exception:  # noqa: BLE001
            pass
        try:
            th = db.get_thesis(a.market, a.symbol)
            if th and isinstance(th.get("body"), dict):
                ctx["tesis"] = th["body"]
        except Exception:  # noqa: BLE001
            pass
        intel = check._safe_list(lambda a=a: db.intel_for(a.market, a.symbol, days=7), "Intel")
        if intel:
            ctx["intel_7_hari"] = thesis.intel_brief(intel, 6)
        cats = check._safe_list(lambda a=a: db.catalysts_between(today, today + timedelta(days=30), keys={a.key}), "Katalis")
        if cats:
            ctx["katalis_30_hari"] = thesis.catalyst_brief(cats[:6])
        try:
            wv = stocks.whale_view(a.market, a.symbol, save=False)
            if wv is not None and wv.data:
                ctx["whale"] = wv.data
        except Exception:  # noqa: BLE001
            pass
        aset_ctx.append(ctx)

    positions = check._safe_list(db.user_positions, "Posisi pengguna")
    held_syms = sorted({f"{p['symbol']} ({p['market']})" for p in positions})
    payload = {"pertanyaan": q, "aset_terkait": aset_ctx, "posisi_dipegang": held_syms}
    head = f"<b>💬 /tanya</b> · {esc(q[:140])}"
    try:
        res = _ask_qa(payload)
    except budget.BudgetExhausted:
        return f"{head}\n\n{check.QUOTA_TEXT}"
    except LLMUnavailable as e:
        return f"{head}\n\nAnalisis AI tidak tersedia saat ini: {esc(e)}"

    lines = [head, "", esc(_sanitize_no_levels(res.jawaban))]
    for p in res.poin[:3]:
        clean = _sanitize_no_levels(_clean(p))
        if clean:
            lines.append(f"• {esc(clean)}")
    if res.risiko:
        risks = [_sanitize_no_levels(_clean(r)) for r in res.risiko[:2] if r.strip()]
        if risks:
            lines.append(f"⚠️ Risiko: {esc('; '.join(risks))}")
    lines += ["", "<i>Jawaban berbasis data tersimpan tim AI. Untuk zona masuk, TP, SL, dan porsi modal gunakan /cek KODE.</i>"]
    return "\n".join(lines)


class AlertExplain(BaseModel):
    penjelasan: str
    risiko: str = ""


ALERT_KIND_LABEL = {
    "sl": "Stop Loss tersentuh",
    "tp1": "Take Profit 1 tercapai",
    "tp2": "Take Profit 2 tercapai",
    "trailing": "Trailing Stop tersentuh",
    "btc_drop": "BTC turun tajam (1 jam)",
    "arb": "Saham menyentuh batas ARB",
}


def _ask_alert_explain(payload: dict) -> AlertExplain:
    with budget.job("intel"):
        return ask_json(roles.load_prompt("alert_explain"),
                        json.dumps(payload, ensure_ascii=False, default=str), AlertExplain)


def _alert_explain(symbol_and_kind: str, market: str | None = None) -> str:
    """Backlog #3: penjelasan AI singkat pasca alert harga monitor (lewat workflow `cek`)."""
    raw = (symbol_and_kind or "").strip()
    if "|" in raw:
        sym, kind = raw.split("|", 1)
    else:
        sym, kind = raw, "sl"
    sym = sym.strip().upper()
    kind = kind.strip().lower()
    mkt = (market or ("CRYPTO" if kind == "btc_drop" else "IDX")).upper()
    now = datetime.now(timezone.utc)
    today = now.date()
    asset = Asset(sym, mkt, "L1")
    intel = check._safe_list(lambda: db.intel_for(mkt, sym, days=2), "Intel")
    intel = symbol_news.merge(intel, check._safe_list(
        lambda: symbol_news.fetch(asset, now - timedelta(days=2)), "Berita per aset"))
    cats = check._safe_list(lambda: db.catalysts_between(today - timedelta(days=1), today + timedelta(days=7),
                                                         keys={(mkt, sym)}), "Katalis")
    price_ctx = None
    try:
        from hedge.analysis.indicators import volume_ratio

        df = prices.fetch_daily(asset, days=30)
        if df is not None and len(df) >= 2:
            c = df["close"].dropna()
            chg1 = round((float(c.iloc[-1]) / float(c.iloc[-2]) - 1) * 100, 2)
            chg5 = round((float(c.iloc[-1]) / float(c.iloc[-6]) - 1) * 100, 2) if len(c) > 5 else None
            price_ctx = {"perubahan_1_hari_pct": chg1, "perubahan_5_hari_pct": chg5,
                         "rasio_volume": round(volume_ratio(df), 2)}
    except Exception as e:  # noqa: BLE001
        log.info("Harga alert_explain gagal: %s", type(e).__name__)
    wv = None
    try:
        w = stocks.whale_view(mkt, sym, save=False)
        wv = w.data if w and w.data else None
    except Exception:  # noqa: BLE001
        pass
    th = None
    try:
        th_row = db.get_thesis(mkt, sym)
        th = (th_row or {}).get("body", {}).get("story") if isinstance(th_row, dict) else None
    except Exception:  # noqa: BLE001
        pass
    label = ALERT_KIND_LABEL.get(kind, kind)
    head = f"<b>🧠 Penjelasan Alert: {esc(sym)}</b> ({esc(label)})"
    payload = {
        "simbol": sym, "pasar": mkt, "jenis_alert": label,
        "harga_terakhir": price_ctx,
        "whale": wv,
        "tesis_terakhir": th,
        "berita_48_jam": thesis.intel_brief(intel, 8),
        "katalis_dekat": thesis.catalyst_brief(cats[:6]),
    }
    try:
        res = _ask_alert_explain(payload)
    except (budget.BudgetExhausted, LLMUnavailable) as e:
        return f"{head}\nAnalisis AI tidak tersedia saat ini ({esc(type(e).__name__)}). Cek berita: <code>/berita {esc(sym)}</code>."
    lines = [head, esc(res.penjelasan)]
    if res.risiko:
        lines.append(f"⚠️ {esc(res.risiko)}")
    if intel:
        top = intel[:2]
        lines.append("Sumber: " + " · ".join(fmt_link(it.source, it.source_url) for it in top))
    return "\n".join(lines)


def _rapor(symbol: str, market: str | None) -> str:
    """/rapor: rekam jejak sejak awal + kalibrasi keyakinan + pembanding indeks (kode saja, Rp0)."""
    from hedge.audit import track_record

    return "\n".join(track_record.format_record(track_record.load()))


def _screen_candidates(market: str, strategy: str):
    """Ambil universe, harga, benchmark, kunci aset terbuka/dipegang, lalu jalankan screener kode."""
    assets = check._safe_list(lambda: db.load_assets(market), f"Muat aset {market}")  # type: ignore[arg-type]
    if not assets:
        if market == "IDX":
            assets = universe.idx_universe()
        elif market == "US":
            assets = universe.us_universe()
        else:
            assets = universe.crypto_universe()
    is_micin = strategy == "micin"
    eff_strat = "harian" if is_micin else strategy
    if market == "CRYPTO":
        if is_micin:
            micins = sorted((a for a in assets if a.tier == "MICIN"),
                            key=lambda a: float(a.mcap or 0.0), reverse=True)[:80]
            assets = [a for a in assets if a.symbol == "BTC"][:1] + micins
        else:
            assets = [a for a in assets if a.tier != "MICIN"]
    days = 260 if eff_strat == "investasi" else 120
    frames, _ = prices.fetch_many(assets, days=days)
    benches: dict = {}
    if market == "IDX":
        bm = prices.fetch_idx_benchmark(days=days)
        if bm is not None:
            benches["IDX"] = bm
    elif market == "US":
        bm = frames.get(("US", "SPY"))
        if bm is None:
            bm = prices.fetch_daily(Asset("SPY", "US", "L1"), days=days)
        if bm is not None:
            benches["US"] = bm
    elif market == "CRYPTO":
        bm = frames.get(("CRYPTO", "BTC"))
        if bm is None:
            bm = prices.fetch_daily(Asset("BTC", "CRYPTO", "MAJOR"), days=days)
        if bm is not None:
            benches["CRYPTO"] = bm
    open_k = check._safe_list(db.open_keys, "Rekomendasi terbuka")
    held_k = check._safe_list(db.user_position_keys, "Posisi pengguna")
    blocked = set(open_k) | set(held_k)
    cands = screener.screen(assets, frames, eff_strat, market=market, open_keys=blocked,
                            benchmarks=benches or None, limit=8, include_micin=is_micin)  # type: ignore[arg-type]
    if is_micin:
        cands = [c for c in cands if c.asset.tier == "MICIN"]
    elif cands:
        cands = screener.apply_meta_filter(cands, frames, benches or None)
    if eff_strat == "harian" and cands:
        from dataclasses import replace as _dc_replace

        enriched: list[screener.ScreenCandidate] = []
        for c in cands:
            try:
                df_1h = prices.fetch_hourly(c.asset, hours=120)
                ih = screener.intraday_harian_score(df_1h)
            except Exception:  # noqa: BLE001
                ih = None
            if ih:
                new_score = round(max(0.0, min(1.0, c.score + ih["bonus"])), 4)
                enriched.append(_dc_replace(c, score=new_score, metrics={**c.metrics, **ih}))
            else:
                enriched.append(c)
        cands = sorted(enriched, key=lambda x: screener._rank_score(x.asset.tier, x.score), reverse=True)
    rot = None
    if eff_strat != "harian":
        try:
            rot = rotation.rotation_snapshot()
        except Exception:  # noqa: BLE001
            pass
    return cands, rot


_LAST_SCREEN_BUTTONS: list[tuple[str, str]] = []
_LAST_SCREEN_PROMOTABLE: set[tuple[str, str]] = set()


def _screen_near_misses(market: str, strategy: str, *, limit: int = 4) -> list[screener.NearMiss]:
    assets = check._safe_list(lambda: db.load_assets(market), f"Muat aset {market}")  # type: ignore[arg-type]
    if not assets:
        if market == "IDX":
            assets = universe.idx_universe()
        elif market == "US":
            assets = universe.us_universe()
        else:
            assets = universe.crypto_universe()
    is_micin = strategy == "micin"
    eff_strat = "harian" if is_micin else strategy
    if market == "CRYPTO":
        if is_micin:
            assets = [a for a in assets if a.tier == "MICIN"][:60]
        else:
            assets = [a for a in assets if a.tier != "MICIN"]
    frames, _ = prices.fetch_many(assets, days=120)
    open_k = check._safe_list(db.open_keys, "Rekomendasi terbuka")
    held_k = check._safe_list(db.user_position_keys, "Posisi pengguna")
    return screener.find_near_misses(
        assets, frames, eff_strat, market=market, open_keys=set(open_k) | set(held_k),
        limit=limit, include_micin=is_micin,  # type: ignore[arg-type]
    )


def _screen(strategy: str, market: str | None) -> str:
    """/screen [pasar] [strategi]: saring dengan kode + kurasi Kepala Tim (CIO) & tesis kontekstual."""
    mkt = (market or "IDX").upper()
    strat = (strategy or "swing").strip().lower()
    if strat not in ("harian", "pullback", "breakout", "rebound", "swing", "investasi", "micin"):
        strat = "swing"
    label = screener.STRATEGY_LABEL.get(strat, strat)
    head = f"<b>🔎 Screener · {MARKET_NAME.get(mkt, mkt)} · {esc(label)}</b>"

    cands, rot = _screen_candidates(mkt, strat)
    _LAST_SCREEN_BUTTONS.clear()
    _LAST_SCREEN_PROMOTABLE.clear()
    if not cands:
        misses = _screen_near_misses(mkt, strat)
        if os.environ.get("SUPABASE_URL") and hasattr(db, "get_setting") and hasattr(db, "set_setting"):
            try:
                prev = db.get_setting("screener_snapshot")
                prev_d = prev if isinstance(prev, dict) else {}
                db.set_setting("screener_snapshot", {
                    **prev_d,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                    "source": f"screen:{mkt}:{strat}",
                    "near_misses": [
                        {"symbol": nm.asset.symbol, "market": nm.asset.market, "tier": nm.asset.tier,
                         "strategy": nm.strategy, "close": nm.close, "reason": nm.reason, "score": nm.score}
                        for nm in misses
                    ],
                })
            except Exception as e:  # noqa: BLE001
                log.info("Simpan near-miss /screen gagal: %s", type(e).__name__)
        if not misses:
            return f"{head}\n\nTidak ada kandidat yang memenuhi syarat teknikal/likuiditas dan R:R ≥ 1:2 saat ini."
        miss_lines = [
            head,
            "",
            "Belum ada setup siap beli penuh, tetapi ini <b>kandidat terdekat (Near-Miss)</b> yang layak dipantau:",
        ]
        for idx_i, nm in enumerate(misses, 1):
            ccy = nm.asset.quote_ccy or config.QUOTE_CCY[mkt]
            miss_lines.append(f"{idx_i}. <b>{esc(nm.asset.symbol)}</b> ({esc(nm.asset.tier)}) · "
                              f"{fmt_price(nm.close, ccy)} · <i>{esc(nm.reason)}</i>")
            _LAST_SCREEN_BUTTONS.append((mkt, nm.asset.symbol))
        miss_lines += ["", "<i>Klik tombol /cek di bawah atau tambahkan ke /pantau sambil menunggu pemicunya terpenuhi.</i>"]
        return "\n".join(miss_lines)

    now = datetime.now(timezone.utc)
    today = now.date()
    intel_map, cat_map, whale_map, fund_map, tok_map, tesis_map = {}, {}, {}, {}, {}, {}
    for c in cands:
        sym = c.asset.symbol
        it = check._safe_list(lambda c=c: db.intel_for(mkt, sym, days=7), "Intel")
        if it:
            intel_map[sym] = thesis.intel_brief(it, 6)
        cats = check._safe_list(lambda c=c: db.catalysts_between(today, today + timedelta(days=14), keys={c.asset.key}), "Katalis")
        if cats:
            cat_map[sym] = thesis.catalyst_brief(cats[:5])
        try:
            wv = stocks.whale_view(mkt, sym, save=False)
            if wv is not None and wv.data:
                whale_map[sym] = wv.data
        except Exception:  # noqa: BLE001
            pass
        if c.style != "harian":
            try:
                th = db.get_thesis(mkt, sym)
                if isinstance(th, dict) and isinstance(th.get("body"), dict) and th["body"].get("story"):
                    tesis_map[sym] = th["body"]["story"]
            except Exception:  # noqa: BLE001
                pass
            if mkt != "CRYPTO":
                f_info = c.fund if c.fund is not None else fundamentals.metrics(sym, mkt)
                if f_info:
                    fund_map[sym] = f_info
            else:
                try:
                    tv = tokenomics.tokenomics_view(sym, job="cek")
                    tok_map[sym] = tv.model_dump()
                except Exception:  # noqa: BLE001
                    pass

    rot_rows = getattr(rot, mkt.lower(), []) if rot else []
    rot_ctx = ({"menguat": [{"nama": r.name, "relatif_5h_pct": round(r.rel5, 2)} for r in sorted(rot_rows, key=lambda x: x.score, reverse=True)[:3]]}
               if rot_rows else None)
    ctx = {"intel": intel_map, "katalis": cat_map, "whale": whale_map, "fund": fund_map, "tokenomics": tok_map,
           "tesis": tesis_map, **({"rotasi": rot_ctx} if rot_ctx else {})}

    curated = None
    ai_err = None
    try:
        _, mv = macro.cached_macro_view(save=True)
        curated = roles.curate_screener(mkt, strat, mv.stance, cands, context=ctx, max_picks_out=3)
    except budget.BudgetExhausted:
        ai_err = check.QUOTA_TEXT
    except LLMUnavailable as e:
        ai_err = f"Kurasi AI tidak tersedia ({type(e).__name__})"

    by_sym = {c.asset.symbol: c for c in cands}
    lines = [head]
    if curated is not None and curated.picks:
        lines.append("")
        lines.append("<b>🧠 Kurasi Kepala Tim (CIO) &amp; Tesis</b>")
        if curated.notes:
            lines.append(f"<i>{esc(curated.notes)}</i>")
        for idx_i, p in enumerate(curated.picks, 1):
            c = by_sym[p.symbol]
            ccy = c.asset.quote_ccy or config.QUOTE_CCY[mkt]
            m = c.metrics
            stat = (f"RSI {_trim(fmt_num(m['rsi14'], 1))} · ADX {_trim(fmt_num(m.get('adx14', 0), 0))} · "
                    f"CLV {fmt_num(m.get('clv', 0), 2)} · Est. R:R {fmt_rr(c.levels.rr)}")
            lines.append("")
            lines.append(f"{idx_i}. <b>{esc(p.symbol)}</b> ({esc(c.asset.tier)}) · Keyakinan <b>{p.conviction}/10</b> · "
                         f"{fmt_price(float(m['close']), ccy)}")
            lines.append(f"• {stat}")
            lines.append(f"• <b>Tesis:</b> {esc(p.tesis)}")
            if p.katalis:
                lines.append(f"• Katalis: {esc('; '.join(p.katalis[:2]))}")
            if p.risiko:
                lines.append(f"• Risiko: {esc('; '.join(p.risiko[:2]))}")
            _LAST_SCREEN_BUTTONS.append((mkt, p.symbol))
            _LAST_SCREEN_PROMOTABLE.add((mkt, p.symbol))
    elif curated is not None:
        lines.append("")
        lines.append("<b>🧠 Kurasi Kepala Tim (CIO):</b> Belum ada yang cukup meyakinkan untuk dipilih saat ini.")
        if curated.notes:
            lines.append(f"<i>{esc(curated.notes)}</i>")

    lines += ["", f"<b>📊 Kandidat Lolos Screener Kode</b> ({len(cands)} teratas)"]
    for idx_i, c in enumerate(cands[:6], 1):
        ccy = c.asset.quote_ccy or config.QUOTE_CCY[mkt]
        m = c.metrics
        rs_txt = f" · RS {fmt_signed_pct(m['rs_20d_pct'], 1)}" if m.get("rs_20d_pct") is not None else ""
        wp_txt = f" · P(menang) {_trim(fmt_num(m['win_prob_pct'], 0))}%" if m.get("win_prob_pct") is not None else ""
        lines.append(
            f"{idx_i}. <b>{esc(c.asset.symbol)}</b> ({esc(c.strategy)}) · {fmt_price(float(m['close']), ccy)} · "
            f"RSI {_trim(fmt_num(m['rsi14'], 1))} · RVOL {_trim(fmt_num(m['vol_ratio'], 1))}x · "
            f"CMF {fmt_num(m['cmf20'], 2)}{rs_txt}{wp_txt} · R:R {fmt_rr(c.levels.rr)}"
        )
        if (mkt, c.asset.symbol) not in _LAST_SCREEN_BUTTONS and len(_LAST_SCREEN_BUTTONS) < 4:
            _LAST_SCREEN_BUTTONS.append((mkt, c.asset.symbol))
            _LAST_SCREEN_PROMOTABLE.add((mkt, c.asset.symbol))

    if ai_err:
        lines += ["", f"⚠️ {esc(ai_err)} (hasil screener kode tetap ditampilkan)."]
    if os.environ.get("SUPABASE_URL") and hasattr(db, "get_setting") and hasattr(db, "set_setting"):
        try:
            prev = db.get_setting("screener_snapshot")
            prev_d = prev if isinstance(prev, dict) else {}
            prev_cands = [x for x in (prev_d.get("candidates") or []) if not (x.get("market") == mkt and x.get("strategy") == strat)]
            cur_rows = screener.serialize_candidates(cands)
            curated_syms = [p.symbol for p in curated.picks] if (curated and curated.picks) else []
            db.set_setting("screener_snapshot", {
                **prev_d,
                "updated_at": now.isoformat(),
                "source": f"screen:{mkt}:{strat}",
                "last_curated": {"market": mkt, "strategy": strat, "symbols": curated_syms,
                                 "notes": curated.notes if curated else ""},
                "candidates": (cur_rows + prev_cands)[:60],
            })
        except Exception as e:  # noqa: BLE001
            log.info("Simpan snapshot /screen gagal: %s", type(e).__name__)
    lines += ["", "<i>Klik tombol di bawah atau ketik /cek KODE untuk analisis pro 3 tahap + zona masuk, TP, SL, dan porsi modal.</i>"]
    return "\n".join(lines)


BUILDERS = {
    "whale": _whale, "berita": _news, "whitepaper": _whitepaper, "bandingkan": _compare,
    "portofolio": _portfolio, "tanya": _tanya, "alert_explain": _alert_explain, "rapor": _rapor,
    "screen": _screen,
}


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
        markup = None
        if mode == "screen" and _LAST_SCREEN_BUTTONS:
            rows = []
            for m, s in _LAST_SCREEN_BUTTONS[:4]:
                row = [
                    {"text": f"🔍 Cek {s}", "callback_data": f"act:cek:{m}:{s}"},
                    {"text": f"📰 Berita {s}", "callback_data": f"act:berita:{m}:{s}"},
                ]
                if (m, s) in _LAST_SCREEN_PROMOTABLE:
                    row.append({"text": f"🚀 Rekomendasi {s}", "callback_data": f"prom:screen:{m}:{s}"})
                rows.append(row)
            markup = {"inline_keyboard": rows}
        telegram.send(text, **({"reply_markup": markup} if markup else {}))
    return text
