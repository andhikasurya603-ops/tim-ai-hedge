"""Pemindai: skor teknikal sederhana dan shortlist per pasar."""
from __future__ import annotations

from collections import Counter

import pandas as pd

from hedge.analysis.indicators import ema, rsi, volume_ratio
from hedge.config import LIQUIDITY_MIN, Market
from hedge.models import Asset
from hedge.rules import Rules, load_rules

MAX_PER_MARKET = 10
MAX_PER_TIER = 4


def _momentum(r: float) -> float:
    if 50 <= r <= 70:
        return 1.0
    if r < 50:
        return max(0.0, (r - 30) / 20)
    return max(0.0, (90 - r) / 20)


def score(df: pd.DataFrame, market: Market, rules: Rules | None = None) -> float | None:
    """Skor 0–1 (rata-rata berbobot tren, momentum, volume, breakout). None kalau tidak likuid."""
    if len(df) < 51:
        return None
    turnover = (df["close"] * df["volume"]).iloc[-20:].mean()
    if pd.isna(turnover) or turnover < LIQUIDITY_MIN[market]:
        return None
    close = df["close"]
    c = float(close.iloc[-1])
    e20, e50 = float(ema(close, 20).iloc[-1]), float(ema(close, 50).iloc[-1])
    trend = (int(c > e20) + int(e20 > e50)) / 2
    mom = _momentum(rsi(close))
    vol = min(volume_ratio(df), 3.0) / 3.0
    prior_high = float(df["high"].iloc[-21:-1].max())
    breakout = 1.0 if c >= prior_high else 0.0
    w = (rules or load_rules()).scanner_weights
    parts = {"trend": trend, "momentum": mom, "volume": vol, "breakout": breakout}
    return sum(w[k] * v for k, v in parts.items()) / sum(w[k] for k in parts)


def shortlist(assets: list[Asset], frames: dict[tuple[str, str], pd.DataFrame],
              open_keys: set[tuple[str, str]]) -> list[tuple[Asset, float]]:
    """Maks 10 per pasar, maks 4 per tier, tanpa aset yang rekomendasinya masih menunggu/aktif."""
    scored: list[tuple[Asset, float]] = []
    for a in assets:
        if a.key in open_keys or a.key not in frames:
            continue
        s = score(frames[a.key], a.market)
        if s is not None:
            scored.append((a, s))
    scored.sort(key=lambda x: x[1], reverse=True)
    out: list[tuple[Asset, float]] = []
    per_market: Counter = Counter()
    per_tier: Counter = Counter()
    for a, s in scored:
        if per_market[a.market] >= MAX_PER_MARKET or per_tier[(a.market, a.tier)] >= MAX_PER_TIER:
            continue
        per_market[a.market] += 1
        per_tier[(a.market, a.tier)] += 1
        out.append((a, s))
    return out
