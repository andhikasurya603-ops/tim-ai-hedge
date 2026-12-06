"""Dasar setup per kandidat, dihitung kode (Rp0) sebelum tim AI dipanggil.

Tiap setup dibedah dulu: apakah layak karena teknikal, fundamental, arus dana/volume, atau gabungan.
Tim AI hanya diberi dimensi yang relevan, jadi token lebih hemat dan analisis lebih fokus.

- harian (day trade): hanya teknikal + arus. Fundamental tidak relevan untuk horizon hitungan jam.
- swing: dimensi yang benar-benar menyala saja (minimal teknikal sebagai pemicu masuk).
- investasi: fundamental wajib dinilai (saham: metrik keuangan; crypto: tokenomics).
"""
from __future__ import annotations

from typing import Literal

Basis = Literal["teknikal", "fundamental", "arus"]
BASIS_NAME = {"teknikal": "teknikal", "fundamental": "fundamental", "arus": "arus dana & volume"}
ORDER: tuple[Basis, ...] = ("teknikal", "fundamental", "arus")

VOLUME_FLOW = 1.5  # rasio volume vs rata-rata 20 hari yang dianggap arus masuk berarti


def technical_ok(summary: dict) -> bool:
    """Tren searah (close > EMA20 > EMA50) atau breakout high 20 hari, tanpa overextended."""
    trend = bool(summary.get("close_di_atas_ema20")) and bool(summary.get("ema20_di_atas_ema50"))
    return (trend or bool(summary.get("breakout_high_20h"))) and not summary.get("overextended")


def _num(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def flow_direction(market: str, whale: dict | None) -> int:
    """+1 akumulasi, -1 distribusi, 0 netral/tidak ada data (dari data whale yang sudah dihitung kode)."""
    if not whale:
        return 0
    if market == "IDX":
        v = _num(whale.get("asing_net_5h", whale.get("asing_net_1h")))
    elif market == "US":
        v = _num((whale.get("form4_90h") or {}).get("bersih_usd"))
    else:
        if whale.get("smart_money_beli_7h"):
            return 1
        sig = " ".join(map(str, whale.get("sinyal_onchain_7h") or [])).lower()
        if "exchange" in sig or "tim memindahkan" in sig or "distribusi" in sig:
            return -1
        return 1 if sig else 0
    if v is None or v == 0:
        return 0
    return 1 if v > 0 else -1


def flow_ok(market: str, summary: dict, whale: dict | None) -> bool:
    return flow_direction(market, whale) > 0 or (_num(summary.get("rasio_volume")) or 0) >= VOLUME_FLOW


FINANCIAL_SECTORS = frozenset({"financial services", "financial", "banks", "insurance"})


def _is_financial(metrics: dict) -> bool:
    sec = str(metrics.get("sektor") or "").strip().lower()
    return sec in FINANCIAL_SECTORS or "bank" in sec or "financ" in sec


def fundamental_ok(metrics: dict | None) -> bool:
    """Saham sehat secara kasar: ROE ≥ 12% (bila ada), laba & FCF wajar, utang wajar (kecuali bank), valuasi sesuai growth."""
    if not metrics:
        return False
    roe, per = _num(metrics.get("roe")), _num(metrics.get("per"))
    growth, der = _num(metrics.get("pertumbuhan_laba")), _num(metrics.get("der"))
    fcf, net_inc = _num(metrics.get("arus_kas_bebas")), _num(metrics.get("laba_bersih"))
    is_fin = _is_financial(metrics)
    if roe is not None and roe < 0.12:
        return False
    if growth is not None and growth < -0.10:
        return False
    # Bank & lembaga keuangan wajar punya DER tinggi karena simpanan nasabah tercatat sebagai liabilitas.
    if not is_fin and der is not None and der > 200:
        return False
    if not is_fin and net_inc is not None and net_inc > 0 and fcf is not None and fcf < 0:
        return False
    if per is not None:
        max_per = 45.0 if (growth is not None and growth >= 0.25) else 30.0
        if not (0 < per <= max_per):
            return False
    piotroski = _num(metrics.get("piotroski_f"))
    if piotroski is not None and piotroski < 4:
        return False
    altman_z = _num(metrics.get("altman_z"))
    if not is_fin and altman_z is not None and altman_z < 1.2:
        return False
    return any(x is not None for x in (roe, per, growth, piotroski))


def classify(market: str, style: str, summary: dict, *, whale: dict | None = None,
             fund_metrics: dict | None = None) -> list[Basis]:
    """Dasar setup terurut. Kosong = tidak ada alasan kuat (kandidat sebaiknya dilewati)."""
    out: set[Basis] = set()
    if technical_ok(summary):
        out.add("teknikal")
    if flow_ok(market, summary, whale):
        out.add("arus")
    if style != "harian" and market != "CRYPTO" and fundamental_ok(fund_metrics):
        out.add("fundamental")
    if style == "investasi":
        out.add("fundamental")  # wajib dinilai, walau metrik belum meyakinkan
    return [b for b in ORDER if b in out]


def needs_fundamental(market: str, style: str, basis: list[str]) -> bool:
    return market != "CRYPTO" and style != "harian" and "fundamental" in basis


def needs_tokenomics(market: str, style: str) -> bool:
    """Crypto: tokenomics (unlock, suplai) penting untuk swing/investasi; tidak untuk day trade."""
    return market == "CRYPTO" and style != "harian"


def basis_text(basis: list[str]) -> str:
    return " + ".join(BASIS_NAME[b] for b in basis) if basis else "-"
