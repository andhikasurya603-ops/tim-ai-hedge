"""Indikator teknikal (Wilder untuk ATR dan RSI) + SMC, squeeze, Volume Profile POC, & Clenow momentum."""
from __future__ import annotations

import contextlib
import io
import math
from functools import lru_cache
from typing import Any

import numpy as np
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


@lru_cache(maxsize=1)
def _smc():
    with contextlib.redirect_stdout(io.StringIO()):
        from smartmoneyconcepts import smc

    return smc


def smc_signals(df: pd.DataFrame, swing_length: int = 8) -> dict[str, Any]:
    """Order Block, Fair Value Gap, dan BOS/CHoCH terbaru lewat `smartmoneyconcepts` (aman untuk data pendek)."""
    out: dict[str, Any] = {
        "near_bull_ob": False,
        "near_bull_fvg": False,
        "bos_bull": False,
        "ob_low": None,
        "ob_high": None,
    }
    if len(df) < max(25, swing_length * 2 + 2):
        return out
    sub = df.tail(120)[["open", "high", "low", "close", "volume"]].copy()
    sub.columns = ["open", "high", "low", "close", "volume"]
    last_close = float(sub["close"].iloc[-1])
    last_low = float(sub["low"].iloc[-1])
    tol = max(last_close * 0.02, atr(sub) * 0.75)
    try:
        smc = _smc()
        sw = smc.swing_highs_lows(sub, swing_length=swing_length)
        fvg = smc.fvg(sub)
        if isinstance(fvg, pd.DataFrame) and not fvg.empty and "FVG" in fvg.columns:
            bull_fvg = fvg[(fvg["FVG"] == 1) & (fvg["MitigatedIndex"].isna() | (fvg["MitigatedIndex"] == 0))]
            for _, r in bull_fvg.tail(5).iterrows():
                bot, top = r.get("Bottom"), r.get("Top")
                if pd.notna(bot) and pd.notna(top) and float(bot) - tol <= last_close <= float(top) + tol:
                    out["near_bull_fvg"] = True
                    break
        ob = smc.ob(sub, sw)
        if isinstance(ob, pd.DataFrame) and not ob.empty and "OB" in ob.columns:
            bull_ob = ob[(ob["OB"] == 1) & (ob["MitigatedIndex"].isna() | (ob["MitigatedIndex"] == 0))]
            if not bull_ob.empty:
                r = bull_ob.iloc[-1]
                bot, top = r.get("Bottom"), r.get("Top")
                if pd.notna(bot) and pd.notna(top):
                    out["ob_low"], out["ob_high"] = float(bot), float(top)
                    if float(bot) - tol <= last_low <= float(top) + tol or float(bot) - tol <= last_close <= float(top) + tol:
                        out["near_bull_ob"] = True
        bc = smc.bos_choch(sub, sw)
        if isinstance(bc, pd.DataFrame) and not bc.empty:
            recent = bc.tail(5)
            out["bos_bull"] = bool((recent.get("BOS") == 1).any() or (recent.get("CHOCH") == 1).any())
    except Exception:  # noqa: BLE001 - data datar/sintetis bisa membuat pivot kosong
        return out
    return out


def squeeze_on(df: pd.DataFrame) -> bool:
    """Bollinger Bands di dalam Keltner Channel (TTM Squeeze) via `pandas_ta_classic`."""
    if len(df) < 25:
        return False
    try:
        import pandas_ta_classic as pta

        sq = pta.squeeze(df["high"], df["low"], df["close"])
        if sq is None or sq.empty:
            return False
        cols = [c for c in sq.columns if c.startswith("SQZ_ON")]
        return bool(float(sq[cols[0]].iloc[-1]) == 1.0) if cols else False
    except Exception:  # noqa: BLE001
        return False


def supertrend_bull(df: pd.DataFrame, length: int = 10, multiplier: float = 3.0) -> bool:
    """True bila arah Supertrend terakhir bullish (+1) via `pandas_ta_classic`."""
    if len(df) < length + 5:
        return False
    try:
        import pandas_ta_classic as pta

        st = pta.supertrend(df["high"], df["low"], df["close"], length=length, multiplier=multiplier)
        if st is None or st.empty:
            return False
        cols = [c for c in st.columns if c.startswith("SUPERTd_")]
        return bool(float(st[cols[0]].iloc[-1]) > 0) if cols else False
    except Exception:  # noqa: BLE001
        return False


