"""Skor kredibilitas rumor (deterministik, rumus tetap dari rencana Fase 2)."""
from __future__ import annotations

import pandas as pd

from hedge.analysis.indicators import atr, volume_ratio

PRIOR_WEIGHT = 5


def source_rep(prior: float, hits: int, misses: int) -> float:
    return (prior * PRIOR_WEIGHT + hits) / (PRIOR_WEIGHT + hits + misses)


def credibility(source_rep: float, independent_sources: int, market_confirms: bool, official_followup: bool) -> float:
    v = (0.35 * source_rep + 0.25 * min(max(independent_sources, 0), 5) / 5
         + 0.25 * (1 if market_confirms else 0) + 0.15 * (1 if official_followup else 0))
    return round(min(1.0, max(0.0, v)), 4)


def market_confirms(df: pd.DataFrame | None, direction: str | None) -> bool:
    """Volume hari itu ≥ 2× rata-rata 20 hari, atau harga bergerak ≥ 2 ATR searah isi rumor."""
    if df is None or len(df) < 16:
        return False
    try:
        if volume_ratio(df, 20) >= 2.0:
            return True
        prior_atr = atr(df.iloc[:-1], 14)
        move = float(df["close"].iloc[-1] - df["close"].iloc[-2])
    except (ValueError, KeyError, IndexError, ZeroDivisionError):
        return False
    if not prior_atr or pd.isna(prior_atr) or direction not in ("positif", "negatif"):
        return False
    return move >= 2 * prior_atr if direction == "positif" else move <= -2 * prior_atr
