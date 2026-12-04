"""Derivatif crypto per koin dari Gate (gratis, tanpa kunci): funding, open interest, likuidasi, rasio long/short.

Binance, Bybit, dan OKX memblokir IP AS (runner GitHub), jadi Gate yang dipakai. Koin tanpa kontrak futures
USDT di Gate: `snapshot` mengembalikan None.
"""
from __future__ import annotations

from dataclasses import dataclass

from hedge.data import relay

GATE = "https://api.gateio.ws/api/v4/futures/usdt"
EIGHT_HOURS = 28_800
FUNDING_HOT_PCT = 0.03  # funding normal ±0,01% per 8 jam


@dataclass
class Derivs:
    funding_pct: float | None  # per 8 jam, persen
    oi_usd: float | None
    oi_chg_7d_pct: float | None
    long_liq_usd: float | None  # hari penuh terakhir (UTC)
    short_liq_usd: float | None
    long_short_ratio: float | None  # jumlah akun long : short


def snapshot(base: str) -> Derivs | None:
    contract = f"{base.upper()}_USDT"
    try:
        c = relay.get_json(f"{GATE}/contracts/{contract}", timeout=20)
    except Exception as e:  # noqa: BLE001
        if "CONTRACT_NOT_FOUND" in str(e) or "400" in str(e):
            return None
        raise
    interval = int(c.get("funding_interval") or EIGHT_HOURS)
    funding = round(float(c["funding_rate"]) * 100 * EIGHT_HOURS / interval, 6) if c.get("funding_rate") else None
    stats = relay.get_json(f"{GATE}/contract_stats", {"contract": contract, "interval": "1d", "limit": 8},
                           timeout=20) or []
    stats = sorted(stats, key=lambda s: s.get("time", 0))
    oi = float(stats[-1]["open_interest_usd"]) if stats else None
    first = float(stats[0]["open_interest_usd"]) if stats else 0.0
    chg = (oi / first - 1) * 100 if oi is not None and first > 0 and len(stats) >= 2 else None
    full = stats[-2] if len(stats) >= 2 else None  # entri terakhir = hari berjalan (belum penuh)
    return Derivs(
        funding_pct=funding,
        oi_usd=oi,
        oi_chg_7d_pct=chg,
        long_liq_usd=float(full["long_liq_usd"]) if full else None,
        short_liq_usd=float(full["short_liq_usd"]) if full else None,
        long_short_ratio=float(stats[-1]["lsr_account"]) if stats and stats[-1].get("lsr_account") else None,
    )


def lines(d: Derivs) -> list[str]:
    from hedge.report.format import fmt_big, fmt_num, fmt_signed_pct, _trim

    out = []
    if d.funding_pct is not None:
        line = f"Funding (Gate): {fmt_signed_pct(d.funding_pct, 4)} per 8 jam"
        if d.funding_pct >= FUNDING_HOT_PCT:
            line += " — terlalu panas"
        elif d.funding_pct < 0:
            line += " — banyak posisi short"
        out.append(line)
    if d.oi_usd is not None:
        line = f"Open interest: {fmt_big(d.oi_usd, prefix='US$')}"
        if d.oi_chg_7d_pct is not None:
            line += f", {fmt_signed_pct(d.oi_chg_7d_pct, 1)} dalam 7 hari"
        out.append(line)
    if d.long_liq_usd is not None and d.short_liq_usd is not None:
        out.append(f"Likuidasi kemarin: long {fmt_big(d.long_liq_usd, prefix='US$')} · "
                   f"short {fmt_big(d.short_liq_usd, prefix='US$')}")
    if d.long_short_ratio is not None:
        out.append(f"Rasio akun long:short {_trim(fmt_num(d.long_short_ratio, 2))}")
    return out


def as_dict(d: Derivs) -> dict:
    raw = {
        "funding_pct_per_8jam": d.funding_pct,
        "open_interest_usd": d.oi_usd,
        "open_interest_chg_7h_pct": round(d.oi_chg_7d_pct, 1) if d.oi_chg_7d_pct is not None else None,
        "likuidasi_long_usd_kemarin": d.long_liq_usd,
        "likuidasi_short_usd_kemarin": d.short_liq_usd,
        "rasio_akun_long_short": d.long_short_ratio,
    }
    return {k: v for k, v in raw.items() if v is not None}
