"""Screener multi-strategi (kode murni, Rp0) dengan profil terpisah untuk IDX, US, dan CRYPTO."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import pandas as pd

from hedge.analysis import basis, fundamentals, indicators, scanner
from hedge.config import (
    CRYPTO_MICIN_LIQUIDITY_MIN, L3_LIQUIDITY_MIN, L3_MIN_RR, LIQUIDITY_MIN, TIER_RANK, Market, Style,
)
from hedge.models import Asset, Levels
from hedge.risk.levels import compute_levels
from hedge.rules import Rules, load_rules

Strategy = Literal["harian", "pullback", "breakout", "investasi", "swing"]
CoreStrategy = Literal["harian", "pullback", "breakout", "investasi"]

STRATEGY_STYLE: dict[CoreStrategy, Style] = {
    "harian": "harian",
    "pullback": "swing",
    "breakout": "swing",
    "investasi": "investasi",
}

STRATEGY_LABEL: dict[str, str] = {
    "harian": "Harian (Momentum)",
    "pullback": "Swing Pullback & Sweep",
    "breakout": "Swing Breakout & Squeeze",
    "swing": "Swing (Pullback + Breakout)",
    "investasi": "Investasi (Tren + Fundamental)",
    "micin": "Micin (Likuid)",
}

# Profil terpisah per pasar: saham Indo, saham US, dan Crypto punya dinamika volatilitas & volume berbeda.
MARKET_PROFILES: dict[str, dict[str, Any]] = {
    "IDX": {
        "vol_breakout": 1.5,
        "vol_harian": 1.8,
        "rsi_pullback": (38.0, 58.0),
        "min_clv_harian": 0.65,
        "min_clv_breakout": 0.60,
        "min_adx": 18.0,
        "use_ema200": True,
        "allow_yesterday_ara": True,
    },
    "US": {
        "vol_breakout": 1.5,
        "vol_harian": 1.8,
        "rsi_pullback": (38.0, 58.0),
        "min_clv_harian": 0.65,
        "min_clv_breakout": 0.65,
        "min_adx": 18.0,
        "use_ema200": True,
        "allow_yesterday_ara": False,
    },
    "CRYPTO": {
        "vol_breakout": 2.0,
        "vol_harian": 2.0,
        "rsi_pullback": (42.0, 62.0),
        "min_clv_harian": 0.65,
        "min_clv_breakout": 0.65,
        "min_adx": 18.0,
        "use_ema200": False,
        "allow_yesterday_ara": False,
    },
}

INVESTASI_FUND_PRELIMIT = 25


@dataclass(frozen=True)
class ScreenCandidate:
    asset: Asset
    strategy: CoreStrategy
    style: Style
    score: float
    levels: Levels
    metrics: dict[str, Any] = field(default_factory=dict)
    fund: dict[str, Any] | None = None


def _weekly_trend(df: pd.DataFrame) -> str | None:
    close = df["close"].dropna()
    if len(close) < 40:
        return None
    wk = close.resample("W").last().dropna() if isinstance(close.index, pd.DatetimeIndex) else close.iloc[::5]
    if len(wk) < 12:
        return None
    fast_n, slow_n = (20, 50) if len(wk) >= 50 else (10, 20)
    c = float(wk.iloc[-1])
    ef, es = float(indicators.ema(wk, fast_n).iloc[-1]), float(indicators.ema(wk, slow_n).iloc[-1])
    if c > ef > es:
        return "naik"
    if c < ef < es:
        return "turun"
    return "datar"


def _snap(df: pd.DataFrame, market: Market, benchmark: pd.DataFrame | None = None, *,
          tier: str | None = None) -> dict[str, Any] | None:
    if len(df) < 51:
        return None
    if market == "CRYPTO" and tier == "MICIN":
        min_liq = CRYPTO_MICIN_LIQUIDITY_MIN
    elif tier == "L3" and market in L3_LIQUIDITY_MIN:
        min_liq = L3_LIQUIDITY_MIN[market]
    else:
        min_liq = LIQUIDITY_MIN[market]
    turnover = (df["close"] * df["volume"]).iloc[-20:].mean()
    if pd.isna(turnover) or turnover < min_liq:
        return None
    close = df["close"]
    c = float(close.iloc[-1])
    e20 = float(indicators.ema(close, 20).iloc[-1])
    e50 = float(indicators.ema(close, 50).iloc[-1])
    e200 = float(indicators.ema(close, 200).iloc[-1]) if len(close) >= 200 else None
    a = indicators.atr(df)
    if not a or pd.isna(a) or a <= 0:
        return None
    vwap20 = float(indicators.rolling_vwap(df, 20).iloc[-1])
    dist_ema20_atr = (c - e20) / a
    dist_vwap_atr = (c - vwap20) / a
    vol_r = indicators.volume_ratio(df)
    vol_3d = float(df["volume"].iloc[-4:-1].mean()) if len(df) >= 5 else float(df["volume"].iloc[-1])
    vol_20d = float(df["volume"].iloc[-21:-1].mean()) if len(df) >= 22 else float(df["volume"].mean())
    quiet_pullback_vol = vol_20d > 0 and vol_3d <= vol_20d * 0.95
    prior_high_20 = float(df["high"].iloc[-21:-1].max())
    rs_20d_pct = None
    if benchmark is not None and len(close) >= 21 and len(benchmark) >= 21:
        bc = benchmark["close"].dropna()
        if len(bc) >= 21 and float(close.iloc[-21]) > 0 and float(bc.iloc[-21]) > 0:
            rs_20d_pct = round(((c / float(close.iloc[-21]) - 1) - (float(bc.iloc[-1]) / float(bc.iloc[-21]) - 1)) * 100, 2)
    return {
        "close": c,
        "e20": e20,
        "e50": e50,
        "e200": e200,
        "atr": float(a),
        "atr_pct": round(a / c * 100, 2) if c else 0.0,
        "vwap20": vwap20,
        "dist_ema20_atr": round(dist_ema20_atr, 2),
        "dist_vwap_atr": round(dist_vwap_atr, 2),
        "overextended": dist_ema20_atr > scanner.OVEREXTENDED_ATR,
        "rsi14": round(indicators.rsi(close), 1),
        "adx14": round(indicators.adx(df), 1),
        "clv": round(indicators.clv(df), 2),
        "cmf20": round(indicators.cmf(df, 20), 3),
        "vol_ratio": round(vol_r, 2),
        "quiet_pullback_vol": quiet_pullback_vol,
        "atr_contraction": round(indicators.atr_contraction(df), 2),
        "higher_low": indicators.higher_low(df, 10),
        "liquidity_sweep": indicators.liquidity_sweep(df, 10),
        "breakout_20h": c >= prior_high_20,
        "weekly": _weekly_trend(df),
        "rs_20d_pct": rs_20d_pct,
        "rs_new_high": indicators.rs_new_high(df, benchmark, 60),
    }


def _eval_harian(s: dict[str, Any], prof: dict[str, Any]) -> float | None:
    if s["close"] <= s["e20"]:
        return None
    if s["clv"] < prof["min_clv_harian"]:
        return None
    if not (s["vol_ratio"] >= prof["vol_harian"] or (s["breakout_20h"] and s["vol_ratio"] >= 1.3)):
        return None
    # Untuk saham IDX yang kemarinnya ARA, tetap diizinkan masuk radar harian selama volume & penutupan kuat.
    if not prof["allow_yesterday_ara"] and s["overextended"]:
        return None
    trend_pts = 0.25 if s["e20"] > s["e50"] else 0.12
    vol_pts = min(s["vol_ratio"] / 3.0, 1.0) * 0.30
    clv_pts = s["clv"] * 0.25
    adx_pts = min(s["adx14"] / 35.0, 1.0) * 0.10
    brk_pts = 0.10 if s["breakout_20h"] else 0.0
    return round(min(1.0, trend_pts + vol_pts + clv_pts + adx_pts + brk_pts), 4)


def _eval_pullback(s: dict[str, Any], prof: dict[str, Any]) -> float | None:
    if s["overextended"]:
        return None
    if s["close"] <= s["e50"]:
        return None
    if prof["use_ema200"] and s["e200"] is not None and s["close"] <= s["e200"]:
        return None
    if s["weekly"] == "turun":
        return None
    lo_rsi, hi_rsi = prof["rsi_pullback"]
    sweep = bool(s["liquidity_sweep"])
    if not sweep and not (lo_rsi <= s["rsi14"] <= hi_rsi):
        return None
    if sweep and s["rsi14"] > hi_rsi + 7:
        return None
    near_value = (-1.2 <= s["dist_ema20_atr"] <= 1.0) or (-1.2 <= s["dist_vwap_atr"] <= 1.0)
    if not (near_value or sweep):
        return None
    if s["clv"] < 0.45:
        return None
    pts = 0.25  # tren sehat
    if s["higher_low"]:
        pts += 0.15
    if sweep:
        pts += 0.20
    elif s["quiet_pullback_vol"]:
        pts += 0.12
    if s["cmf20"] > 0:
        pts += min(0.15, s["cmf20"] * 0.5)
    pts += min(0.15, s["clv"] * 0.15)
    if s["weekly"] == "naik":
        pts += 0.10
    return round(min(1.0, pts), 4)


def _eval_breakout(s: dict[str, Any], prof: dict[str, Any]) -> float | None:
    if s["overextended"]:
        return None
    if s["close"] <= s["e50"]:
        return None
    if s["vol_ratio"] < prof["vol_breakout"]:
        return None
    if s["clv"] < prof["min_clv_breakout"]:
        return None
    squeeze = s["atr_contraction"] < 0.85
    if not (s["breakout_20h"] or squeeze):
        return None
    pts = 0.25 if s["breakout_20h"] else 0.15
    if squeeze:
        pts += 0.20
    if s["rs_new_high"]:
        pts += 0.15
    if s["adx14"] >= prof["min_adx"]:
        pts += 0.15
    pts += min(0.15, (s["vol_ratio"] / 3.0) * 0.15)
    if s["cmf20"] > 0:
        pts += 0.10
    return round(min(1.0, pts), 4)


def _eval_investasi_tech(s: dict[str, Any], prof: dict[str, Any]) -> float | None:
    if s["overextended"]:
        return None
    if s["close"] <= s["e50"]:
        return None
    if prof["use_ema200"] and s["e200"] is not None and s["close"] <= s["e200"]:
        return None
    if s["weekly"] == "turun":
        return None
    pts = 0.25
    if s["weekly"] == "naik":
        pts += 0.15
    if s["higher_low"]:
        pts += 0.15
    if s["cmf20"] > 0:
        pts += min(0.15, s["cmf20"] * 0.5)
    if s["rs_new_high"]:
        pts += 0.10
    return round(min(1.0, pts), 4)


def _fund_bonus(fund: dict | None) -> float:
    if not fund:
        return 0.0
    bonus = 0.0
    roe = fund.get("roe")
    growth = fund.get("pertumbuhan_laba")
    fcf = fund.get("arus_kas_bebas")
    if isinstance(roe, (int, float)) and roe >= 0.15:
        bonus += 0.10
    if isinstance(growth, (int, float)) and growth >= 0.10:
        bonus += 0.05
    if isinstance(fcf, (int, float)) and fcf > 0:
        bonus += 0.05
    return bonus


def _rs_adjust(base: float, s: dict[str, Any]) -> float:
    rel = s.get("rs_20d_pct")
    if rel is None:
        return base
    mult = max(0.85, min(1.15, 1.0 + (rel / 100.0) * 1.5))
    return round(max(0.0, min(1.0, base * mult)), 4)


def screen(
    assets: list[Asset],
    frames: dict[tuple[str, str], pd.DataFrame],
    strategy: Strategy = "swing",
    *,
    market: Market | None = None,
    open_keys: set[tuple[str, str]] | None = None,
    benchmarks: dict[str, pd.DataFrame] | None = None,
    rules: Rules | None = None,
    limit: int = 8,
    fund_fetcher: Callable[[str, str], dict] | None = None,
    include_micin: bool = False,
) -> list[ScreenCandidate]:
    """Saring aset untuk satu strategi (atau 'swing' = pullback + breakout) beserta pra-cek R:R."""
    rules = rules or load_rules()
    blocked = open_keys or set()
    benches = benchmarks or {}
    regimes = {m: scanner.market_regime(df) for m, df in benches.items()}
    strats: tuple[CoreStrategy, ...] = ("pullback", "breakout") if strategy == "swing" else (strategy,)  # type: ignore[assignment]
    ff = fund_fetcher or fundamentals.metrics

    pre: list[tuple[Asset, CoreStrategy, Style, float, Levels, dict[str, Any], pd.DataFrame]] = []
    for a in assets:
        if market and a.market != market:
            continue
        if not include_micin and a.market == "CRYPTO" and a.tier == "MICIN":
            continue
        if a.tier in ("L3", "MICIN") and (strategy == "investasi" or regimes.get(a.market) == "bear"):
            continue
        if a.key in blocked or a.key not in frames:
            continue
        df = frames[a.key]
        bench = benches.get(a.market)
        if regimes.get(a.market) == "bear" and len(df) >= 20:
            if float(df["close"].iloc[-1]) <= float(indicators.ema(df["close"], 20).iloc[-1]):
                continue
        s = _snap(df, a.market, bench, tier=a.tier)
        if s is None:
            continue
        # Jaga ketat lapis 3: wajib lonjakan volume, penutupan kuat (CLV), dan akumulasi (CMF > 0).
        if a.tier == "L3" and (s["vol_ratio"] < 1.8 or s["clv"] < 0.70 or s["cmf20"] <= 0):
            continue
        prof = MARKET_PROFILES[a.market]
        for st in strats:
            if st == "harian":
                base = _eval_harian(s, prof)
            elif st == "pullback":
                base = _eval_pullback(s, prof)
            elif st == "breakout":
                base = _eval_breakout(s, prof)
            else:
                base = _eval_investasi_tech(s, prof)
            if base is None:
                continue
            style = STRATEGY_STYLE[st]
            lv = compute_levels(df, a.market, a.tier, style, rules)
            if lv is None:
                continue
            if a.tier == "L3" and lv.rr < L3_MIN_RR:
                continue
            sc = _rs_adjust(base, s)
            pre.append((a, st, style, sc, lv, s, df))

    # Dedup per (asset, strategy) atau untuk 'swing' ambil strategi terbaik per asset.
    best_by_key: dict[tuple[str, str], tuple[Asset, CoreStrategy, Style, float, Levels, dict[str, Any], pd.DataFrame]] = {}
    for row in pre:
        k = row[0].key
        if k not in best_by_key or row[3] > best_by_key[k][3]:
            best_by_key[k] = row
    ordered = sorted(best_by_key.values(), key=lambda x: (TIER_RANK.get(x[0].tier, 0), x[3]), reverse=True)

    out: list[ScreenCandidate] = []
    if strategy == "investasi":
        # Ambil fundamental hanya untuk kandidat teknikal teratas agar hemat waktu & aman dari rate-limit Yahoo.
        for a, st, style, sc, lv, s, _ in ordered[:INVESTASI_FUND_PRELIMIT]:
            fund = None
            if a.market != "CRYPTO":
                fund = ff(a.symbol, a.market)
                if not basis.fundamental_ok(fund):
                    continue
                sc = round(min(1.0, sc + _fund_bonus(fund)), 4)
            out.append(ScreenCandidate(asset=a, strategy=st, style=style, score=sc, levels=lv, metrics=s, fund=fund))
        out.sort(key=lambda c: (TIER_RANK.get(c.asset.tier, 0), c.score), reverse=True)
        return out[:limit]

    for a, st, style, sc, lv, s, _ in ordered[:limit]:
        out.append(ScreenCandidate(asset=a, strategy=st, style=style, score=sc, levels=lv, metrics=s))
    return out


def shortlist_multi(
    assets: list[Asset],
    frames: dict[tuple[str, str], pd.DataFrame],
    open_keys: set[tuple[str, str]],
    *,
    benchmarks: dict[str, pd.DataFrame] | None = None,
    rules: Rules | None = None,
    fund_fetcher: Callable[[str, str], dict] | None = None,
    include_micin: bool = False,
) -> list[ScreenCandidate]:
    """Shortlist rapat pagi gabungan strategi (kuota berimbang, maks 10/pasar atau 5 saat bear, maks 4/tier)."""
    rules = rules or load_rules()
    benches = benchmarks or {}
    regimes = {m: scanner.market_regime(df) for m, df in benches.items()}
    markets = sorted({a.market for a in assets})
    out: list[ScreenCandidate] = []

    for m in markets:
        m_assets = [a for a in assets if a.market == m]
        cap = scanner.BEAR_MAX_PER_MARKET if regimes.get(m) == "bear" else scanner.MAX_PER_MARKET
        quotas: tuple[tuple[CoreStrategy, int], ...] = (
            (("pullback", 2), ("breakout", 2), ("investasi", 1))
            if regimes.get(m) == "bear"
            else (("pullback", 4), ("breakout", 4), ("investasi", 2), ("harian", 2))
        )
        picked_keys: set[tuple[str, str]] = set()
        tier_cnt: Counter = Counter()
        m_out: list[ScreenCandidate] = []
        for st, q in quotas:
            cands = screen(
                m_assets, frames, st, market=m, open_keys=open_keys | picked_keys,
                benchmarks=benches, rules=rules, limit=q * 2, fund_fetcher=fund_fetcher,
                include_micin=include_micin,
            )
            taken = 0
            for c in cands:
                if len(m_out) >= cap or taken >= q:
                    break
                max_for_tier = 1 if c.asset.tier == "L3" else scanner.MAX_PER_TIER
                if tier_cnt[c.asset.tier] >= max_for_tier:
                    continue
                picked_keys.add(c.asset.key)
                tier_cnt[c.asset.tier] += 1
                m_out.append(c)
                taken += 1
        m_out.sort(key=lambda c: (TIER_RANK.get(c.asset.tier, 0), c.score), reverse=True)
        out.extend(m_out)
    return out
