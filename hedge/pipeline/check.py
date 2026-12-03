"""/cek: analisis lengkap satu aset dari semua aspek yang aktif. Hasil TIDAK disimpan sebagai rekomendasi.

Jalankan: python -m hedge.pipeline.check --symbol BBCA [--market IDX|US|CRYPTO] [--dry-run]
"""
from __future__ import annotations

import argparse
import csv
import logging
import os

from hedge import config, runlog
from hedge.agents import roles
from hedge.agents import budget
from hedge.agents.llm import LLMUnavailable
from hedge.analysis import fundamentals, macro
from hedge.data import listings, prices, universe
from hedge.data.universe import IDX_MANUAL, IDX_VENUES, classify_tier
from hedge.models import Asset
from hedge.notify import telegram
from hedge.report.format import MARKET_NAME, STYLE_NAME, TIER_NAME, esc, fmt_idr, fmt_price, fmt_rr, fmt_units
from hedge.risk.levels import compute_levels
from hedge.risk.sizing import size_position
from hedge.store import db

log = logging.getLogger(__name__)

PHASE_NOTE = "Aspek berita, rumor, whale on-chain, tesis, dan whitepaper aktif mulai Fase 2–3."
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
            log.warning("Lookup DB gagal: %s", e)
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
            log.warning("Screener Nasdaq gagal: %s", e)
            row = {"mcap": None, "name": ""}
        if row is not None:
            out.append(Asset(symbol=symbol, market="US", tier=classify_tier("US", row.get("mcap"), symbol),
                             name=row.get("name") or "", venues=["Ajaib"], mcap=row.get("mcap")))
    venues = sorted({r["exchange"] for r in _csv_rows(listings.CRYPTO_MANUAL) if r["symbol"].upper() == symbol})
    if venues:
        out.append(Asset(symbol=symbol, market="CRYPTO", tier=classify_tier("CRYPTO", None, symbol), venues=venues))
    return out


def _decide(available: bool, has_levels: bool, quality: int, conviction: int | None) -> str:
    if available and has_levels and quality >= roles.MIN_QUALITY and (conviction or 0) >= config.MIN_CONVICTION:
        return "Layak beli"
    if quality >= roles.MIN_QUALITY or (conviction or 0) >= config.MIN_CONVICTION:
        return "Tunggu"
    return "Hindari"


