"""Pemindai: skor teknikal sederhana dan shortlist per pasar."""
from __future__ import annotations

from collections import Counter

import pandas as pd

from hedge.analysis.indicators import atr, ema, rsi, volume_ratio
from hedge.config import LIQUIDITY_MIN, Market
from hedge.models import Asset
from hedge.rules import Rules, load_rules

MAX_PER_MARKET = 10
BEAR_MAX_PER_MARKET = 5
MAX_PER_TIER = 4
OVEREXTENDED_ATR = 2.5


def _momentum(r: float) -> float:
    if 50 <= r <= 70:
        return 1.0
    if r < 50:
        return max(0.0, (r - 30) / 20)
    return max(0.0, (90 - r) / 20)


def market_regime(benchmark: pd.DataFrame | None) -> str:
    """Rezim pasar dari indeks acuan (IHSG/SPY/BTC): 'bull' jika close > EMA50, 'bear' jika di bawah, else 'netral'."""
    if benchmark is None or len(benchmark) < 50:
        return "netral"
    close = benchmark["close"].dropna()
    if len(close) < 50:
        return "netral"
    c = float(close.iloc[-1])
    e50 = float(ema(close, 50).iloc[-1])
    return "bull" if c >= e50 else "bear"


def _overext_multiplier(df: pd.DataFrame, close_val: float, e20: float) -> float:
    """Penalti aset yang sudah terlalu jauh di atas EMA20 (> 2,5 ATR) supaya tidak mengejar pucuk."""
    a = atr(df)
    if not a or pd.isna(a) or a <= 0:
        return 1.0
    dist_atr = (close_val - e20) / a
    if dist_atr <= OVEREXTENDED_ATR:
        return 1.0
    return max(0.35, 1.0 - (dist_atr - OVEREXTENDED_ATR) * 0.25)


def _rs_multiplier(df: pd.DataFrame, benchmark: pd.DataFrame | None) -> float:
    """Kekuatan relatif 20 hari dibanding indeks acuan (0,85–1,15)."""
    if benchmark is None or len(df) < 21 or len(benchmark) < 21:
        return 1.0
    a_close = df["close"].dropna()
    b_close = benchmark["close"].dropna()
    if len(a_close) < 21 or len(b_close) < 21:
        return 1.0
    b0 = float(b_close.iloc[-21])
    a0 = float(a_close.iloc[-21])
    if a0 <= 0 or b0 <= 0:
        return 1.0
    rel = (float(a_close.iloc[-1]) / a0 - 1.0) - (float(b_close.iloc[-1]) / b0 - 1.0)
    return max(0.85, min(1.15, 1.0 + rel * 1.5))


def score(df: pd.DataFrame, market: Market, rules: Rules | None = None, *,
          benchmark: pd.DataFrame | None = None) -> float | None:
    """Skor 0–1 (rata-rata berbobot tren, momentum, volume, breakout + penalti overextended & kekuatan relatif).
    None kalau tidak likuid."""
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
    base = sum(w[k] * v for k, v in parts.items()) / sum(w[k] for k in parts)
    adjusted = base * _overext_multiplier(df, c, e20) * _rs_multiplier(df, benchmark)
    return max(0.0, min(1.0, adjusted))


def shortlist(assets: list[Asset], frames: dict[tuple[str, str], pd.DataFrame],
              open_keys: set[tuple[str, str]], *,
              benchmarks: dict[str, pd.DataFrame] | None = None) -> list[tuple[Asset, float]]:
    """Maks 10 per pasar (5 saat rezim bear), maks 4 per tier, tanpa aset yang rekomendasinya masih menunggu/aktif."""
    benches = benchmarks or {}
    regimes = {m: market_regime(df) for m, df in benches.items()}
    scored: list[tuple[Asset, float]] = []
    for a in assets:
        if a.key in open_keys or a.key not in frames:
            continue
        df = frames[a.key]
        if regimes.get(a.market) == "bear" and len(df) >= 20:
            c = float(df["close"].iloc[-1])
            if c <= float(ema(df["close"], 20).iloc[-1]):
                continue
        s = score(df, a.market, benchmark=benches.get(a.market))
        if s is not None:
            scored.append((a, s))
    scored.sort(key=lambda x: x[1], reverse=True)
    out: list[tuple[Asset, float]] = []
    per_market: Counter = Counter()
    per_tier: Counter = Counter()
    for a, s in scored:
        cap = BEAR_MAX_PER_MARKET if regimes.get(a.market) == "bear" else MAX_PER_MARKET
        if per_market[a.market] >= cap or per_tier[(a.market, a.tier)] >= MAX_PER_TIER:
            continue
        per_market[a.market] += 1
        per_tier[(a.market, a.tier)] += 1
        out.append((a, s))
    return out
