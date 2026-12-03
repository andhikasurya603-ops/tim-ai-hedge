"""Indikator teknikal (Wilder untuk ATR dan RSI)."""
from __future__ import annotations

import pandas as pd


def _wilder(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def atr(df: pd.DataFrame, n: int = 14) -> float:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [df["high"] - df["low"], (df["high"] - prev_close).abs(), (df["low"] - prev_close).abs()], axis=1
    ).max(axis=1)
    return float(_wilder(tr, n).iloc[-1])


def ema(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(span=n, adjust=False).mean()


def rsi(series: pd.Series, n: int = 14) -> float:
    delta = series.diff()
    gain = _wilder(delta.clip(lower=0), n).iloc[-1]
    loss = _wilder((-delta).clip(lower=0), n).iloc[-1]
    if loss == 0:
        return 100.0 if gain > 0 else 50.0
    if gain == 0:
        return 0.0
    return float(100 - 100 / (1 + gain / loss))


def volume_ratio(df: pd.DataFrame, n: int = 20) -> float:
    prev = df["volume"].iloc[-n - 1 : -1]
    avg = prev.mean()
    if not avg or pd.isna(avg):
        return 0.0
    return float(df["volume"].iloc[-1] / avg)


def resistance(df: pd.DataFrame, lookback: int) -> float | None:
    """High tertinggi `lookback` hari sebelum hari ini; None kalau close terakhir sudah di atasnya."""
    prior = df["high"].iloc[-lookback - 1 : -1]
    if prior.empty:
        return None
    level = float(prior.max())
    if float(df["close"].iloc[-1]) >= level:
        return None
    return level


def support(df: pd.DataFrame, lookback: int) -> float:
    return float(df["low"].iloc[-lookback:].min())
