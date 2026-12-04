"""Suasana pasar crypto untuk rapat pagi: Fear & Greed, funding rate BTC, dan pasokan stablecoin.

Semua sumber gratis tanpa kunci. Tiap sumber gagal sendiri-sendiri (fail-soft); nama sumber yang gagal
dikumpulkan di `failures` supaya laporan pagi bisa menyebutnya.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from hedge.data import relay

log = logging.getLogger(__name__)

FNG_URL = "https://api.alternative.me/fng/"
FUNDING_URL = "https://api.gateio.ws/api/v4/futures/usdt/funding_rate"
STABLES_URL = "https://stablecoins.llama.fi/stablecoincharts/all"

SRC_FNG = "Fear & Greed (alternative.me)"
SRC_FUNDING = "Funding rate BTC (Gate)"
SRC_STABLES = "Pasokan stablecoin (DefiLlama)"

FNG_LABEL = {
    "extreme fear": "sangat takut",
    "fear": "takut",
    "neutral": "netral",
    "greed": "serakah",
    "extreme greed": "sangat serakah",
}
DAY = 86400


@dataclass
class CryptoMood:
    fng: int | None
    fng_label: str | None
    fng_week_ago: int | None
    funding_pct: float | None  # funding BTC per 8 jam, dalam persen
    stable_usd: float | None  # total pasokan stablecoin berpatok USD
    stable_chg_7d_pct: float | None
    failures: list[str] = field(default_factory=list)


def _fng() -> tuple[int, str, int | None]:
    data = relay.get_json(FNG_URL, {"limit": 8})["data"]
    now = data[0]
    label = FNG_LABEL.get(str(now["value_classification"]).strip().lower(), str(now["value_classification"]))
    week = int(data[7]["value"]) if len(data) >= 8 else None
    return int(now["value"]), label, week


def _funding() -> float:
    rows = relay.get_json(FUNDING_URL, {"contract": "BTC_USDT", "limit": 1})
    return round(float(rows[0]["r"]) * 100, 6)


def _stables() -> tuple[float, float | None]:
    rows = relay.get_json(STABLES_URL)
    pts = sorted((int(r["date"]), float(r["totalCirculatingUSD"]["peggedUSD"])) for r in rows)
    last_t, last_v = pts[-1]
    before = [v for t, v in pts if t <= last_t - 7 * DAY]
    chg = (last_v / before[-1] - 1) * 100 if before and before[-1] > 0 else None
    return last_v, chg


def snapshot() -> CryptoMood:
    m = CryptoMood(None, None, None, None, None, None)
    try:
        m.fng, m.fng_label, m.fng_week_ago = _fng()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", SRC_FNG, type(e).__name__)
        m.failures.append(SRC_FNG)
    try:
        m.funding_pct = _funding()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", SRC_FUNDING, type(e).__name__)
        m.failures.append(SRC_FUNDING)
    try:
        m.stable_usd, m.stable_chg_7d_pct = _stables()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", SRC_STABLES, type(e).__name__)
        m.failures.append(SRC_STABLES)
    return m


def as_dict(m: CryptoMood | None) -> dict | None:
    """Ringkasan untuk agent Makro; kunci tanpa nilai tidak dikirim."""
    if m is None:
        return None
    d = {
        "fear_greed": m.fng,
        "fear_greed_label": m.fng_label,
        "fear_greed_7h_lalu": m.fng_week_ago,
        "funding_btc_pct_per_8jam": m.funding_pct,
        "stablecoin_usd": m.stable_usd,
        "stablecoin_chg_7h_pct": round(m.stable_chg_7d_pct, 2) if m.stable_chg_7d_pct is not None else None,
    }
    return {k: v for k, v in d.items() if v is not None}
