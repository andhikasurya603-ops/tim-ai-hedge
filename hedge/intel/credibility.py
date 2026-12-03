"""Skor kredibilitas rumor (deterministik, rumus tetap dari rencana Fase 2)."""
from __future__ import annotations

import pandas as pd

from hedge.analysis.indicators import atr, volume_ratio
from hedge.rules import Rules, load_rules

PRIOR_WEIGHT = 5


def source_rep(prior: float, hits: int, misses: int) -> float:
    return (prior * PRIOR_WEIGHT + hits) / (PRIOR_WEIGHT + hits + misses)


def credibility(source_rep: float, independent_sources: int, market_confirms: bool, official_followup: bool,
                rules: Rules | None = None) -> float:
    w = (rules or load_rules()).credibility_weights
    v = (w["source_rep"] * source_rep + w["independent_sources"] * min(max(independent_sources, 0), 5) / 5
         + w["market_confirms"] * (1 if market_confirms else 0)
         + w["official_followup"] * (1 if official_followup else 0))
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