def obv_rising(df: pd.DataFrame, n: int = 10) -> bool:
    """True bila On-Balance Volume bar terakhir > EMA(n) dari OBV."""
    if len(df) < max(n + 5, 15):
        return False
    try:
        import pandas_ta_classic as pta

        obv = pta.obv(df["close"], df["volume"])
        if obv is None or obv.dropna().empty:
            return False
        return float(obv.iloc[-1]) > float(ema(obv, n).iloc[-1])
    except Exception:  # noqa: BLE001
        return False


def volume_profile(df: pd.DataFrame, lookback: int = 60, bins: int = 30) -> dict[str, Any]:
    """Volume Profile & Point of Control (POC) + High Volume Nodes (`scipy.signal.find_peaks`)."""
    sub = df.tail(lookback)
    if len(sub) < 10:
        return {"poc": None, "val": None, "vah": None, "hvns": []}
    lo, hi = float(sub["low"].min()), float(sub["high"].max())
    if not (hi > lo):
        return {"poc": float(sub["close"].iloc[-1]), "val": lo, "vah": hi, "hvns": []}
    edges = np.linspace(lo, hi, bins + 1)
    centers = (edges[:-1] + edges[1:]) / 2.0
    lows = sub["low"].to_numpy(dtype=float)
    highs = sub["high"].to_numpy(dtype=float)
    vols = np.clip(sub["volume"].to_numpy(dtype=float), 0.0, None)
    prof = np.zeros(bins, dtype=float)
    for bl, bh, bv in zip(lows, highs, vols, strict=False):
        if bv <= 0:
            continue
        if bh <= bl:
            idx = int(np.clip(np.digitize(bl, edges) - 1, 0, bins - 1))
            prof[idx] += bv
            continue
        ov = np.maximum(0.0, np.minimum(bh, edges[1:]) - np.maximum(bl, edges[:-1]))
        s_ov = float(ov.sum())
        if s_ov > 0:
            prof += bv * (ov / s_ov)
    total = float(prof.sum())
    if total <= 0:
        return {"poc": None, "val": None, "vah": None, "hvns": []}
    poc_idx = int(np.argmax(prof))
    # Value Area (70% volume di sekitar POC)
    l_idx = r_idx = poc_idx
    acc = float(prof[poc_idx])
    while acc < 0.70 * total and (l_idx > 0 or r_idx < bins - 1):
        left_v = prof[l_idx - 1] if l_idx > 0 else -1.0
        right_v = prof[r_idx + 1] if r_idx < bins - 1 else -1.0
        if right_v >= left_v:
            r_idx += 1
            acc += float(prof[r_idx])
        else:
            l_idx -= 1
            acc += float(prof[l_idx])
    hvns: list[float] = []
    try:
        from scipy.signal import find_peaks

        prom = float(np.ptp(prof)) * 0.10
        peaks, _ = find_peaks(prof, prominence=prom if prom > 0 else None)
        hvns = [round(float(centers[p]), 6) for p in peaks]
    except Exception:  # noqa: BLE001
        pass
    return {
        "poc": float(centers[poc_idx]),
        "val": float(edges[l_idx]),
        "vah": float(edges[r_idx + 1]),
        "hvns": hvns,
    }


def clenow_momentum(series: pd.Series, window: int = 60) -> float:
    """Momentum eksponensial tahunan (slope × R² dari regresi log harga) via `scipy.stats.linregress`."""
    s = series.dropna().tail(window)
    if len(s) < 20 or (s <= 0).any():
        return 0.0
    try:
        from scipy.stats import linregress

        y = np.log(s.to_numpy(dtype=float))
        x = np.arange(len(y), dtype=float)
        res = linregress(x, y)
        if math.isnan(res.slope) or math.isnan(res.rvalue):
            return 0.0
        ann = math.exp(float(res.slope) * 252.0) - 1.0
        return float(ann * (float(res.rvalue) ** 2))
    except Exception:  # noqa: BLE001
        return 0.0