def build_check(symbol: str, market: str | None = None) -> str:
    sym = symbol.strip().upper()
    if sym.endswith(".JK"):
        sym, market = sym[:-3], "IDX"
    found = lookup(sym)
    if market:
        found = [a for a in found if a.market == market] or [
            Asset(symbol=sym, market=market, tier=classify_tier(market, None, sym), venues=[])]
    if len({a.market for a in found}) > 1:
        ms = sorted({a.market for a in found}, key=["IDX", "US", "CRYPTO"].index)
        return (f"{esc(sym)} yang mana: {' atau '.join(MARKET_LABEL[m] for m in ms)}? "
                f"Ulangi dengan <code>/cek {esc(sym)} {MARKET_ARG[ms[-1]]}</code>.")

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

    available = bool(asset.venues)
    header = (f"<b>🔎 /cek {esc(sym)}</b> · {MARKET_NAME[asset.market]} · {TIER_NAME[asset.tier]}"
              f" · beli di: {esc(', '.join(asset.venues) or 'tidak ada di aplikasimu')}")
    summary = roles.indicator_summary(asset, df)
    try:
        snap = macro.snapshot()
        mv = roles.macro_view(snap)
        tech_list = roles.technical_views(asset.market, [summary])
        if not tech_list:
            raise LLMUnavailable("agent teknikal tidak memberi penilaian")
        tech = tech_list[0]
        levels = compute_levels(df, asset.market, asset.tier, tech.style)
        fund = None
        if asset.market != "CRYPTO":
            fl = roles.fundamental_views(asset.market, [{"symbol": sym, "metrik": fundamentals.metrics(sym, asset.market)}])
            fund = fl[0] if fl else None
        item = {"symbol": sym, "nama": asset.name, "lapis": asset.tier, "gaya": tech.style,
                "teknikal": {"kualitas": tech.quality, "catatan": tech.notes}, "makro": mv.notes,
                "rasio_untung_rugi": round(levels.rr, 2) if levels else "tidak memenuhi syarat"}
        if fund:
            item["fundamental"] = fund.model_dump()
        deb = (roles.debate(asset.market, [item]) or [roles.Debate(symbol=sym, bull="-", bear="-")])[0]
        picks = roles.cio_decide(asset.market, mv.stance, [{**item, "bull": deb.bull, "bear": deb.bear}])
    except LLMUnavailable as e:
        return "\n".join([header, "", f"Analisis AI tidak tersedia saat ini: {esc(e)}",
                          f"RSI {summary['rsi14']} · rasio volume {summary['rasio_volume']}"])

    pick = picks[0] if picks else None
    conviction = pick.conviction if pick else None
    decision = _decide(available, levels is not None, tech.quality, conviction)
    lines = [header, f"<b>Keputusan: {decision}</b> · keyakinan {conviction or '-'}/10"]
    if not available:
        lines.append(NOT_AVAILABLE)
    lines += ["", f"<b>Teknikal</b> (gaya {STYLE_NAME[tech.style]}, kualitas {tech.quality}/10): {esc(tech.notes)}",
              f"RSI {summary['rsi14']} · rasio volume {summary['rasio_volume']} · "
              f"perubahan 5 hari {summary['chg_5h_pct']}%"]
    if asset.market != "CRYPTO":
        if fund:
            lines.append(f"<b>Fundamental</b> (skor {fund.score}/10): {esc(fund.notes)}")
            for key, name in (("buffett", "Buffett"), ("graham", "Graham"), ("lynch", "Lynch")):
                if fund.personas.get(key):
                    lines.append(f"• {name}: {esc(fund.personas[key])}")
        else:
            lines.append("<b>Fundamental</b>: data tidak tersedia")
    lines += [f"<b>Makro</b>: sikap {esc(mv.stance)}: {esc(mv.notes)}",
              f"🐂 Bull: {esc(deb.bull)}", f"🐻 Bear: {esc(deb.bear)}"]
    if levels:
        ccy = asset.quote_ccy or "IDR"
        fx = float(snap.get("fx_to_idr") or 0) if ccy == "USD" else 1.0
        lines += ["", f"Zona masuk: {fmt_price(levels.entry_low, ccy)}–{fmt_price(levels.entry_high, ccy)}",
                  f"TP1: {fmt_price(levels.tp1, ccy)} · TP2: {fmt_price(levels.tp2, ccy)} · "
                  f"SL: {fmt_price(levels.sl, ccy)} · Rasio {fmt_rr(levels.rr)}"]
        if fx > 0:
            s = size_position(capital(), asset.market, asset.tier, conviction or 5, levels.entry_mid, levels.sl, fx)
            lines.append(f"Porsi untuk modalmu: {fmt_units(s, asset.market)} ≈ {fmt_idr(s.value)}")
    else:
        lines += ["", "Tidak ada level beli: rasio untung:rugi di bawah syarat minimum "
                      "(1:2, micin 1:3) untuk gaya ini."]
    if pick:
        lines.append(f"Tesis: {esc(pick.thesis)}")
    src = [prices.price_source(asset), "Makro: Yahoo Finance & CoinGecko", "Analisis: tim AI (Gemini/Groq)"]
    if fund:
        src.insert(1, "Fundamental: Yahoo Finance")
    lines += [f"Sumber: {esc('; '.join(src))}", "", f"<i>{PHASE_NOTE}</i>"]
    return "\n".join(lines)


QUOTA_TEXT = "Kuota analisis hari ini habis. Coba lagi besok (kuota reset pukul 00.00 WIB)."


def run_check(symbol: str, market: str | None = None, *, dry_run: bool = False) -> str:
    try:
        with budget.job("cek"):
            text = build_check(symbol, market)
    except budget.BudgetExhausted:
        text = QUOTA_TEXT
    if not dry_run:
        telegram.send(text)
    return text


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--market", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    market = a.market.strip().upper() or None
    if market not in (None, "IDX", "US", "CRYPTO"):
        raise SystemExit(f"pasar tidak dikenal: {market}")
    if a.dry_run:
        print(run_check(a.symbol, market, dry_run=True))
        return
    with runlog.guard("cek"):
        run_check(a.symbol, market)


if __name__ == "__main__":
    main()
