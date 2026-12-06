"""Analitik risiko portofolio: Ledoit-Wolf shrinkage covariance & Hierarchical Risk Parity (HRP).

Menggunakan `scikit-learn` + `scipy` (pengganti ringan PyPortfolioOpt yang stabil di SciPy 1.18+ & Pandas 3.x).
"""
from __future__ import annotations

import logging
import math
from typing import Any

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)


def _quasi_diag(link: np.ndarray) -> list[int]:
    link = link.astype(int)
    sort_ix = pd.Series([link[-1, 0], link[-1, 1]])
    num_items = link[-1, 3]
    while sort_ix.max() >= num_items:
        sort_ix.index = range(0, sort_ix.shape[0] * 2, 2)
        df0 = sort_ix[sort_ix >= num_items]
        i = df0.index
        j = df0.values - num_items
        sort_ix[i] = link[j, 0]
        df1 = pd.Series(link[j, 1], index=i + 1)
        sort_ix = pd.concat([sort_ix, df1]).sort_index()
        sort_ix.index = range(sort_ix.shape[0])
    return sort_ix.tolist()


def _cluster_var(cov: pd.DataFrame, items: list[str]) -> float:
    sub = cov.loc[items, items]
    ivp = 1.0 / np.clip(np.diag(sub.to_numpy(dtype=float)), 1e-12, None)
    w = ivp / ivp.sum()
    return float(w @ sub.to_numpy(dtype=float) @ w)


def hrp_weights(cov: pd.DataFrame, corr: pd.DataFrame) -> dict[str, float]:
    """Bobot Hierarchical Risk Parity (jumlah = 1.0)."""
    cols = list(cov.columns)
    if len(cols) == 1:
        return {cols[0]: 1.0}
    from scipy.cluster.hierarchy import linkage
    from scipy.spatial.distance import squareform

    dist = np.sqrt(np.clip((1.0 - corr.to_numpy(dtype=float)) / 2.0, 0.0, 1.0))
    np.fill_diagonal(dist, 0.0)
    dist = (dist + dist.T) / 2.0
    link = linkage(squareform(dist, checks=False), method="single")
    order = [cols[i] for i in _quasi_diag(link)]
    w = pd.Series(1.0, index=order)
    clusters = [order]
    while clusters:
        clusters = [c[j:k] for c in clusters for j, k in ((0, len(c) // 2), (len(c) // 2, len(c))) if len(c) > 1]
        for i in range(0, len(clusters), 2):
            c0, c1 = clusters[i], clusters[i + 1]
            v0, v1 = _cluster_var(cov, c0), _cluster_var(cov, c1)
            alpha = 1.0 - v0 / (v0 + v1) if (v0 + v1) > 0 else 0.5
            w[c0] *= alpha
            w[c1] *= 1.0 - alpha
    return {k: round(float(v), 4) for k, v in w.items()}


def analyze_portfolio_risk(returns_by_asset: dict[str, pd.Series], current_weights: dict[str, float]) -> dict[str, Any]:
    """Hitung volatilitas tahunan, rasio diversifikasi, dan bobot ideal HRP dari return harian."""
    if len(returns_by_asset) < 2:
        return {}
    df = pd.DataFrame(returns_by_asset).dropna()
    if len(df) < 12 or df.shape[1] < 2:
        return {}
    cols = list(df.columns)
    try:
        from sklearn.covariance import LedoitWolf

        lw = LedoitWolf().fit(df.to_numpy(dtype=float))
        cov_arr = lw.covariance_ * 252.0
        cov = pd.DataFrame(cov_arr, index=cols, columns=cols)
        vols = np.sqrt(np.clip(np.diag(cov_arr), 1e-12, None))
        corr_arr = cov_arr / np.outer(vols, vols)
        np.fill_diagonal(corr_arr, 1.0)
        corr = pd.DataFrame(np.clip(corr_arr, -1.0, 1.0), index=cols, columns=cols)
    except Exception as e:  # noqa: BLE001
        log.debug("LedoitWolf gagal, pakai cov sampel: %s", type(e).__name__)
        cov = df.cov() * 252.0
        corr = df.corr().fillna(0.0)
        vols = np.sqrt(np.clip(np.diag(cov.to_numpy(dtype=float)), 1e-12, None))

    w_cur = np.array([max(0.0, float(current_weights.get(c, 0.0))) for c in cols], dtype=float)
    w_sum = float(w_cur.sum())
    if w_sum <= 0:
        w_cur = np.full(len(cols), 1.0 / len(cols))
    else:
        w_cur = w_cur / w_sum

    port_var = float(w_cur @ cov.to_numpy(dtype=float) @ w_cur)
    port_vol = math.sqrt(max(0.0, port_var))
    weighted_vol = float(w_cur @ vols)
    div_ratio = round(weighted_vol / port_vol, 2) if port_vol > 1e-9 else 1.0
    hrp = hrp_weights(cov, corr)
    return {
        "volatilitas_tahunan_pct": round(port_vol * 100.0, 1),
        "rasio_diversifikasi": div_ratio,
        "bobot_hrp_pct": {k: round(v * 100.0, 1) for k, v in hrp.items()},
    }
