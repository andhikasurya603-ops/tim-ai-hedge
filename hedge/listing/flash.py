"""Rapat kilat: koin yang baru bisa dibeli (atau aset dengan kabar resmi penting) → rekomendasi gaya harian.

Alur: cek kesehatan (crypto) → level dari candle harian (≥ 60 hari) atau 1 jam (≥ 48 candle) →
teknikal → bull/bear → CIO (maks 4 panggilan AI, anggaran `intel`) → porsi + batas micin → simpan → "⚡".
Angka harga, SL, TP, rasio, dan porsi dihitung kode, tidak pernah oleh AI.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from hedge import config
from hedge.agents import budget, roles
from hedge.agents.llm import LLMUnavailable
from hedge.audit import attribution
from hedge.data import listings, prices
from hedge.intel.normalize import IntelItem
from hedge.models import Asset, Pick
from hedge.notify import telegram
from hedge.report.format import esc, fmt_min_rr, format_pick
from hedge.risk import health
from hedge.risk.levels import INTRADAY_MIN_CANDLES, compute_levels, compute_levels_intraday
from hedge.risk.sizing import apply_micin_cap, size_position
from hedge.rules import load_rules
from hedge.store import db

log = logging.getLogger(__name__)

DAILY_MIN_DAYS = 60
EXCHANGE_URL = {"Tokocrypto": "https://www.tokocrypto.com/id/markets", "Pintu": "https://pintu.co.id/market",
                "Triv": "https://triv.co.id/id/markets", "FLOQ": "https://floq.co.id/pasar"}


def _asset(market: str, symbol: str) -> Asset | None:
    if market == "CRYPTO":
        venues = list(listings.crypto_listings().by_symbol.get(symbol) or [])
        if not venues:  # hanya koin yang sudah bisa dibeli di Tokocrypto/FLOQ/Triv/Pintu
            return None
        return Asset(symbol, "CRYPTO", "MICIN", venues=venues)  # rekomendasi kilat crypto selalu tier MICIN
    for a in db.load_assets(market):
        if a.symbol == symbol:
            return a
    return None


def _info(symbol: str, reason: str, text: str, dry_run: bool) -> str:
    msg = f"ℹ️ Rapat kilat <b>{esc(symbol)}</b> ({esc(reason)}): {text}"
    if not dry_run:
        telegram.send(msg)
    return msg


def _health_intel(asset: Asset, reason: str, h: health.Health, now: datetime) -> None:
    venue = asset.venues[0] if asset.venues else ""
    db.upsert_intel([IntelItem(
        kind="fakta_resmi", source="cek_kesehatan", source_market="CRYPTO",
        source_url=f"{EXCHANGE_URL.get(venue, 'https://www.coingecko.com/')}?kesehatan={asset.symbol}&tgl={now:%Y%m%d}",
        title=f"{asset.symbol}: {reason}; tidak lolos cek kesehatan koin", summary="; ".join(h.reasons),
        published_at=now, assets=[asset.key], importance="sedang", direction="negatif",
        data={"jenis": "cek_kesehatan", "ok": False, "alasan": h.reasons})])


def run_flash(market: str, symbol: str, reason: str, *, dry_run: bool = False,
              now: datetime | None = None) -> str | None:
    """Kembalikan teks yang dikirim (atau yang akan dikirim saat dry run); None kalau aset tidak memenuhi syarat."""
    now = now or datetime.now(timezone.utc)
    symbol = symbol.upper()
    asset = _asset(market, symbol)
    if asset is None:
        log.info("Rapat kilat dilewati: aset tidak tersedia di aplikasi/semesta")
        return None
    if (market, symbol) in db.open_keys():  # satu ide = satu rekomendasi terbuka (risiko tidak dobel)
        return _info(symbol, reason, "sudah punya rekomendasi terbuka; tidak dibuat rekomendasi baru.", dry_run)

    h: health.Health | None = None
    if market == "CRYPTO":
        h = health.check_health(symbol, now=now)
        if not dry_run:
            db.save_health(h.row(symbol, now))
        if not h.ok:
            if not dry_run:
                _health_intel(asset, reason, h, now)
            return _info(symbol, reason, "tidak lolos cek kesehatan (" + "; ".join(h.reasons) + "). Tidak direkomendasikan.",
                         dry_run)

    df = prices.fetch_daily(asset, days=400)
    if df is not None and len(df) >= DAILY_MIN_DAYS:
        levels, timeframe = compute_levels(df, market, asset.tier, "harian"), "harian"
    else:
        df = prices.fetch_hourly(asset, hours=168)
        n = 0 if df is None else len(df)
        if n < INTRADAY_MIN_CANDLES:
            return _info(symbol, reason, f"riwayat harga baru {n} candle 1 jam (perlu {INTRADAY_MIN_CANDLES} candle). "
                                         "Belum bisa direkomendasikan.", dry_run)
        levels, timeframe = compute_levels_intraday(df, market, asset.tier), "1 jam"
    if levels is None:
        return _info(symbol, reason, f"level harga tidak memenuhi rasio untung:rugi minimal "
                                     f"{fmt_min_rr(load_rules().min_rr(asset.tier))}. Tidak direkomendasikan.", dry_run)

    try:
        with budget.job("intel"):
            summary = {**roles.indicator_summary(asset, df), "timeframe_candle": timeframe, "pemicu": reason}
            if h is not None:
                summary["kesehatan"] = {"top10_pct": h.top10_pct, "unlock_30d_pct": h.unlock_30d_pct,
                                        "catatan": h.reasons}
            tech = roles.technical_views(market, [summary])
            v = tech[0] if tech else None
            if v is None or v.quality < roles.MIN_QUALITY:
                return _info(symbol, reason, "analis teknikal menilai setup belum layak. Tidak direkomendasikan.",
                             dry_run)
            item = {"symbol": symbol, "nama": asset.name, "lapis": asset.tier, "gaya": "harian",
                    "teknikal": {"kualitas": v.quality, "catatan": v.notes}, "rasio_untung_rugi": round(levels.rr, 2),
                    "pemicu": reason, "kesehatan": summary.get("kesehatan")}
            d = roles.debate(market, [item])
            bull, bear = (d[0].bull, d[0].bear) if d else ("-", "-")
            picks = roles.cio_decide(market, "normal", [{**item, "bull": bull, "bear": bear}])
    except (budget.BudgetExhausted, LLMUnavailable) as e:
        why = "kuota AI habis" if isinstance(e, budget.BudgetExhausted) else "AI tidak tersedia"
        return _info(symbol, reason, f"rapat tidak jalan ({why}).", dry_run)
    if not picks:
        return _info(symbol, reason, "CIO memutuskan tidak merekomendasikan.", dry_run)
    p = picks[0]

    capital = float(db.get_setting("capital") or config.SIM_START_CAPITAL)
    fx = prices._usd_idr_last() if asset.quote_ccy == "USD" else 1.0
    s = size_position(capital, market, asset.tier, p.conviction, levels.entry_mid, levels.sl, fx)
    if asset.tier == "MICIN":
        s = apply_micin_cap([s], [asset.tier], capital, float(db.micin_exposure("user") or 0.0))[0]
    src = [prices.price_source(asset), "Analisis: tim AI (Gemini/Groq)"]
    if h is not None:
        src.insert(1, "Cek kesehatan: GoPlus, CoinGecko, DexScreener")
    pick = Pick(asset=asset, style="harian", levels=levels, conviction=p.conviction, risk_pct=s.risk_pct,
                thesis=p.thesis, bull=bull, bear=bear, sources=src)
    from hedge.pipeline.morning import expires_at

    lines = [f"⚡ Rekomendasi kilat · {esc(reason)}", format_pick(pick, s)]
    if h is not None:
        lines += health.health_lines(h)
    lines.append("Berlaku 24 jam." if market == "CRYPTO" else "Berlaku sampai akhir sesi bursa.")
    text = "\n".join(lines)
    if dry_run:
        return text
    rec_id = db.insert_recommendation(pick, s, fx_at_entry=fx, expires_at=expires_at("harian", market, now),
                                      price_source=prices.price_source(asset))
    try:
        an = roles.Analyzed(asset=asset, style="harian", levels=levels, conviction=p.conviction, thesis=p.thesis,
                            bull=bull, bear=bear, tech=v, fund=None)
        db.insert_opinions(rec_id, attribution.opinions_for(an))
    except Exception as e:  # noqa: BLE001 — atribusi gagal tidak membatalkan rekomendasi
        log.warning("Atribusi agent rapat kilat gagal: %s", type(e).__name__)
    telegram.send(text)
    return text
