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


def clv(df: pd.DataFrame) -> float:
    """Close Location Value bar terakhir (0 = tutup di low, 1 = tutup di high)."""
    h, l, c = float(df["high"].iloc[-1]), float(df["low"].iloc[-1]), float(df["close"].iloc[-1])
    if h <= l:
        return 0.5
    return max(0.0, min(1.0, (c - l) / (h - l)))


def rolling_vwap(df: pd.DataFrame, n: int = 20) -> pd.Series:
    """Rolling VWAP n bar berbasis typical price (H+L+C)/3."""
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    vol = df["volume"].clip(lower=0.0)
    pv = (tp * vol).rolling(n, min_periods=1).sum()
    vs = vol.rolling(n, min_periods=1).sum().replace(0.0, pd.NA)
    out = pv / vs
    return out.fillna(df["close"])


def cmf(df: pd.DataFrame, n: int = 20) -> float:
    """Chaikin Money Flow n bar (−1 distribusi s.d. +1 akumulasi)."""
    sub = df.iloc[-n:]
    hl = (sub["high"] - sub["low"]).replace(0.0, pd.NA)
    mfm = (((sub["close"] - sub["low"]) - (sub["high"] - sub["close"])) / hl).fillna(0.0)
    vol = sub["volume"].clip(lower=0.0)
    total_vol = float(vol.sum())
    if total_vol <= 0:
        return 0.0
    return float((mfm * vol).sum() / total_vol)


def adx(df: pd.DataFrame, n: int = 14) -> float:
    """Average Directional Index (Wilder) untuk membedakan pasar trending vs sideways."""
    if len(df) < n * 2:
        return 0.0
    high, low, close = df["high"], df["low"], df["close"]
    up = high.diff()
    dn = -low.diff()
    plus_dm = up.where((up > dn) & (up > 0), 0.0)
    minus_dm = dn.where((dn > up) & (dn > 0), 0.0)
    prev_c = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    tr_s = _wilder(tr, n).replace(0.0, pd.NA)
    pdi = 100.0 * _wilder(plus_dm, n) / tr_s
    mdi = 100.0 * _wilder(minus_dm, n) / tr_s
    denom = (pdi + mdi).replace(0.0, pd.NA)
    dx = (100.0 * (pdi - mdi).abs() / denom).fillna(0.0)
    val = _wilder(dx, n).iloc[-1]
    return 0.0 if pd.isna(val) else float(val)


def atr_contraction(df: pd.DataFrame, fast: int = 5, slow: int = 20) -> float:
    """Rasio ATR cepat/lambat (< 0,85 menandakan penyempitan volatilitas / squeeze)."""
    if len(df) < slow + 2:
        return 1.0
    a_fast = atr(df, fast)
    a_slow = atr(df, slow)
    if not a_slow or pd.isna(a_slow) or a_slow <= 0 or pd.isna(a_fast):
        return 1.0
    return float(a_fast / a_slow)


def higher_low(df: pd.DataFrame, window: int = 10) -> bool:
    """True bila swing low jendela terakhir lebih tinggi dari swing low jendela sebelumnya."""
    if len(df) < window * 2:
        return False
    prev_low = float(df["low"].iloc[-window * 2 : -window].min())
    curr_low = float(df["low"].iloc[-window:].min())
    return curr_low > prev_low


def liquidity_sweep(df: pd.DataFrame, lookback: int = 10, min_clv: float = 0.65) -> bool:
    """Deteksi sweep/spring: low bar terakhir menembus low `lookback` bar sebelumnya, lalu tutup kembali di atas + kuat."""
    if len(df) < lookback + 1:
        return False
    prior_low = float(df["low"].iloc[-lookback - 1 : -1].min())
    last_low = float(df["low"].iloc[-1])
    last_close = float(df["close"].iloc[-1])
    return last_low < prior_low and last_close > prior_low and clv(df) >= min_clv


def rs_series(asset_close: pd.Series, bench_close: pd.Series) -> pd.Series | None:
    """Rasio harga aset terhadap indeks acuan yang sejajar berdasarkan index."""
    if asset_close.empty or bench_close.empty:
        return None
    joined = pd.concat([asset_close.rename("a"), bench_close.rename("b")], axis=1).dropna()
    if joined.empty:
        # Jika index tidak bertanggal sama (mis. tes sintetis RangeIndex), sejajarkan dari ekor.
        m = min(len(asset_close), len(bench_close))
        if m < 2:
            return None
        a = asset_close.iloc[-m:].reset_index(drop=True)
        b = bench_close.iloc[-m:].reset_index(drop=True)
        b = b.where(b > 0)
        return (a / b).dropna()
    b = joined["b"].where(joined["b"] > 0)
    return (joined["a"] / b).dropna()


def rs_new_high(df: pd.DataFrame, benchmark: pd.DataFrame | None, lookback: int = 60) -> bool:
    """True bila garis kekuatan relatif (Close / Indeks) mencetak puncak `lookback` bar terakhir."""
    if benchmark is None or len(df) < 20 or len(benchmark) < 20:
        return False
    rs = rs_series(df["close"], benchmark["close"])
    if rs is None or len(rs) < min(20, lookback):
        return False
    win = rs.iloc[-lookback:]
    return float(win.iloc[-1]) >= float(win.max()) - 1e-12
