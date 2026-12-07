"""IDX Momentum Hunters & Custom Screener Engine (kode murni, Rp0, gaya pasar Indonesia).

Dirancang dengan pendekatan Senior Technical Analyst & Fund Manager khusus bursa IDX:
- Mendukung aturan Ratio vs Value maupun Ratio vs Ratio (termasuk pengali `scale`).
- Bebas dari blokir `overextended > 2,5 ATR` & penolakan `R:R` resistance 20/60 hari.
- Menangkap momentum intraday (ARA, ARB pantul, Open=Low, Volume Spike), swing pendek (BSJP, ARB besok),
  akumulasi awal institusi (Pocket Pivot, Foreign Flow), pemimpin tren (Minervini VCP, Breakout RS),
  serta kombinasi kualitas fundamental (CANSLIM/GARP).
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

import pandas as pd

from hedge.analysis import basis, indicators, screener
from hedge.models import Asset
from hedge.risk.levels import idx_tick

ARB_TEMP_PCT = 0.07
ARB_TEMP_UNTIL = date(2026, 12, 31)
IDX_BANDS: tuple[tuple[float | None, float], ...] = ((200.0, 0.35), (5000.0, 0.25), (None, 0.20))
ACCEL_PCT = 0.10
CANSLIM_FUND_PRELIMIT = 20

HUNTER_PRESETS: tuple[dict[str, str], ...] = (
    {
        "id": "ara_hunter",
        "name": "ARA Hunter (Momentum Kuat)",
        "icon": "🚀",
        "horizon": "Intraday / Lanjut",
        "schedule": "market_open",
        "description": "Lonjakan harga mendekati/menyentuh ARA + RVOL tinggi & Value > MA20.",
    },
    {
        "id": "bsjp_hunter",
        "name": "BSJP Institutional Edge",
        "icon": "🌆",
        "horizon": "Sore → Pagi Besok",
        "schedule": "24h",
        "description": "Tutup sangat kuat di atas VWAP20 & EMA20, ekspansi awal dari base (+3%..+12%).",
    },
    {
        "id": "arb_intraday",
        "name": "ARB Hunter (Pantul Intraday)",
        "icon": "🧲",
        "horizon": "Intraday / Cepat",
        "schedule": "market_open",
        "description": "Saham likuid menyentuh area ARB lalu mulai ada perlawanan/serapan buyer.",
    },
    {
        "id": "arb_besok",
        "name": "ARB Hunter (Rebound Besok)",
        "icon": "🌅",
        "horizon": "Akhir Sesi → Besok",
        "schedule": "24h",
        "description": "Saham likuid di area support turun tajam/ARB dengan jejak akumulasi.",
    },
    {
        "id": "open_low_hunter",
        "name": "Open = Low HAKA Pagi",
        "icon": "⚡",
        "horizon": "Pagi / Intraday",
        "schedule": "market_open",
        "description": "Dibuka langsung diborong (Open ≈ Low) dengan RVOL hidup & tutup kuat.",
    },
    {
        "id": "pocket_pivot",
        "name": "Pocket Pivot (Akumulasi Awal)",
        "icon": "🎯",
        "horizon": "Awal Gerak / Swing",
        "schedule": "24h",
        "description": "Volume hari hijau > volume jual terbesar 10 hari di atas EMA20/EMA50.",
    },
    {
        "id": "minervini_vcp",
        "name": "Minervini Stage 2 + VCP",
        "icon": "💎",
        "horizon": "Swing Leader",
        "schedule": "24h",
        "description": "MA50 > MA150 > MA200 menanjak, RS Rank tinggi, dan volatilitas menyempit.",
    },
    {
        "id": "volume_hunter",
        "name": "Volume & Value Spike Hunter",
        "icon": "📊",
        "horizon": "Awal Gerak",
        "schedule": "market_open",
        "description": "Ledakan RVOL ≥ 2,2× dan nilai transaksi tinggi di atas EMA20.",
    },
    {
        "id": "breakout_hunter",
        "name": "Breakout & RS Leader Hunter",
        "icon": "🔥",
        "horizon": "Swing / Momentum",
        "schedule": "24h",
        "description": "Tembus high 20 hari atau dekat 52W High dengan RS Rank kuat vs IHSG.",
    },
    {
        "id": "foreign_hunter",
        "name": "Foreign Flow + Trend Hunter",
        "icon": "🐋",
        "horizon": "Ikut Arus Asing",
        "schedule": "24h",
        "description": "Akumulasi bersih investor asing (BEI) konsisten + arah tren ADX/DI+ naik.",
    },
    {
        "id": "canslim_id",
        "name": "CANSLIM / Quality GARP IDX",
        "icon": "🏆",
        "horizon": "Swing / Investasi",
        "schedule": "24h",
        "description": "Pemimpin harga (RS tinggi, > MA50/MA200) berpadu pertumbuhan laba & ROE kuat.",
    },
)
HUNTER_BY_ID: dict[str, dict[str, str]] = {h["id"]: h for h in HUNTER_PRESETS}

# Katalog metrik untuk Custom Screener Builder (mendukung Ratio vs Value dan Ratio vs Ratio).
CUSTOM_METRIC_CATALOG: tuple[dict[str, str], ...] = (
    {"key": "close", "label": "Harga Terakhir (Close)", "unit": "Rp"},
    {"key": "prev_close", "label": "Harga Penutupan Kemarin", "unit": "Rp"},
    {"key": "open", "label": "Harga Pembukaan (Open)", "unit": "Rp"},
    {"key": "high", "label": "Harga Tertinggi (High)", "unit": "Rp"},
    {"key": "low", "label": "Harga Terendah (Low)", "unit": "Rp"},
    {"key": "chg_1d_pct", "label": "Perubahan Harga 1 Hari", "unit": "%"},
    {"key": "chg_5d_pct", "label": "Perubahan Harga 5 Hari", "unit": "%"},
    {"key": "chg_20d_pct", "label": "Perubahan Harga 20 Hari", "unit": "%"},
    {"key": "dist_to_ara_pct", "label": "Jarak ke ARA", "unit": "%"},
    {"key": "dist_to_arb_pct", "label": "Jarak Low ke ARB", "unit": "%"},
    {"key": "volume", "label": "Volume Hari Ini (Lembar)", "unit": "lbr"},
    {"key": "vol_ma20", "label": "Volume MA 20", "unit": "lbr"},
    {"key": "max_down_vol_10d", "label": "Max Volume Merah 10H", "unit": "lbr"},
    {"key": "rvol", "label": "RVOL (Volume / MA20)", "unit": "×"},
    {"key": "vol_change_1d_pct", "label": "Perubahan Volume 1 Hari", "unit": "%"},
    {"key": "value_today", "label": "Nilai Transaksi Hari Ini", "unit": "Rp"},
    {"key": "value_ma5", "label": "Nilai Transaksi MA 5", "unit": "Rp"},
    {"key": "value_ma20", "label": "Nilai Transaksi MA 20", "unit": "Rp"},
    {"key": "adtv30", "label": "ADTV 30 Hari", "unit": "Rp"},
    {"key": "rsi7", "label": "RSI (7)", "unit": ""},
    {"key": "rsi14", "label": "RSI (14)", "unit": ""},
    {"key": "adx14", "label": "ADX (14)", "unit": ""},
    {"key": "di_plus", "label": "Directional Indicator +DI (14)", "unit": ""},
    {"key": "di_minus", "label": "Directional Indicator -DI (14)", "unit": ""},
    {"key": "clv", "label": "CLV Penutupan (0–1)", "unit": ""},
    {"key": "cmf20", "label": "CMF (20)", "unit": ""},
    {"key": "macd", "label": "MACD Line", "unit": ""},
    {"key": "macd_signal", "label": "MACD Signal", "unit": ""},
    {"key": "macd_hist", "label": "MACD Histogram", "unit": ""},
    {"key": "stoch_k", "label": "Stochastic %K (14)", "unit": ""},
    {"key": "atr5", "label": "ATR (5)", "unit": "Rp"},
    {"key": "atr14", "label": "ATR (14)", "unit": "Rp"},
    {"key": "atr20", "label": "ATR (20)", "unit": "Rp"},
    {"key": "atr_contraction", "label": "Rasio ATR5 / ATR20", "unit": "×"},
    {"key": "range_10d_pct", "label": "Rentang Harga 10 Hari", "unit": "%"},
    {"key": "dist_ema20_atr", "label": "Jarak dari EMA20 (ATR)", "unit": "ATR"},
    {"key": "high_52w", "label": "52-Week High", "unit": "Rp"},
    {"key": "low_52w", "label": "52-Week Low", "unit": "Rp"},
    {"key": "near_52w_high_pct", "label": "Jarak dari 52W High", "unit": "%"},
    {"key": "rs_1m_pct", "label": "Relative Strength 1M vs IHSG", "unit": "%"},
    {"key": "rs_3m_pct", "label": "Relative Strength 3M vs IHSG", "unit": "%"},
    {"key": "rs_rank_3m", "label": "RS Rank 3M (0–100)", "unit": ""},
    {"key": "rs_rank_6m", "label": "RS Rank 6M (0–100)", "unit": ""},
    {"key": "foreign_net_1d", "label": "Net Foreign 1 Hari", "unit": "Rp"},
    {"key": "foreign_net_5d", "label": "Net Foreign 5 Hari", "unit": "Rp"},
    {"key": "foreign_net_20d", "label": "Net Foreign 20 Hari", "unit": "Rp"},
    {"key": "foreign_buy_streak", "label": "Streak Beli Asing", "unit": "hari"},
    {"key": "ma5", "label": "Price MA 5", "unit": "Rp"},
    {"key": "ma20", "label": "Price MA 20", "unit": "Rp"},
    {"key": "ma50", "label": "Price MA 50", "unit": "Rp"},
    {"key": "ma150", "label": "Price MA 150", "unit": "Rp"},
    {"key": "ma200", "label": "Price MA 200", "unit": "Rp"},
    {"key": "ma200_20d_ago", "label": "Price MA 200 (20H lalu)", "unit": "Rp"},
    {"key": "ema20", "label": "EMA 20", "unit": "Rp"},
    {"key": "ema50", "label": "EMA 50", "unit": "Rp"},
    {"key": "vwap20", "label": "VWAP 20", "unit": "Rp"},
    {"key": "roe_pct", "label": "ROE", "unit": "%"},
    {"key": "eps_growth_pct", "label": "Pertumbuhan Laba YoY", "unit": "%"},
    {"key": "rev_growth_pct", "label": "Pertumbuhan Pendapatan YoY", "unit": "%"},
    {"key": "pe", "label": "PE Ratio (TTM)", "unit": "×"},
    {"key": "pbv", "label": "PBV Ratio", "unit": "×"},
    {"key": "der", "label": "Debt to Equity (DER)", "unit": "%"},
    {"key": "piotroski_f", "label": "Piotroski F-Score (0–9)", "unit": ""},
)
VALID_METRICS = frozenset(m["key"] for m in CUSTOM_METRIC_CATALOG)
VALID_OPS = frozenset({">", ">=", "<", "<=", "=="})


@dataclass(frozen=True)
class HunterHit:
    hunter_id: str
    hunter_name: str
    icon: str
    asset: Asset
    score: float
    reason: str
    metrics: dict[str, Any] = field(default_factory=dict)
    alert_telegram: bool = True
    schedule: str = "24h"


def _band_pct(prev_close: float) -> float:
    for upper, pct in IDX_BANDS:
        if upper is None or prev_close <= upper:
            return pct
    return IDX_BANDS[-1][1]


def ara_price(prev_close: float, *, board: str = "utama") -> float:
    """Batas Auto Rejection Atas (ARA) BEI dibulatkan ke bawah ke fraksi harga yang sah."""
    if prev_close <= 10:
        return float(prev_close + 1)
    pct = ACCEL_PCT if board in ("akselerasi", "pemantauan_khusus") else _band_pct(prev_close)
    raw = prev_close * (1.0 + pct)
    t = idx_tick(raw)
    return float(math.floor(raw / t + 1e-9) * t)


def arb_price(prev_close: float, *, board: str = "utama", at: date | None = None) -> float:
    """Batas Auto Rejection Bawah (ARB) BEI dibulatkan ke atas ke fraksi harga yang sah."""
    if prev_close <= 10:
        return float(max(prev_close - 1, 1))
    d = at or datetime.now(timezone.utc).date()
    if board in ("akselerasi", "pemantauan_khusus"):
        pct = ACCEL_PCT
    elif d <= ARB_TEMP_UNTIL:
        pct = ARB_TEMP_PCT
    else:
        pct = _band_pct(prev_close)
    raw = prev_close * (1.0 - pct)
    t = idx_tick(raw)
    return float(math.ceil(raw / t - 1e-9) * t)


def _pct_change(series: pd.Series, lookback: int) -> float | None:
    if len(series) <= lookback:
        return None
    prev = float(series.iloc[-lookback - 1])
    cur = float(series.iloc[-1])
    if prev <= 0 or pd.isna(prev) or pd.isna(cur):
        return None
    return round((cur / prev - 1.0) * 100.0, 2)


def _rs_pct(close: pd.Series, benchmark: pd.DataFrame | None, lookback: int) -> float | None:
    if benchmark is None or len(close) <= lookback or len(benchmark) <= lookback:
        return None
    bc = benchmark["close"].dropna()
    if len(bc) <= lookback:
        return None
    a0, b0 = float(close.iloc[-lookback - 1]), float(bc.iloc[-lookback - 1])
    if a0 <= 0 or b0 <= 0:
        return None
    return round(((float(close.iloc[-1]) / a0 - 1.0) - (float(bc.iloc[-1]) / b0 - 1.0)) * 100.0, 2)


def _stoch_k(df: pd.DataFrame, n: int = 14) -> float:
    if len(df) < n:
        return 50.0
    lo = float(df["low"].iloc[-n:].min())
    hi = float(df["high"].iloc[-n:].max())
    if hi <= lo:
        return 50.0
    return round((float(df["close"].iloc[-1]) - lo) / (hi - lo) * 100.0, 1)


def _di_pair(df: pd.DataFrame, n: int = 14) -> tuple[float, float]:
    if len(df) < n * 2:
        return 0.0, 0.0
    high, low, close = df["high"], df["low"], df["close"]
    up = high.diff()
    dn = -low.diff()
    plus_dm = up.where((up > dn) & (up > 0), 0.0)
    minus_dm = dn.where((dn > up) & (dn > 0), 0.0)
    prev_c = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    tr_s = indicators._wilder(tr, n).replace(0.0, pd.NA)
    pdi = (100.0 * indicators._wilder(plus_dm, n) / tr_s).iloc[-1]
    mdi = (100.0 * indicators._wilder(minus_dm, n) / tr_s).iloc[-1]
    return (0.0 if pd.isna(pdi) else round(float(pdi), 1), 0.0 if pd.isna(mdi) else round(float(mdi), 1))


def _max_down_vol(df: pd.DataFrame, lookback: int = 10) -> float:
    if len(df) < 3:
        return 0.0
    sub = df.iloc[-lookback - 1 : -1]
    prev_c = df["close"].shift(1).iloc[-lookback - 1 : -1]
    is_red = (sub["close"] < prev_c) | (sub["close"] < sub["open"])
    red_vols = sub.loc[is_red, "volume"].dropna()
    return float(red_vols.max()) if not red_vols.empty else 0.0


def compute_idx_metrics(
    asset: Asset,
    df: pd.DataFrame,
    *,
    benchmark: pd.DataFrame | None = None,
    foreign: dict[str, Any] | None = None,
    as_of: date | None = None,
) -> dict[str, Any] | None:
    """Hitung kumpulan metrik bergaya Stockbit + Fund Manager untuk satu saham IDX (min 25 candle)."""
    if df is None or len(df) < 25:
        return None
    close = df["close"].astype(float)
    vol = df["volume"].astype(float).clip(lower=0.0)
    c = float(close.iloc[-1])
    prev_c = float(close.iloc[-2])
    o = float(df["open"].iloc[-1])
    h = float(df["high"].iloc[-1])
    l = float(df["low"].iloc[-1])
    if c <= 0 or prev_c <= 0:
        return None
    a14 = indicators.atr(df, 14)
    if not a14 or pd.isna(a14) or a14 <= 0:
        return None
    a5 = indicators.atr(df, 5)
    a20 = indicators.atr(df, 20) if len(df) >= 22 else a14

    e5 = float(indicators.ema(close, 5).iloc[-1])
    e10 = float(indicators.ema(close, 10).iloc[-1])
    e20 = float(indicators.ema(close, 20).iloc[-1])
    e50 = float(indicators.ema(close, 50).iloc[-1]) if len(close) >= 50 else e20
    e200 = float(indicators.ema(close, 200).iloc[-1]) if len(close) >= 200 else None
    ma5 = float(close.iloc[-5:].mean())
    ma10 = float(close.iloc[-10:].mean())
    ma20 = float(close.iloc[-20:].mean())
    ma50 = float(close.iloc[-50:].mean()) if len(close) >= 50 else ma20
    ma100 = float(close.iloc[-100:].mean()) if len(close) >= 100 else None
    ma150 = float(close.iloc[-150:].mean()) if len(close) >= 150 else None
    ma200_series = close.rolling(200).mean() if len(close) >= 200 else None
    ma200 = float(ma200_series.iloc[-1]) if ma200_series is not None and not pd.isna(ma200_series.iloc[-1]) else None
    ma200_20d_ago = (
        float(ma200_series.iloc[-21])
        if ma200_series is not None and len(ma200_series) >= 220 and not pd.isna(ma200_series.iloc[-21])
        else None
    )
    vwap20 = float(indicators.rolling_vwap(df, 20).iloc[-1])

    val_series = close * vol
    val_today = float(val_series.iloc[-1])
    val_ma5 = float(val_series.iloc[-6:-1].mean()) if len(val_series) >= 6 else float(val_series.mean())
    val_ma20 = float(val_series.iloc[-21:-1].mean()) if len(val_series) >= 21 else float(val_series.mean())
    adtv30 = float(val_series.iloc[-30:].mean())
    adtv90 = float(val_series.iloc[-90:].mean()) if len(val_series) >= 30 else adtv30

    vol_today = float(vol.iloc[-1])
    vol_prev = float(vol.iloc[-2])
    vol_ma5 = float(vol.iloc[-6:-1].mean()) if len(vol) >= 6 else float(vol.mean())
    vol_ma20 = float(vol.iloc[-21:-1].mean()) if len(vol) >= 21 else float(vol.mean())
    vol_scale = screener._intraday_volume_scale(df, "IDX")
    rvol = round(indicators.volume_ratio(df) * vol_scale, 2)
    vol_chg_1d = round((vol_today / vol_prev - 1.0) * 100.0, 1) if vol_prev > 0 else 0.0
    max_down_vol = _max_down_vol(df, 10)

    macd_line = indicators.ema(close, 12) - indicators.ema(close, 26)
    macd_sig = indicators.ema(macd_line, 9)
    macd_v = float(macd_line.iloc[-1])
    macd_s = float(macd_sig.iloc[-1])

    rsi7 = round(indicators.rsi(close, 7), 1)
    rsi14 = round(indicators.rsi(close, 14), 1)
    prev_rsi14 = round(indicators.rsi(close.iloc[:-1], 14), 1) if len(close) >= 16 else rsi14
    clv_v = round(indicators.clv(df), 2)
    cmf20_v = round(indicators.cmf(df, 20), 3)
    adx_v = round(indicators.adx(df), 1)
    di_plus, di_minus = _di_pair(df, 14)
    prior_high_20 = float(df["high"].iloc[-21:-1].max())
    hi_52w = float(df["high"].iloc[-250:].max())
    lo_52w = float(df["low"].iloc[-250:].min())
    near_52w = round((c / hi_52w - 1.0) * 100.0, 2) if hi_52w > 0 else 0.0
    hi_10d = float(df["high"].iloc[-10:].max())
    lo_10d = float(df["low"].iloc[-10:].min())
    range_10d_pct = round((hi_10d - lo_10d) / c * 100.0, 2) if c > 0 else 0.0

    ara = ara_price(prev_c)
    arb = arb_price(prev_c, at=as_of)
    dist_ara_pct = round((ara - c) / ara * 100.0, 2) if ara > 0 else 0.0
    dist_arb_pct = round((l - arb) / arb * 100.0, 2) if arb > 0 else 0.0

    f = foreign or {}
    return {
        "symbol": asset.symbol,
        "market": asset.market,
        "tier": asset.tier,
        "close": round(c, 2),
        "prev_close": round(prev_c, 2),
        "open": round(o, 2),
        "high": round(h, 2),
        "low": round(l, 2),
        "chg_1d_pct": round((c / prev_c - 1.0) * 100.0, 2),
        "chg_5d_pct": _pct_change(close, 5),
        "chg_20d_pct": _pct_change(close, 20),
        "chg_60d_pct": _pct_change(close, 60),
        "ma5": round(ma5, 2),
        "ma10": round(ma10, 2),
        "ma20": round(ma20, 2),
        "ma50": round(ma50, 2),
        "ma100": round(ma100, 2) if ma100 is not None else None,
        "ma150": round(ma150, 2) if ma150 is not None else None,
        "ma200": round(ma200, 2) if ma200 is not None else None,
        "ma200_20d_ago": round(ma200_20d_ago, 2) if ma200_20d_ago is not None else None,
        "ema5": round(e5, 2),
        "ema10": round(e10, 2),
        "ema20": round(e20, 2),
        "ema50": round(e50, 2),
        "ema200": round(e200, 2) if e200 is not None else None,
        "vwap20": round(vwap20, 2),
        "above_ema20": c > e20,
        "above_ema50": c > e50,
        "above_ma200": bool(ma200 is not None and c > ma200),
        "dist_ema20_atr": round((c - e20) / a14, 2),
        "volume": round(vol_today),
        "vol_ma5": round(vol_ma5),
        "vol_ma20": round(vol_ma20),
        "max_down_vol_10d": round(max_down_vol),
        "rvol": rvol,
        "vol_change_1d_pct": vol_chg_1d,
        "value_today": round(val_today),
        "value_ma5": round(val_ma5),
        "value_ma20": round(val_ma20),
        "adtv30": round(adtv30),
        "adtv90": round(adtv90),
        "rsi7": rsi7,
        "rsi14": rsi14,
        "prev_rsi14": prev_rsi14,
        "macd": round(macd_v, 2),
        "macd_signal": round(macd_s, 2),
        "macd_hist": round(macd_v - macd_s, 2),
        "stoch_k": _stoch_k(df),
        "adx14": adx_v,
        "di_plus": di_plus,
        "di_minus": di_minus,
        "clv": clv_v,
        "cmf20": cmf20_v,
        "obv_rising": indicators.obv_rising(df),
        "atr5": round(float(a5), 2) if not pd.isna(a5) else round(float(a14), 2),
        "atr14": round(float(a14), 2),
        "atr20": round(float(a20), 2) if not pd.isna(a20) else round(float(a14), 2),
        "atr_pct": round(a14 / c * 100.0, 2),
        "atr_contraction": round(indicators.atr_contraction(df), 2),
        "range_10d_pct": range_10d_pct,
        "squeeze_ttm": indicators.squeeze_on(df) if c > e50 else False,
        "supertrend_bull": indicators.supertrend_bull(df) if c > e20 else False,
        "higher_low": indicators.higher_low(df, 10),
        "liquidity_sweep": indicators.liquidity_sweep(df, 10),
        "breakout_20h": c >= prior_high_20,
        "high_52w": round(hi_52w, 2),
        "low_52w": round(lo_52w, 2),
        "near_52w_high_pct": near_52w,
        "rs_1m_pct": _rs_pct(close, benchmark, 20),
        "rs_3m_pct": _rs_pct(close, benchmark, 60),
        "rs_6m_pct": _rs_pct(close, benchmark, 120),
        "rs_rank_1m": None,
        "rs_rank_3m": None,
        "rs_rank_6m": None,
        "ara_price": ara,
        "arb_price": arb,
        "dist_to_ara_pct": dist_ara_pct,
        "dist_to_arb_pct": dist_arb_pct,
        "hit_ara": h >= ara or c >= ara,
        "hit_arb": l <= arb,
        "foreign_net_1d": f.get("net_1d"),
        "foreign_net_5d": f.get("net_5d"),
        "foreign_net_20d": f.get("net_20d"),
        "foreign_buy_streak": f.get("streak"),
    }


def _assign_percentile_ranks(rows: list[dict[str, Any]], src_key: str, dst_key: str) -> None:
    valid = [(i, float(r[src_key])) for i, r in enumerate(rows) if r.get(src_key) is not None]
    if not valid:
        return
    if len(valid) == 1:
        rows[valid[0][0]][dst_key] = 50.0
        return
    valid.sort(key=lambda x: x[1])
    n = len(valid) - 1
    for rank_idx, (row_idx, _) in enumerate(valid):
        rows[row_idx][dst_key] = round(rank_idx / n * 100.0, 1)


def _attach_fundamental_fields(m: dict[str, Any], fund: dict[str, Any] | None) -> None:
    if not fund:
        return
    roe = fund.get("roe")
    eps_g = fund.get("pertumbuhan_laba")
    rev_g = fund.get("pertumbuhan_pendapatan")
    m["roe_pct"] = round(float(roe) * 100.0, 1) if isinstance(roe, (int, float)) else None
    m["eps_growth_pct"] = round(float(eps_g) * 100.0, 1) if isinstance(eps_g, (int, float)) else None
    m["rev_growth_pct"] = round(float(rev_g) * 100.0, 1) if isinstance(rev_g, (int, float)) else None
    m["pe"] = round(float(fund["per"]), 2) if isinstance(fund.get("per"), (int, float)) else None
    m["pbv"] = round(float(fund["pbv"]), 2) if isinstance(fund.get("pbv"), (int, float)) else None
    m["der"] = round(float(fund["der"]), 1) if isinstance(fund.get("der"), (int, float)) else None
    m["piotroski_f"] = int(fund["piotroski_f"]) if isinstance(fund.get("piotroski_f"), (int, float)) else None
    m["sector"] = fund.get("sektor")


def build_idx_universe_metrics(
    assets: list[Asset],
    frames: dict[tuple[str, str], pd.DataFrame],
    *,
    benchmark: pd.DataFrame | None = None,
    foreign_stats: dict[str, dict[str, Any]] | None = None,
    as_of: date | None = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """Bangun metrik seluruh saham IDX + peringkat persentil RS lintas pasar."""
    fmap = foreign_stats or {}
    rows: list[tuple[tuple[str, str], dict[str, Any]]] = []
    for a in assets:
        if a.market != "IDX" or a.key not in frames:
            continue
        m = compute_idx_metrics(
            a, frames[a.key], benchmark=benchmark, foreign=fmap.get(a.symbol), as_of=as_of,
        )
        if m is not None:
            rows.append((a.key, m))
    dicts = [m for _, m in rows]
    _assign_percentile_ranks(dicts, "rs_1m_pct", "rs_rank_1m")
    _assign_percentile_ranks(dicts, "rs_3m_pct", "rs_rank_3m")
    _assign_percentile_ranks(dicts, "rs_6m_pct", "rs_rank_6m")
    if benchmark is None:
        _assign_percentile_ranks(dicts, "chg_20d_pct", "rs_rank_1m")
        _assign_percentile_ranks(dicts, "chg_60d_pct", "rs_rank_3m")
    return {k: m for k, m in rows}


# ---------- Evaluasi Preset Hunter (gaya IDX + Fund Manager) ----------

def _eval_ara_hunter(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["close"] <= 50 or m["value_today"] < 2e9:
        return None
    if m["value_ma20"] > 0 and m["value_today"] <= m["value_ma20"]:
        return None
    if m["rvol"] < 1.8 or m["clv"] < 0.70 or not m["above_ema20"]:
        return None
    if not (m["chg_1d_pct"] >= 10.0 or m["dist_to_ara_pct"] <= 6.0):
        return None
    pts = 0.45 + (0.20 if m["hit_ara"] else max(0.0, 0.15 - m["dist_to_ara_pct"] * 0.02))
    pts += min(0.20, (m["rvol"] / 4.0) * 0.20) + min(0.15, m["clv"] * 0.15)
    tag = "kunci/sentuh ARA" if m["hit_ara"] else f"jarak ke ARA {m['dist_to_ara_pct']:.1f}%"
    return round(min(1.0, pts), 4), f"Naik {m['chg_1d_pct']:+.1f}% ({tag}) · RVOL {m['rvol']:.1f}×"


def _eval_bsjp_hunter(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["close"] <= 50 or m["value_today"] < 2e9:
        return None
    if not (3.0 <= m["chg_1d_pct"] <= 12.0) or m["hit_ara"]:
        return None
    if m["clv"] < 0.75 or m["rvol"] < 1.4:
        return None
    if not (m["above_ema20"] and m["close"] > m["vwap20"]):
        return None
    if m["value_ma5"] > 0 and m["value_today"] <= m["value_ma5"]:
        return None
    # Hindari mengejar saham yang sudah reli gila-gilaan selama 5 hari terakhir.
    if m.get("chg_5d_pct") is not None and m["chg_5d_pct"] > 22.0:
        return None
    if m["cmf20"] <= 0 and (m.get("foreign_net_1d") or 0) <= 0:
        return None
    pts = 0.48 + min(0.20, m["clv"] * 0.20) + min(0.15, (m["rvol"] / 3.0) * 0.15)
    if (m.get("foreign_net_1d") or 0) > 0:
        pts += 0.10
    if m["cmf20"] > 0.08:
        pts += 0.07
    return round(min(1.0, pts), 4), f"BSJP kuat {m['chg_1d_pct']:+.1f}% > VWAP20 · CLV {m['clv']:.2f} · RVOL {m['rvol']:.1f}×"


def _eval_arb_intraday(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["prev_close"] <= 50 or max(m["value_today"], m["value_ma20"]) < 1e9:
        return None
    if m["dist_to_arb_pct"] > 1.5 or m["close"] <= m["low"]:
        return None
    if m["clv"] < 0.35:
        return None
    absorbed = m["rvol"] >= 1.5 and (m["cmf20"] > -0.05 or (m.get("foreign_net_1d") or 0) > 0)
    if not (absorbed or m["clv"] >= 0.45):
        return None
    pts = 0.45 + min(0.25, m["clv"] * 0.30) + (0.15 if absorbed else 0.0) + (0.10 if (m.get("foreign_net_1d") or 0) > 0 else 0.0)
    return round(min(1.0, pts), 4), f"Pantul dari area ARB ({m['dist_to_arb_pct']:+.1f}%) · CLV {m['clv']:.2f} · RVOL {m['rvol']:.1f}×"


def _eval_arb_besok(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["prev_close"] <= 50 or m["adtv30"] < 2e9:
        return None
    if not (m["chg_1d_pct"] <= -4.5 or m["dist_to_arb_pct"] <= 1.5):
        return None
    if not (m["above_ma200"] or m["liquidity_sweep"] or m["rsi14"] <= 38.0):
        return None
    acc: list[str] = []
    if m["cmf20"] > 0:
        acc.append("CMF positif")
    if m["obv_rising"]:
        acc.append("OBV naik")
    if (m.get("foreign_net_1d") or 0) > 0:
        acc.append("asing net buy")
    if m["clv"] >= 0.45:
        acc.append("ekor bawah")
    if not acc:
        return None
    pts = 0.40 + 0.12 * min(3, len(acc)) + (0.15 if m["above_ma200"] else 0.0) + (0.10 if m["rsi14"] <= 35 else 0.0)
    return round(min(1.0, pts), 4), f"Turun {m['chg_1d_pct']:+.1f}% di support + {', '.join(acc[:2])}"


def _eval_open_low_hunter(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["prev_close"] <= 50 or m["value_today"] < 1.5e9:
        return None
    if m["open"] > m["low"] * 1.003:
        return None
    if m["close"] <= m["open"] or m["close"] <= m["prev_close"]:
        return None
    if m["chg_1d_pct"] < 2.0 or m["clv"] < 0.65 or m["rvol"] < 1.3:
        return None
    pts = 0.46 + min(0.22, m["chg_1d_pct"] * 0.015) + min(0.18, m["clv"] * 0.18) + min(0.14, (m["rvol"] / 3.0) * 0.14)
    return round(min(1.0, pts), 4), f"Open=Low HAKA {m['chg_1d_pct']:+.1f}% · CLV {m['clv']:.2f} · RVOL {m['rvol']:.1f}×"


def _eval_pocket_pivot(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["close"] <= 50 or m["value_ma20"] < 2e9:
        return None
    if m["close"] <= m["open"] or m["max_down_vol_10d"] <= 0:
        return None
    if m["volume"] <= m["max_down_vol_10d"]:
        return None
    if not (m["above_ema20"] and m["ema20"] > m["ema50"]):
        return None
    if (m.get("chg_5d_pct") is not None and m["chg_5d_pct"] > 20.0) or m["cmf20"] <= 0:
        return None
    vol_mult = m["volume"] / m["max_down_vol_10d"]
    pts = 0.48 + min(0.25, (vol_mult - 1.0) * 0.20) + min(0.15, m["cmf20"] * 0.5) + (0.12 if m["clv"] >= 0.65 else 0.0)
    return round(min(1.0, pts), 4), f"Pocket Pivot ({vol_mult:.1f}× max vol merah 10H) di atas EMA20/50"


def _eval_minervini_vcp(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["close"] <= 50 or m["value_ma20"] < 2e9:
        return None
    if m["ma150"] is None or m["ma200"] is None or m["ma200_20d_ago"] is None:
        return None
    if not (m["close"] > m["ma50"] > m["ma150"] > m["ma200"] and m["ma200"] > m["ma200_20d_ago"]):
        return None
    if m["close"] < m["low_52w"] * 1.25 or m["near_52w_high_pct"] < -20.0:
        return None
    rs_rank = m.get("rs_rank_3m")
    if rs_rank is not None and rs_rank < 70.0:
        return None
    vcp_tight = (m["atr5"] < m["atr20"] * 0.85) or m["squeeze_ttm"] or m["range_10d_pct"] <= 10.0
    if not vcp_tight:
        return None
    pts = 0.50 + (0.18 if m["atr5"] < m["atr20"] * 0.85 else 0.10) + (0.12 if m["near_52w_high_pct"] >= -10.0 else 0.0)
    if rs_rank is not None:
        pts += min(0.20, (rs_rank / 100.0) * 0.20)
    rs_txt = f"RS {rs_rank:.0f}" if rs_rank is not None else "Stage 2"
    return round(min(1.0, pts), 4), f"Minervini Stage 2 + VCP (range 10H {m['range_10d_pct']:.1f}%) · {rs_txt}"


def _eval_volume_hunter(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["close"] <= 50 or m["value_today"] < 2e9:
        return None
    if m["rvol"] < 2.2 or m["chg_1d_pct"] < 2.0 or m["close"] <= m["open"]:
        return None
    if m["clv"] < 0.55 or not m["above_ema20"]:
        return None
    pts = 0.40 + min(0.30, (m["rvol"] / 5.0) * 0.30) + min(0.15, m["clv"] * 0.15)
    if m["cmf20"] > 0:
        pts += 0.10
    if (m.get("foreign_net_1d") or 0) > 0:
        pts += 0.05
    return round(min(1.0, pts), 4), f"Ledakan RVOL {m['rvol']:.1f}× · harga {m['chg_1d_pct']:+.1f}% di atas EMA20"


def _eval_breakout_hunter(m: dict[str, Any]) -> tuple[float, str] | None:
    if m["close"] <= 50 or m["value_ma20"] < 2e9:
        return None
    if not (m["breakout_20h"] or m["near_52w_high_pct"] >= -5.0):
        return None
    if m["rvol"] < 1.4 or m["clv"] < 0.55:
        return None
    rs_rank = m.get("rs_rank_3m")
    rs_1m = m.get("rs_1m_pct")
    if rs_rank is not None and rs_rank < 70.0 and (rs_1m is None or rs_1m <= 0):
        return None
    pts = 0.42 + (0.18 if m["breakout_20h"] else 0.10) + (0.15 if m["near_52w_high_pct"] >= -2.0 else 0.0)
    if rs_rank is not None:
        pts += min(0.15, (rs_rank / 100.0) * 0.15)
    pts += min(0.10, (m["rvol"] / 3.0) * 0.10)
    rs_txt = f"RS Rank {rs_rank:.0f}" if rs_rank is not None else f"52W {m['near_52w_high_pct']:+.1f}%"
    return round(min(1.0, pts), 4), f"Breakout {'20H' if m['breakout_20h'] else 'dekat 52W High'} · {rs_txt} · RVOL {m['rvol']:.1f}×"


def _eval_foreign_hunter(m: dict[str, Any]) -> tuple[float, str] | None:
    f1 = m.get("foreign_net_1d")
    f5 = m.get("foreign_net_5d")
    streak = m.get("foreign_buy_streak") or 0
    if f1 is None or f1 < 1e9 or m["value_today"] < 2e9:
        return None
    if (f5 is None or f5 <= 0) and streak < 2:
        return None
    if m["chg_1d_pct"] < 0 or not (m["above_ema20"] and m["ema20"] >= m["ema50"]):
        return None
    if m["adx14"] >= 15.0 and m["di_plus"] < m["di_minus"]:
        return None
    pts = 0.45 + min(0.25, (f1 / 25e9) * 0.25) + (0.15 if streak >= 2 else 0.0) + (0.15 if m["rvol"] >= 1.3 else 0.0)
    return round(min(1.0, pts), 4), f"Asing net buy Rp{f1 / 1e9:.1f} M" + (f" ({streak}H berturut)" if streak >= 2 else "")


def _canslim_tech_ok(m: dict[str, Any]) -> bool:
    if m["close"] <= 50 or m["value_ma20"] < 2e9:
        return False
    if m["close"] <= m["ma50"] or (m["ma200"] is not None and m["ma50"] <= m["ma200"]):
        return False
    if m["near_52w_high_pct"] < -15.0:
        return False
    rs_rank = m.get("rs_rank_3m")
    return rs_rank is None or rs_rank >= 75.0


def _eval_canslim_fund(m: dict[str, Any], fund: dict[str, Any] | None) -> tuple[float, str] | None:
    if not fund or not basis.fundamental_ok(fund):
        return None
    _attach_fundamental_fields(m, fund)
    roe = m.get("roe_pct")
    eps_g = m.get("eps_growth_pct")
    rev_g = m.get("rev_growth_pct")
    piot = m.get("piotroski_f")
    if roe is None or roe < 12.0:
        return None
    if (eps_g is None or eps_g < 15.0) and (rev_g is None or rev_g < 10.0):
        return None
    if piot is not None and piot < 5:
        return None
    rs_rank = m.get("rs_rank_3m") or 75.0
    pts = 0.50 + min(0.20, (rs_rank / 100.0) * 0.20) + min(0.15, roe / 100.0) + (0.15 if (eps_g or 0) >= 20 else 0.08)
    g_txt = f"Laba {eps_g:+.0f}%" if eps_g is not None else f"Pendapatan {rev_g:+.0f}%"
    return round(min(1.0, pts), 4), f"CANSLIM · ROE {roe:.1f}% · {g_txt} · RS {rs_rank:.0f}"


PRESET_EVALUATORS = {
    "ara_hunter": _eval_ara_hunter,
    "bsjp_hunter": _eval_bsjp_hunter,
    "arb_intraday": _eval_arb_intraday,
    "arb_besok": _eval_arb_besok,
    "open_low_hunter": _eval_open_low_hunter,
    "pocket_pivot": _eval_pocket_pivot,
    "minervini_vcp": _eval_minervini_vcp,
    "volume_hunter": _eval_volume_hunter,
    "breakout_hunter": _eval_breakout_hunter,
    "foreign_hunter": _eval_foreign_hunter,
}


# ---------- Custom Screener Rule Engine (Ratio vs Value & Ratio vs Ratio) ----------

def validate_custom_screener(item: dict[str, Any]) -> dict[str, Any]:
    """Validasi & normalisasi satu definisi custom screener ala Stockbit."""
    if not isinstance(item, dict):
        raise ValueError("Format screener kustom harus objek")
    sid = str(item.get("id") or "").strip()
    name = str(item.get("name") or "").strip()
    if not sid or not name:
        raise ValueError("id dan name screener wajib diisi")
    rules_in = item.get("rules")
    if not isinstance(rules_in, list) or not rules_in:
        raise ValueError("Minimal 1 rule filter harus diisi")
    clean_rules: list[dict[str, Any]] = []
    for r in rules_in[:15]:
        if not isinstance(r, dict):
            raise ValueError("Rule tidak valid")
        metric = str(r.get("metric") or "").strip()
        op = str(r.get("op") or "").strip()
        if metric not in VALID_METRICS or op not in VALID_OPS:
            raise ValueError(f"Metrik atau operator tidak dikenal: {metric!r} {op!r}")
        vm = r.get("value_metric")
        if vm is not None and str(vm).strip():
            vm_s = str(vm).strip()
            if vm_s not in VALID_METRICS:
                raise ValueError(f"Metrik pembanding tidak dikenal: {vm_s!r}")
            scale = float(r.get("scale") if r.get("scale") is not None else 1.0)
            if math.isnan(scale) or math.isinf(scale) or scale <= 0:
                raise ValueError("Pengali scale rule tidak valid")
            entry: dict[str, Any] = {"metric": metric, "op": op, "value_metric": vm_s}
            if abs(scale - 1.0) > 1e-9:
                entry["scale"] = round(scale, 4)
            clean_rules.append(entry)
        else:
            val = float(r["value"])
            if math.isnan(val) or math.isinf(val):
                raise ValueError("Nilai rule tidak valid")
            clean_rules.append({"metric": metric, "op": op, "value": val})
    sched = str(item.get("schedule") or "24h").strip()
    if sched not in ("24h", "market_open"):
        sched = "24h"
    return {
        "id": sid[:48],
        "name": name[:64],
        "enabled": bool(item.get("enabled", True)),
        "alert_telegram": bool(item.get("alert_telegram", True)),
        "schedule": sched,
        "rules": clean_rules,
    }


def _match_rule(metrics: dict[str, Any], rule: dict[str, Any]) -> bool:
    lhs = metrics.get(rule["metric"])
    if lhs is None or isinstance(lhs, bool):
        return False
    if rule.get("value_metric"):
        rhs_base = metrics.get(rule["value_metric"])
        if rhs_base is None or isinstance(rhs_base, bool):
            return False
        rhs = float(rhs_base) * float(rule.get("scale") or 1.0)
    else:
        rhs = rule.get("value")
        if rhs is None or isinstance(rhs, bool):
            return False
    a, b = float(lhs), float(rhs)
    op = rule["op"]
    if op == ">":
        return a > b
    if op == ">=":
        return a >= b
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    return abs(a - b) <= 1e-9


def evaluate_custom_screeners(
    assets: list[Asset],
    metrics_by_key: dict[tuple[str, str], dict[str, Any]],
    custom_screeners: list[dict[str, Any]],
    *,
    is_market_open: bool = True,
) -> list[HunterHit]:
    hits: list[HunterHit] = []
    by_key = {a.key: a for a in assets}
    for raw in custom_screeners:
        try:
            scr = validate_custom_screener(raw)
        except (ValueError, KeyError, TypeError):
            continue
        if not scr["enabled"]:
            continue
        if scr["schedule"] == "market_open" and not is_market_open:
            continue
        for key, m in metrics_by_key.items():
            asset = by_key.get(key)
            if asset is None:
                continue
            if all(_match_rule(m, r) for r in scr["rules"]):
                score = round(min(1.0, 0.50 + min(0.30, m["rvol"] * 0.08) + min(0.20, max(0.0, m["chg_1d_pct"]) * 0.015)), 4)
                reason = f"Lolos {len(scr['rules'])} aturan kustom · {m['chg_1d_pct']:+.1f}% · RVOL {m['rvol']:.1f}×"
                hits.append(HunterHit(
                    hunter_id=f"custom:{scr['id']}",
                    hunter_name=scr["name"],
                    icon="🎯",
                    asset=asset,
                    score=score,
                    reason=reason,
                    metrics=m,
                    alert_telegram=scr["alert_telegram"],
                    schedule=scr["schedule"],
                ))
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits


def run_hunters(
    assets: list[Asset],
    frames: dict[tuple[str, str], pd.DataFrame],
    *,
    benchmark: pd.DataFrame | None = None,
    foreign_stats: dict[str, dict[str, Any]] | None = None,
    custom_screeners: list[dict[str, Any]] | None = None,
    enabled_presets: set[str] | None = None,
    fund_fetcher: Callable[[str, str], dict] | None = None,
    is_market_open: bool = True,
    as_of: date | None = None,
    limit_per_hunter: int = 12,
) -> list[HunterHit]:
    """Jalankan seluruh Hunter preset + Custom Screener untuk saham IDX sesuai jadwal masing-masing."""
    metrics_map = build_idx_universe_metrics(
        assets, frames, benchmark=benchmark, foreign_stats=foreign_stats, as_of=as_of,
    )
    by_key = {a.key: a for a in assets if a.market == "IDX"}
    hits: list[HunterHit] = []
    for hid, fn in PRESET_EVALUATORS.items():
        if enabled_presets is not None and hid not in enabled_presets:
            continue
        meta = HUNTER_BY_ID[hid]
        sched = meta.get("schedule", "24h")
        if sched == "market_open" and not is_market_open:
            continue
        bucket: list[HunterHit] = []
        for key, m in metrics_map.items():
            asset = by_key.get(key)
            if asset is None:
                continue
            res = fn(m)
            if res is None:
                continue
            sc, reason = res
            bucket.append(HunterHit(
                hunter_id=hid,
                hunter_name=meta["name"],
                icon=meta["icon"],
                asset=asset,
                score=sc,
                reason=reason,
                metrics=m,
                alert_telegram=True,
                schedule=sched,
            ))
        bucket.sort(key=lambda h: h.score, reverse=True)
        hits.extend(bucket[:limit_per_hunter])

    # CANSLIM / Quality GARP: ambil fundamental hanya untuk kandidat teknikal teratas
    if fund_fetcher is not None and (enabled_presets is None or "canslim_id" in enabled_presets):
        meta = HUNTER_BY_ID["canslim_id"]
        sched = meta.get("schedule", "24h")
        if sched != "market_open" or is_market_open:
            tech_cands = [
                (by_key[k], m)
                for k, m in metrics_map.items()
                if k in by_key and _canslim_tech_ok(m)
            ]
            tech_cands.sort(key=lambda km: float(km[1].get("rs_rank_3m") or 0.0), reverse=True)
            canslim_hits: list[HunterHit] = []
            for asset, m in tech_cands[:CANSLIM_FUND_PRELIMIT]:
                try:
                    fund = fund_fetcher(asset.symbol, asset.market)
                except Exception:  # noqa: BLE001
                    fund = None
                res = _eval_canslim_fund(m, fund)
                if res is None:
                    continue
                sc, reason = res
                canslim_hits.append(HunterHit(
                    hunter_id="canslim_id",
                    hunter_name=meta["name"],
                    icon=meta["icon"],
                    asset=asset,
                    score=sc,
                    reason=reason,
                    metrics=m,
                    alert_telegram=True,
                    schedule=sched,
                ))
            canslim_hits.sort(key=lambda h: h.score, reverse=True)
            hits.extend(canslim_hits[:limit_per_hunter])

    if custom_screeners:
        hits.extend(
            evaluate_custom_screeners(
                assets, metrics_map, custom_screeners, is_market_open=is_market_open,
            )[: limit_per_hunter * 3]
        )
    return hits


def serialize_hits(hits: list[HunterHit]) -> list[dict[str, Any]]:
    return [
        {
            "hunter_id": h.hunter_id,
            "hunter_name": h.hunter_name,
            "icon": h.icon,
            "symbol": h.asset.symbol,
            "market": h.asset.market,
            "tier": h.asset.tier,
            "name": h.asset.name,
            "score": h.score,
            "reason": h.reason,
            "schedule": h.schedule,
            "metrics": dict(h.metrics),
        }
        for h in hits
    ]
