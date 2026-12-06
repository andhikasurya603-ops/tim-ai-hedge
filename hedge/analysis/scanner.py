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


def hmm_regime(benchmark: pd.DataFrame | None) -> str:
    """Deteksi rezim 3-state ('bull_tenang', 'sideways_choppy', 'bear_volatil') via `hmmlearn` GaussianHMM."""
    if benchmark is None or len(benchmark) < 90:
        return "netral"
    close = benchmark["close"].dropna()
    if len(close) < 90:
        return "netral"
    rets = close.pct_change().dropna()
    vol5 = rets.rolling(5).std().dropna()
    joined = pd.concat([rets.rename("r"), vol5.rename("v")], axis=1).dropna()
    if len(joined) < 60 or float(joined["r"].std()) <= 1e-12 or float(joined["v"].std()) <= 1e-12:
        return "netral"
    try:
        import numpy as np
        from hmmlearn.hmm import GaussianHMM

        X = joined.to_numpy(dtype=float)
        model = GaussianHMM(n_components=3, covariance_type="diag", n_iter=80, random_state=42)
        model.fit(X)
        states = model.predict(X)
        cur_state = int(states[-1])
        # Urutkan state berdasarkan skor (mean_return - 0.5 * mean_vol)
        scores = {
            s: float(X[states == s, 0].mean() - 0.5 * X[states == s, 1].mean())
            for s in range(3)
            if (states == s).any()
        }
        ordered = sorted(scores, key=scores.get)  # terburuk -> terbaik
        if len(ordered) < 2:
            return "netral"
        if cur_state == ordered[-1]:
            return "bull_tenang"
        if cur_state == ordered[0]:
            return "bear_volatil"
        return "sideways_choppy"
    except Exception:  # noqa: BLE001
        return "netral"


def market_breadth(frames: dict[tuple[str, str], pd.DataFrame], market: Market | None = None) -> dict[str, float]:
    """Hitung % aset di atas EMA20, % di atas EMA50, dan % naik harian dari `frames` di memori (0 request API)."""
    n_20 = above_20 = 0
    n_50 = above_50 = 0
    n_adv = adv = 0
    for (m, _), df in frames.items():
        if market and m != market:
            continue
        if df is None or df.empty:
            continue
        c = df["close"].dropna()
        if len(c) >= 2:
            n_adv += 1
            if float(c.iloc[-1]) > float(c.iloc[-2]):
                adv += 1
        if len(c) >= 20:
            n_20 += 1
            if float(c.iloc[-1]) > float(ema(c, 20).iloc[-1]):
                above_20 += 1
        if len(c) >= 50:
            n_50 += 1
            if float(c.iloc[-1]) > float(ema(c, 50).iloc[-1]):
                above_50 += 1
    return {
        "n": float(n_20),
        "di_atas_ema20_pct": round(above_20 / n_20 * 100, 1) if n_20 else 0.0,
        "di_atas_ema50_pct": round(above_50 / n_50 * 100, 1) if n_50 else 0.0,
        "naik_harian_pct": round(adv / n_adv * 100, 1) if n_adv else 0.0,
    }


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
