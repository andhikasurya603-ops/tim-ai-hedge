"""Zona masuk, SL, TP1, TP2, rasio untung:rugi, dan fraksi harga BEI.

Semua angka dihitung dari data candle. Tidak ada input harga dari luar (termasuk dari AI).
"""
from __future__ import annotations

import math

import pandas as pd

from hedge.analysis.indicators import atr, resistance
from hedge.config import RESISTANCE_LOOKBACK, Market, Style, Tier
from hedge.models import Levels
from hedge.rules import Rules, load_rules


def idx_tick(price: float) -> int:
    if price < 200:
        return 1
    if price < 500:
        return 2
    if price < 2000:
        return 5
    if price < 5000:
        return 10
    return 25


def round_price(price: float, market: Market) -> float:
    if market == "IDX":
        tick = idx_tick(price)
        return float(math.floor(price / tick + 1e-9) * tick)
    if market == "US":
        return round(price, 2)
    return float(f"{price:.6g}")


INTRADAY_MIN_CANDLES = 48


def _levels(close: float, a: float, res: float | None, market: Market, tier: Tier, style: Style,
            rules: Rules | None) -> Levels | None:
    rules = rules or load_rules()
    if not a or math.isnan(a) or a <= 0:
        return None
    raw_high = close
    raw_low = close - 0.25 * a
    raw_mid = (raw_low + raw_high) / 2
    raw_sl = raw_mid - rules.sl_atr_mult[style] * a
    raw_r = raw_mid - raw_sl
    raw_tp1 = raw_mid + raw_r
    raw_tp2 = raw_mid + 3 * raw_r if res is None else res

    entry_high = round_price(raw_high, market)
    entry_low = round_price(raw_low, market)
    sl = round_price(raw_sl, market)
    tp1 = round_price(raw_tp1, market)
    tp2 = round_price(raw_tp2, market)
    if sl <= 0:
        return None

    # R dan rr dihitung dari harga SETELAH pembulatan.
    entry_mid = (entry_low + entry_high) / 2
    r = entry_mid - sl
    if r <= 0 or sl >= entry_low:
        return None
    rr = (tp2 - entry_mid) / r
    if rr < rules.min_rr(tier) or tp2 <= tp1:
        return None
    return Levels(entry_low=entry_low, entry_high=entry_high, sl=sl, tp1=tp1, tp2=tp2, rr=round(rr, 4), atr=a)


def compute_levels(df: pd.DataFrame, market: Market, tier: Tier, style: Style,
                   rules: Rules | None = None) -> Levels | None:
    """`rules` None = aturan versi terbaru."""
    return _levels(float(df["close"].iloc[-1]), atr(df), resistance(df, RESISTANCE_LOOKBACK[style]),
                   market, tier, style, rules)


def suggest_wait_zone(df: pd.DataFrame, market: Market, tier: Tier, style: Style,
                      rules: Rules | None = None) -> Levels | None:
    """Zona harga tunggu (pullback menuju EMA20 / dukungan) bila harga sekarang belum memenuhi R:R minimum."""
    if len(df) < 20:
        return None
    from hedge.analysis.indicators import ema

    close = float(df["close"].iloc[-1])
    a = atr(df)
    res = resistance(df, RESISTANCE_LOOKBACK[style])
    if not a or math.isnan(a) or a <= 0 or close <= 0:
        return None
    e20 = float(ema(df["close"], 20).iloc[-1])
    swing_low = float(df["low"].iloc[-20:].min())
    anchor = min(e20, close * 0.96)
    anchor = max(anchor, swing_low * 1.01)
    if anchor >= close:
        return None
    return _levels(anchor, a, res, market, tier, style, rules)


def compute_levels_intraday(df_1h: pd.DataFrame | None, market: Market, tier: Tier,
                            rules: Rules | None = None) -> Levels | None:
    """Koin dengan riwayat harian < 60 hari: level gaya harian dari candle 1 jam.

    ATR 1 jam × √24 sebagai pendekatan ATR harian; resistance = high tertinggi 48 candle sebelum candle terakhir.
    Kurang dari 48 candle → None.
    """
    if df_1h is None or len(df_1h) < INTRADAY_MIN_CANDLES:
        return None
    return _levels(float(df_1h["close"].iloc[-1]), atr(df_1h) * math.sqrt(24),
                   resistance(df_1h, INTRADAY_MIN_CANDLES), market, tier, "harian", rules)
