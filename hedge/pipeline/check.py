"""/cek: analisis lengkap satu aset dari semua aspek yang aktif. Hasil TIDAK disimpan sebagai rekomendasi.

Jalankan: python -m hedge.pipeline.check --symbol BBCA [--market IDX|US|CRYPTO] [--mode cek|whale|berita|whitepaper|bandingkan] [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import logging
import os
from datetime import datetime, timedelta, timezone

from hedge import config, runlog
from hedge.agents import ai_cost, budget, roles, thesis, tokenomics
from hedge.agents.llm import LLMUnavailable
from hedge.analysis import basis, fundamentals, macro
from hedge.data import defillama, listings, prices, universe
from hedge.data.universe import IDX_MANUAL, IDX_VENUES, classify_tier
from hedge.intel import symbol_news
from hedge.models import Asset
from hedge.notify import telegram
from hedge.report.format import (MARKET_NAME, STYLE_NAME, TIER_NAME, esc, fmt_catalyst_line, fmt_idr, min_rr_text,
                                 fmt_intel_line, fmt_price, fmt_rr, fmt_units)
from hedge.risk.levels import compute_levels, suggest_wait_zone
from hedge.risk.sizing import size_position
from hedge.rules import load_rules
from hedge.store import db
from hedge.whale import stocks

log = logging.getLogger(__name__)

QUOTA_TEXT = "Kuota analisis hari ini habis, coba lagi besok setelah 07.00 WIB"
FALLBACK_STYLE = "swing"
INTEL_MAX = 2
RUMOR_MAX = 1
CATALYST_MAX = 2
NOT_AVAILABLE = "⚠️ Tidak tersedia di aplikasimu, tidak direkomendasikan."
MARKET_LABEL = {"IDX": "saham Indo", "US": "saham US", "CRYPTO": "crypto"}
MARKET_ARG = {"IDX": "saham", "US": "us", "CRYPTO": "crypto"}


def capital() -> float:
    try:
        return float(db.get_setting("capital") or config.SIM_START_CAPITAL)
    except Exception:  # noqa: BLE001
        return float(config.SIM_START_CAPITAL)


def _csv_rows(path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def lookup(symbol: str) -> list[Asset]:
    """Aset dengan simbol ini di semua pasar: cache DB dulu, lalu file daftar cadangan."""
    out: list[Asset] = []
    if os.environ.get("SUPABASE_URL"):
        try:
            rows = db.client().table("assets").select("*").eq("symbol", symbol).execute().data
            out = [Asset(symbol=r["symbol"], market=r["market"], tier=r["tier"], name=r.get("name") or "",
                         venues=r.get("venues") or [], mcap=r.get("mcap"), quote_ccy=r.get("quote_ccy"))
                   for r in rows]
        except Exception as e:  # noqa: BLE001
            log.warning("Lookup DB gagal: %s", type(e).__name__)
    if out:
        return out
    for r in _csv_rows(IDX_MANUAL):
        if r["symbol"].upper() == symbol:
            mcap = float(r["mcap"]) if r.get("mcap") else None
            out.append(Asset(symbol=symbol, market="IDX", tier=classify_tier("IDX", mcap, symbol), name=r.get("name", ""),
                             venues=list(IDX_VENUES), mcap=mcap))
    if any(listings.norm_us(r["symbol"]) == symbol for r in _csv_rows(listings.US_AVAILABLE)):
        # Halaman Ajaib kadang memuat kode non-US (mis. BBCA): wajib ada juga di bursa US (screener Nasdaq).
        try:
            row = next((r for r in universe._nasdaq_screener() if listings.norm_us(r["symbol"]) == symbol), None)
        except Exception as e:  # noqa: BLE001
            log.warning("Screener Nasdaq gagal: %s", type(e).__name__)
            row = {"mcap": None, "name": ""}
        if row is not None:
            out.append(Asset(symbol=symbol, market="US", tier=classify_tier("US", row.get("mcap"), symbol),
                             name=row.get("name") or "", venues=["Ajaib"], mcap=row.get("mcap")))
    venues = sorted({r["exchange"] for r in _csv_rows(listings.CRYPTO_MANUAL) if r["symbol"].upper() == symbol})
    if venues:
        out.append(Asset(symbol=symbol, market="CRYPTO", tier=classify_tier("CRYPTO", None, symbol), venues=venues))
    return out


def _decide(available: bool, has_levels: bool, quality: int, conviction: int | None, *,
            tier: str | None = None, rr: float | None = None) -> str:
    min_conv = config.L3_MIN_CONVICTION if tier in ("L3", "MICIN") else config.MIN_CONVICTION
    rr_ok = True if tier not in ("L3", "MICIN") else (rr or 0.0) >= config.L3_MIN_RR
    if available and has_levels and quality >= roles.MIN_QUALITY and (conviction or 0) >= min_conv and rr_ok:
        return "Layak beli"
    if quality >= roles.MIN_QUALITY or (conviction or 0) >= config.MIN_CONVICTION:
        return "Tunggu"
    return "Hindari"


def _safe_list(fn, what: str) -> list:
    try:
        return list(fn() or [])
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", what, type(e).__name__)
        return []


def _intel_sections(intel: list, cats: list[dict]) -> list[str]:
    """Seksi ringkas tanpa AI: berita & keterbukaan teratas, rumor (jika ada), katalis dekat."""
    news = [it for it in thesis.top_intel(intel) if it.kind != "rumor"][:INTEL_MAX]
    rumors = [it for it in thesis.top_intel(intel) if it.kind == "rumor"][:RUMOR_MAX]
    lines = ["", "<b>Berita & keterbukaan informasi</b> (7 hari)"]
    lines += [fmt_intel_line(it) for it in news] or ["• belum ada"]
    if rumors:
        lines.append("<b>Rumor</b> (skor kredibilitas 0–1; bukan alasan tunggal)")
        lines += [fmt_intel_line(it) for it in rumors]
    if cats:
        lines.append("<b>Katalis</b> (30 hari)")
        lines += [fmt_catalyst_line(c) for c in cats[:CATALYST_MAX]]
    return lines


def _thesis_lines(t: dict | None, saved: bool) -> list[str]:
    if not t or not t.get("story"):
        return ["<b>Tesis</b>: belum ada"]
    lines = [f"<b>Tesis</b>{'' if saved else ' (tersimpan)'}: {esc(t['story'])}"]
    extra = []
    if t.get("catalysts"):
        extra.append("Katalis: " + "; ".join(t["catalysts"][:2]))
    if t.get("risks"):
        extra.append("Risiko: " + "; ".join(t["risks"][:2]))
    if extra:
        lines.append("• " + esc(" · ".join(extra)))
    rules = [r.get("description") or thesis.RULE_NAME.get(r.get("kind"), r.get("kind")) for r in t.get("invalidation") or []]
    if rules:
        lines.append(f"• Syarat gugur: {esc('; '.join(rules[:2]))}")
    return lines


def _stored_thesis(market: str, symbol: str) -> dict | None:
    try:
        row = db.get_thesis(market, symbol)
    except Exception as e:  # noqa: BLE001
        log.warning("Baca tesis gagal: %s", type(e).__name__)
        return None
    if not row:
        return None
    return {**(row.get("body") or {}), "invalidation": row.get("invalidation") or []}


def _tokenomics_lines(tok) -> list[str]:
    lines = [f"<b>Tokenomics & whitepaper</b> (skor {tok.score}/10"
             f"{', whitepaper dibaca' if tok.whitepaper_used else ', whitepaper tidak terbaca'}): {esc(tok.utility or '-')}"]
    for label, val in (("Suplai", tok.supply_notes), ("Distribusi", tok.distribution), ("Tim", tok.team),
                       ("Audit", tok.audit)):
        if val:
            lines.append(f"• {label}: {esc(val)}")
    lines += defillama.lines(tok.defillama)
    if tok.red_flags:
        lines.append(f"• 🚩 Tanda bahaya: {esc('; '.join(tok.red_flags))}")
    return lines


def _levels_lines(asset: Asset, levels, conviction: int | None, fx_to_idr: float | None) -> list[str]:
    ccy = asset.quote_ccy or "IDR"
    lines = ["", f"Zona masuk: {fmt_price(levels.entry_low, ccy)}–{fmt_price(levels.entry_high, ccy)}",
             f"TP1: {fmt_price(levels.tp1, ccy)} · TP2: {fmt_price(levels.tp2, ccy)} · "
             f"SL: {fmt_price(levels.sl, ccy)} · Rasio {fmt_rr(levels.rr)}"]
    fx = float(fx_to_idr or 0) if ccy == "USD" else 1.0
    if fx > 0 and conviction:
        s = size_position(capital(), asset.market, asset.tier, conviction, levels.entry_mid, levels.sl, fx)
        lines.append(f"Porsi untuk modalmu: {fmt_units(s, asset.market)} ≈ {fmt_idr(s.value)}")
    return lines


def _sources_line(asset: Asset, *, fund: bool, tok: bool, intel: bool, ai: bool = True) -> str:
    src = [prices.price_source(asset), "Makro: Yahoo Finance & CoinGecko"]
    if fund:
        src.append("Fundamental: Yahoo Finance")
    if tok:
        src.append("Tokenomics: CoinGecko & whitepaper")
    if intel:
        src.append("Intel: BEI/SEC/media/komunitas (lihat tautan)")
    if ai:
        src.append("Analisis: tim AI (DeepSeek/Gemini/Groq)")
    return f"Sumber: {esc('; '.join(src))}"


def _no_ai(header: str, asset: Asset, df, summary: dict, intel: list, cats: list[dict], reason: str,
           health_lines: list[str] | None = None, whale_lines: list[str] | None = None) -> str:
    """Balasan saat AI tidak bisa dipakai: tetap tampilkan level hitungan kode, data, dan intel tersimpan."""
    lines = [header, "", reason,
             f"<b>Teknikal</b> (data tanpa penilaian AI): RSI {summary['rsi14']} · rasio volume "
             f"{summary['rasio_volume']} · perubahan 5 hari {summary['chg_5h_pct']}%"]
    lines += health_lines or []
    lines += whale_lines or []
    lines += _intel_sections(intel, cats)
    lines += _thesis_lines(_stored_thesis(asset.market, asset.symbol), saved=False)
    levels = compute_levels(df, asset.market, asset.tier, FALLBACK_STYLE)
    if levels:
        lines += _levels_lines(asset, levels, None, None)
        lines.append(f"<i>Level dihitung kode untuk gaya {STYLE_NAME[FALLBACK_STYLE].lower()}, tanpa keputusan AI;"
                     " bukan rekomendasi.</i>")
    else:
        lines += ["", "Tidak ada level beli: rasio untung:rugi di bawah syarat minimum untuk gaya swing."]
    lines.append(_sources_line(asset, fund=False, tok=False, intel=bool(intel), ai=False))
    return "\n".join(lines)


def _health_section(sym: str, *, save: bool) -> list[str]:
    """Cek Kesehatan Koin (script, tanpa AI) untuk /cek crypto; disimpan ke coin_health kecuali dry run."""
    from hedge.risk import health

    try:
        h = health.check_health(sym)
    except Exception as e:  # noqa: BLE001
        log.warning("Cek kesehatan gagal: %s", type(e).__name__)
        return ["<b>Kesehatan koin</b>: data tidak tersedia saat ini"]
    if save:
        try:
            db.save_health(h.row(sym, datetime.now(timezone.utc)))
        except Exception as e:  # noqa: BLE001
            log.warning("Simpan kesehatan gagal: %s", type(e).__name__)
    return health.health_lines(h)


def resolve(symbol: str, market: str | None = None, retry: str | None = None):
    """(aset, candle harian) untuk simbol ini, atau teks balasan (simbol ambigu/tidak ditemukan/harga kosong).

    `retry`: perintah yang disarankan bila simbol ambigu (bawaan `/cek SIMBOL`)."""
    sym = symbol.strip().upper()
    if sym.endswith(".JK"):
        sym, market = sym[:-3], "IDX"
    found = lookup(sym)
    if market:
        found = [a for a in found if a.market == market] or [
            Asset(symbol=sym, market=market, tier=classify_tier(market, None, sym), venues=[])]
    if len({a.market for a in found}) > 1:
        ms = sorted({a.market for a in found}, key=["IDX", "US", "CRYPTO"].index)
        retry = esc(retry or f"/cek {sym}")
        return (f"{esc(sym)} yang mana: {' atau '.join(MARKET_LABEL[m] for m in ms)}? Ulangi dengan "
                + " atau ".join(f"<code>{retry} {MARKET_ARG[m]}</code>" for m in ms) + ".")

    df = None
    asset: Asset | None = found[0] if found else None
    if asset is not None:
        df = prices.fetch_daily(asset)
    else:
        for m in ("IDX", "US", "CRYPTO"):
            cand = Asset(symbol=sym, market=m, tier=classify_tier(m, None, sym), venues=[])
            df = prices.fetch_daily(cand)
            if df is not None:
                asset = cand
                break
        if asset is None:
            return f"Simbol <b>{esc(sym)}</b> tidak ditemukan di saham Indo, saham US, maupun crypto."
    if df is None:
        return f"Data harga <b>{esc(sym)}</b> ({MARKET_NAME[asset.market]}) tidak tersedia saat ini. Coba lagi nanti."
    return asset, df


def build_check(symbol: str, market: str | None = None, *, save_thesis: bool = True) -> str:
    r = resolve(symbol, market)
    if isinstance(r, str):
        return r
    asset, df = r
    sym = asset.symbol
    available = bool(asset.venues)
    header = (f"<b>🔎 /cek {esc(sym)}</b> · {MARKET_NAME[asset.market]} · {TIER_NAME[asset.tier]}"
              f" · beli di: {esc(', '.join(asset.venues) or 'tidak ada di aplikasimu')}")
    BENCH = {"IDX": Asset("^JKSE", "IDX", "L1"), "US": Asset("SPY", "US", "L1"), "CRYPTO": Asset("BTC", "CRYPTO", "MAJOR")}
    bench_df = None
    if sym != BENCH[asset.market].symbol:
        try:
            bench_df = prices.fetch_daily(BENCH[asset.market], days=90)
        except Exception:  # noqa: BLE001
            bench_df = None
    summary = roles.indicator_summary(asset, df, benchmark=bench_df)
    key = (asset.market, sym)
    today = datetime.now(timezone.utc).date()
    intel = _safe_list(lambda: db.intel_for(asset.market, sym, days=7), "Intel")
    intel = symbol_news.merge(intel, _safe_list(
        lambda: symbol_news.fetch(asset, datetime.now(timezone.utc) - timedelta(days=7)), "Berita per aset"))
    cats = _safe_list(lambda: db.catalysts_between(today, today + timedelta(days=30), keys={key}), "Katalis")
    ctx = {}
    if intel:
        ctx["intel_7_hari"] = thesis.intel_brief(intel, 8)
    if cats:
        ctx["katalis_30_hari"] = thesis.catalyst_brief(cats[:10])
    hl = _health_section(sym, save=save_thesis) if asset.market == "CRYPTO" else []
    whale = stocks.whale_view(asset.market, sym, save=save_thesis)
    if whale is not None and whale.data:
        ctx["whale"] = whale.data
    wl = stocks.whale_lines(whale)
    tok = None
    prev_thesis = _stored_thesis(asset.market, sym)
    use_pro = False
    try:
        # 0. Makro dari cache 4 jam (0 panggilan AI bila masih segar dari rapat pagi / /cek sebelumnya)
        snap, mv = macro.cached_macro_view(save=save_thesis)

        # 1. Tahap 1 (deepseek-flash): Analis Teknikal (multi-timeframe) + Fundamental dalam 1 panggilan
        fund_metrics = fundamentals.metrics(sym, asset.market) if asset.market != "CRYPTO" else None
        analyst_payload = {"indikator": summary, "makro": {"sikap": mv.stance, "catatan": mv.notes}, **ctx}
        if fund_metrics is not None:
            analyst_payload["metrik_fundamental"] = fund_metrics
        an = roles.check_analyst(asset.market, analyst_payload)
        tech = an.tech
        # Bedah dasar setup (kode, Rp0): hanya dimensi relevan yang dibawa ke tahap 2–3
        setup_basis = basis.classify(asset.market, tech.style, summary, whale=ctx.get("whale"),
                                     fund_metrics=fund_metrics)
        fund = an.fund if basis.needs_fundamental(asset.market, tech.style, setup_basis) else None
        if basis.needs_tokenomics(asset.market, tech.style):
            try:
                tok = tokenomics.tokenomics_view(sym, job="cek")
            except budget.BudgetExhausted:
                raise
            except Exception as e:  # noqa: BLE001  (LLMUnavailable, jaringan)
                log.warning("Tokenomics gagal: %s", type(e).__name__)

        # Tengah (100% kode, Rp0): hitung zona masuk, SL, TP1, TP2, RR
        levels = compute_levels(df, asset.market, asset.tier, tech.style)

        focus_ctx = {k: v for k, v in ctx.items() if k != "whale"}
        if "intel_7_hari" in focus_ctx and tech.style == "harian" and "fundamental" not in setup_basis:
            focus_ctx["intel_7_hari"] = focus_ctx["intel_7_hari"][:3]
        if ctx.get("whale"):
            if "arus" in setup_basis:
                focus_ctx["whale"] = ctx["whale"]
            elif basis.flow_direction(asset.market, ctx["whale"]) < 0:
                focus_ctx["peringatan_arus"] = "arus dana/whale sedang keluar (distribusi)"
        item = {"symbol": sym, "nama": asset.name, "lapis": asset.tier, "gaya": tech.style,
                "dasar_setup": setup_basis, "indikator": summary,
                "teknikal": {"kualitas": tech.quality, "catatan": tech.notes}, "makro": mv.notes,
                "rasio_untung_rugi": round(levels.rr, 2) if levels else "tidak memenuhi syarat", **focus_ctx}
        if fund:
            item["fundamental"] = fund.model_dump()
        if tok:
            item["tokenomics"] = tok.model_dump(exclude={"data"})

        # 2. Tahap 2 (Gemini/Groq gratis dulu, cadangan deepseek-flash): Bear independen lintas-model
        bear_arg = roles.bear_critique(asset.market, item)

        # 3. Tahap 3 (deepseek-v4-pro bila layak beli & anggaran < 75% target, else flash): Bull + CIO + Tesis Hidup
        use_pro = available and levels is not None and ai_cost.pro_allowed()
        verdict_payload = {
            "kandidat": {**item, "bear": bear_arg},
            "tesis_sebelumnya": prev_thesis if prev_thesis else None,
        }
        bull_arg, pick, new_thesis = roles.check_verdict(asset.market, mv.stance, verdict_payload, use_pro=use_pro)
    except budget.BudgetExhausted:
        return _no_ai(header, asset, df, summary, intel, cats, f"<b>{QUOTA_TEXT}</b>", hl, wl)
    except LLMUnavailable as e:
        return _no_ai(header, asset, df, summary, intel, cats, f"Analisis AI tidak tersedia saat ini: {esc(e)}", hl, wl)

    # Simpan tesis hidup dari Tahap 3 (0 panggilan AI tambahan!)
    th, saved = None, False
    if save_thesis and new_thesis is not None:
        inputs = thesis.ThesisInputs(tech=tech.model_dump(), fund=fund.model_dump() if fund else None,
                                     tokenomics=tok.model_dump() if tok else None,
                                     intel=thesis.intel_brief(intel), catalysts=thesis.catalyst_brief(cats))
        try:
            t = thesis.save_thesis(asset.market, sym, new_thesis, inputs, reason="/cek")
            th, saved = {**t.model_dump(exclude={"invalidation"}),
                         "invalidation": [r.model_dump() for r in t.invalidation]}, True
        except Exception as e:  # noqa: BLE001
            log.warning("Tesis tidak tersimpan: %s", type(e).__name__)
    elif new_thesis is not None:
        th = {**new_thesis.model_dump(exclude={"invalidation"}),
              "invalidation": [r.model_dump() for r in new_thesis.invalidation]}
    if th is None:
        th = prev_thesis

    conviction = pick.conviction if pick else None
    decision = _decide(
        available, levels is not None, tech.quality, conviction,
        tier=asset.tier, rr=levels.rr if levels else None,
    )
    rr_head = f" · Rasio {fmt_rr(levels.rr)}" if levels else ""
    lines = [header, f"<b>Keputusan: {decision}</b> · keyakinan {conviction or '-'}/10{rr_head}"]
    if not available:
        lines.append(NOT_AVAILABLE)
    if asset.tier in ("L3", "MICIN"):
        lines.append(
            "⚠️ Aset Lapis 3 / Micin: volatilitas tinggi & likuiditas tipis — "
            "jaga ketat SL, porsi kecil, butuh keyakinan ≥ 7/10 & R:R ≥ 1:2,5."
        )
    wk_txt = f" · Mingguan {summary['tren_mingguan']}" if summary.get("tren_mingguan") else ""
    ov_txt = " · ⚠️ Overextended" if summary.get("overextended") else ""
    p52 = summary.get("posisi_52m_pct") or {}
    lines += ["", f"<b>Dasar setup</b>: {esc(basis.basis_text(setup_basis))}",
              f"<b>Teknikal</b> ({STYLE_NAME[tech.style]}, {tech.quality}/10{wk_txt}{ov_txt}): {esc(tech.notes)}",
              f"• RSI {summary['rsi14']} · RVOL {summary['rasio_volume']} · 5h {summary['chg_5h_pct']}% · "
              f"52m: {p52.get('dari_puncak_pct', 0)}% dr puncak / +{p52.get('dari_dasar_pct', 0)}% dr dasar"]
    if asset.market != "CRYPTO":
        if fund:
            lines.append(f"<b>Fundamental</b> ({fund.score}/10): {esc(fund.notes)}")
            p_parts = [f"{name}: {esc(fund.personas[k])}"
                       for k, name in (("buffett", "Buffett"), ("graham", "Graham"), ("lynch", "Lynch"))
                       if fund.personas.get(k)]
            if p_parts:
                lines.append("• " + " · ".join(p_parts))
        elif not basis.needs_fundamental(asset.market, tech.style, setup_basis):
            lines.append("<b>Fundamental</b>: tidak dinilai (setup tidak bergantung fundamental)")
        else:
            lines.append("<b>Fundamental</b>: data tidak tersedia")
    elif tok:
        lines += _tokenomics_lines(tok)
    elif not basis.needs_tokenomics(asset.market, tech.style):
        lines.append("<b>Tokenomics</b>: tidak dinilai untuk gaya harian")
    else:
        lines.append("<b>Tokenomics & whitepaper</b>: data tidak tersedia saat ini")
    lines += hl
    lines += wl
    lines += ["", f"<b>Makro</b> ({esc(mv.stance)}): {esc(mv.notes)}",
              f"🐂 <b>Bull:</b> {esc(bull_arg)}", f"🐻 <b>Bear:</b> {esc(bear_arg)}"]
    lines += _intel_sections(intel, cats)
    lines += [""] + _thesis_lines(th, saved)
    if pick:
        lines.append(f"<b>CIO:</b> {esc(pick.thesis)}")
        if pick.reasons:
            lines.append("• Alasan: " + esc("; ".join(f"{r.kind.replace('_', ' ')} ({r.ref})" if r.ref else r.kind
                                                      for r in pick.reasons[:3])))
    wait_zone = None
    if levels:
        lines += _levels_lines(asset, levels, conviction or 5, snap.get("fx_to_idr"))
    else:
        lines += ["", "Tidak ada level beli: rasio untung:rugi di bawah syarat minimum "
                      f"({min_rr_text(load_rules())}) untuk gaya ini."]
        wait_zone = suggest_wait_zone(df, asset.market, asset.tier, tech.style)
        if wait_zone is not None:
            ccy_w = asset.quote_ccy or config.QUOTE_CCY[asset.market]
            lines.append(
                f"📍 <b>Zona Tunggu Ideal:</b> {fmt_price(wait_zone.entry_low, ccy_w)}–"
                f"{fmt_price(wait_zone.entry_high, ccy_w)} · SL {fmt_price(wait_zone.sl, ccy_w)} · "
                f"TP1 {fmt_price(wait_zone.tp1, ccy_w)} · TP2 {fmt_price(wait_zone.tp2, ccy_w)} "
                f"({fmt_rr(wait_zone.rr)})"
            )
    _LAST_CHART_ARGS["data"] = (sym, asset.market, df, levels or wait_zone, tech.style, decision)
    if save_thesis and os.environ.get("SUPABASE_URL") and hasattr(db, "insert_check_history"):
        try:
            summary_row = dict(summary)
            if wait_zone is not None:
                summary_row["wait_zone"] = {
                    "entry_low": wait_zone.entry_low, "entry_high": wait_zone.entry_high,
                    "sl": wait_zone.sl, "tp1": wait_zone.tp1, "tp2": wait_zone.tp2, "rr": wait_zone.rr,
                }
            db.insert_check_history({
                "market": asset.market,
                "symbol": sym,
                "tier": asset.tier,
                "style": tech.style,
                "decision": decision,
                "conviction": conviction,
                "available": available,
                "quote_ccy": asset.quote_ccy or config.QUOTE_CCY[asset.market],
                "venues": list(asset.venues),
                "basis": list(setup_basis),
                "levels": ({
                    "entry_low": levels.entry_low, "entry_high": levels.entry_high,
                    "sl": levels.sl, "tp1": levels.tp1, "tp2": levels.tp2, "rr": levels.rr, "atr": levels.atr,
                } if levels else None),
                "summary": summary_row,
                "fund": fund.model_dump() if fund else None,
                "tokenomics": tok.model_dump(exclude={"data"}) if tok else None,
                "whale": ctx.get("whale"),
                "bull": bull_arg,
                "bear": bear_arg,
                "thesis": pick.thesis if pick else None,
                "sources": [_sources_line(asset, fund=bool(fund), tok=bool(tok), intel=bool(intel))],
            })
        except Exception as e:  # noqa: BLE001
            log.warning("Simpan check_history gagal: %s", type(e).__name__)
    lines.append(_sources_line(asset, fund=bool(fund), tok=bool(tok), intel=bool(intel)))
    return "\n".join(lines)


_LAST_CHECK_ASSET: tuple[str, str] | None = None
_LAST_CHART_ARGS: dict = {}


def _track_last_asset(text: str, symbol: str, market: str | None) -> tuple[str, str] | None:
    if f"/{symbol.upper()}" not in text and symbol.upper() not in text:
        return None
    for m, label in MARKET_NAME.items():
        if label in text:
            return (m, symbol.upper())
    return (market.upper(), symbol.upper()) if market else None


def _send_chart_if_configured() -> None:
    args = _LAST_CHART_ARGS.pop("data", None)
    if not args or not (os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")):
        return
    sym, market, df, levels, style, decision = args
    try:
        from hedge.report.chart import render_candlestick

        png = render_candlestick(sym, market, df, levels=levels, style=style)
        if png:
            cap = f"📊 <b>{esc(sym)}</b> ({MARKET_NAME.get(market, market)}) · {esc(decision)}"
            telegram.send_photo(png, cap)
    except Exception as e:  # noqa: BLE001
        log.info("Kirim chart /cek gagal: %s", type(e).__name__)


def run_check(symbol: str, market: str | None = None, *, dry_run: bool = False) -> str:
    _LAST_CHART_ARGS.pop("data", None)
    try:
        with budget.job("cek"):
            text = build_check(symbol, market, save_thesis=not dry_run)
    except budget.BudgetExhausted:
        text = QUOTA_TEXT
    if not dry_run:
        target = _track_last_asset(text, symbol, market)
        can_prom = "Keputusan: Layak beli" in text and "Zona masuk:" in text
        markup = (telegram.detail_buttons(target[0], target[1], can_promote=can_prom)
                  if target and ("Keputusan:" in text or "Teknikal" in text) else None)
        telegram.send(text, **({"reply_markup": markup} if markup else {}))
        _send_chart_if_configured()
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--market", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--mode", default="cek", help="cek | whale | berita | whitepaper | bandingkan")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    market = a.market.strip().upper() or None
    if market not in (None, "IDX", "US", "CRYPTO"):
        raise SystemExit(f"pasar tidak dikenal: {market}")
    mode = (a.mode or "cek").strip().lower()
    if mode == "cek":
        run = run_check
    else:
        from hedge.pipeline import tasks

        if mode not in tasks.MODES:
            raise SystemExit(f"mode tidak dikenal: {mode!r}")

        def run(symbol, market, *, dry_run=False):
            return tasks.run_task(mode, symbol, market, dry_run=dry_run)
    if a.dry_run:
        print(run(a.symbol, market, dry_run=True))
        return
    with runlog.guard("cek"):
        run(a.symbol, market)


if __name__ == "__main__":
    main()
