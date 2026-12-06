"""Meta-labeling win-rate filter (`lightgbm` + `scikit-learn`) di atas sinyal screener kode.

Tidak pernah menghasilkan level harga. Hanya memprediksi probabilitas sinyal mencapai target (+1,5×ATR sebelum -1×ATR)
dari kombinasi fitur teknikal/volume/rezim untuk menyaring false breakout dan meningkatkan win rate.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

FEATURES: tuple[str, ...] = (
    "dist_ema20_atr",
    "rsi14",
    "adx14",
    "clv",
    "cmf20",
    "vol_ratio",
    "atr_contraction",
    "clenow_mom",
    "above_poc",
    "supertrend_bull",
    "obv_rising",
    "rs_20d_pct",
)
MIN_TRAIN_SAMPLES = 40
REJECT_PROB = 0.35


@dataclass
class MetaModel:
    model: Any
    scaler: Any
    n_samples: int
    base_win_rate: float


def extract_features(metrics: dict[str, Any]) -> list[float]:
    vals: list[float] = []
    for k in FEATURES:
        v = metrics.get(k)
        if isinstance(v, bool):
            vals.append(1.0 if v else 0.0)
        elif v is None or pd.isna(v):
            vals.append(0.0)
        else:
            vals.append(float(v))
    return vals


def fit(X_rows: list[list[float]], y_labels: list[int]) -> MetaModel | None:
    """Latih model meta-labeling ringan (`LightGBM` untuk sampel >= 60, `LogisticRegression` untuk 25..59)."""
    n = len(X_rows)
    if n < 25 or len(set(y_labels)) < 2:
        return None
    X = np.asarray(X_rows, dtype=float)
    y = np.asarray(y_labels, dtype=int)
    try:
        from sklearn.preprocessing import StandardScaler

        scaler = StandardScaler()
        Xs = scaler.fit_transform(X)
        if n >= 60:
            import lightgbm as lgb

            clf = lgb.LGBMClassifier(
                n_estimators=40,
                max_depth=3,
                num_leaves=7,
                learning_rate=0.08,
                min_child_samples=max(5, n // 12),
                subsample=0.8,
                colsample_bytree=0.8,
                random_state=42,
                verbose=-1,
            )
            clf.fit(Xs, y)
        else:
            from sklearn.linear_model import LogisticRegression

            clf = LogisticRegression(C=0.5, max_iter=300, random_state=42)
            clf.fit(Xs, y)
        return MetaModel(model=clf, scaler=scaler, n_samples=n, base_win_rate=float(y.mean()))
    except Exception as e:  # noqa: BLE001
        log.debug("Latih meta-filter gagal: %s", type(e).__name__)
        return None


def _triple_barrier_win(df: pd.DataFrame, idx: int, atr_val: float, horizon: int = 10) -> int | None:
    """1 bila dalam `horizon` bar ke depan high menyentuh +1.5*ATR sebelum low menyentuh -1.0*ATR."""
    if atr_val <= 0 or idx + 2 >= len(df):
        return None
    entry = float(df["close"].iloc[idx])
    tp = entry + 1.5 * atr_val
    sl = entry - 1.0 * atr_val
    end = min(len(df), idx + 1 + horizon)
    for j in range(idx + 1, end):
        lo = float(df["low"].iloc[j])
        hi = float(df["high"].iloc[j])
        if lo <= sl:
            return 0
        if hi >= tp:
            return 1
    return 1 if float(df["close"].iloc[end - 1]) > entry else 0


def fit_from_frames(
    frames: dict[tuple[str, str], pd.DataFrame],
    *,
    market: str | None = None,
    benchmark: pd.DataFrame | None = None,
    max_assets: int = 25,
    step: int = 10,
) -> MetaModel | None:
    """Bangun dataset historis cepat tanpa lookahead dari `frames` lalu latih MetaModel."""
    from hedge.analysis import indicators

    X_rows: list[list[float]] = []
    y_labels: list[int] = []
    sampled = [df for (m, _), df in list(frames.items()) if (market is None or m == market) and len(df) >= 90][:max_assets]
    for df in sampled:
        close = df["close"]
        e20 = indicators.ema(close, 20)
        e50 = indicators.ema(close, 50)
        for i in range(60, len(df) - 12, step):
            sub = df.iloc[: i + 1]
            c = float(sub["close"].iloc[-1])
            if c <= float(e50.iloc[i]):
                continue
            a = indicators.atr(sub)
            if not a or pd.isna(a) or a <= 0:
                continue
            label = _triple_barrier_win(df, i, a, horizon=10)
            if label is None:
                continue
            rs20 = 0.0
            if benchmark is not None and len(sub) >= 21 and len(benchmark) >= 21:
                bsub = benchmark.loc[: sub.index[-1]] if sub.index[-1] in benchmark.index else benchmark
                if len(bsub) >= 21 and float(sub["close"].iloc[-21]) > 0 and float(bsub["close"].iloc[-21]) > 0:
                    rs20 = ((c / float(sub["close"].iloc[-21]) - 1.0) - (float(bsub["close"].iloc[-1]) / float(bsub["close"].iloc[-21]) - 1.0)) * 100.0
            feat = [
                (c - float(e20.iloc[i])) / a,
                indicators.rsi(sub["close"]),
                indicators.adx(sub),
                indicators.clv(sub),
                indicators.cmf(sub, 20),
                indicators.volume_ratio(sub),
                indicators.atr_contraction(sub),
                indicators.clenow_momentum(sub["close"]),
                1.0 if (indicators.volume_profile(sub, lookback=40, bins=20).get("poc") or c + 1) <= c else 0.0,
                0.0,
                1.0 if indicators.obv_rising(sub) else 0.0,
                rs20,
            ]
            X_rows.append(feat)
            y_labels.append(label)
    if len(X_rows) < MIN_TRAIN_SAMPLES:
        return None
    return fit(X_rows, y_labels)


def predict_win_prob(meta: MetaModel | None, metrics: dict[str, Any]) -> float | None:
    if meta is None:
        return None
    try:
        x = np.asarray([extract_features(metrics)], dtype=float)
        xs = meta.scaler.transform(x)
        proba = meta.model.predict_proba(xs)[0][1]
        return round(float(proba), 4)
    except Exception:  # noqa: BLE001
        return None
