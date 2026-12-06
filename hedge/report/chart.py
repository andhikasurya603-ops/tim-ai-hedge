"""Grafik candlestick PNG untuk Telegram (`mplfinance`) lengkap dengan EMA20/EMA50/VWAP dan zona Entry/SL/TP."""
from __future__ import annotations

import io
import logging
from typing import Any

import pandas as pd

from hedge.analysis.indicators import ema, rolling_vwap
from hedge.models import Levels

log = logging.getLogger(__name__)


def render_candlestick(
    symbol: str,
    market: str,
    df: pd.DataFrame,
    *,
    levels: Levels | None = None,
    style: str | None = None,
    bars: int = 75,
) -> bytes | None:
    """Render PNG candlestick + volume + EMA20/50 + VWAP + garis Entry/SL/TP. None bila data tidak cukup."""
    if df is None or len(df) < 15:
        return None
    sub = df.tail(bars).copy()
    rename = {c: c.capitalize() for c in ("open", "high", "low", "close", "volume") if c in sub.columns}
    sub = sub.rename(columns=rename)
    for col in ("Open", "High", "Low", "Close", "Volume"):
        if col not in sub.columns:
            return None
    if not isinstance(sub.index, pd.DatetimeIndex):
        sub.index = pd.date_range("2026-01-01", periods=len(sub), freq="D")

    try:
        logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import mplfinance as mpf

        close = sub["Close"]
        e20 = ema(close, 20)
        e50 = ema(close, 50)
        vwap = rolling_vwap(sub.rename(columns=str.lower), 20)
        addplots = [
            mpf.make_addplot(e20, color="#1f6feb", width=1.1),
            mpf.make_addplot(e50, color="#f59e0b", width=1.1),
            mpf.make_addplot(vwap, color="#8b5cf6", width=0.9, linestyle="--"),
        ]
        hlines_arg: dict[str, Any] = {}
        if levels is not None:
            hlines_arg = dict(
                hlines=[levels.sl, levels.entry_low, levels.entry_high, levels.tp1, levels.tp2],
                colors=["#ef4444", "#06b6d4", "#06b6d4", "#22c55e", "#15803d"],
                linestyle=["--", ":", ":", "-.", "-."],
                linewidths=[1.2, 1.0, 1.0, 1.1, 1.2],
            )
        title = f"{symbol} ({market})" + (f" · {style}" if style else "")
        buf = io.BytesIO()
        kw: dict[str, Any] = {
            "type": "candle",
            "style": "charles",
            "volume": bool((sub["Volume"] > 0).any()),
            "addplot": addplots,
            "title": title,
            "figsize": (9, 5),
            "tight_layout": True,
            "savefig": {"fname": buf, "format": "png", "dpi": 115, "bbox_inches": "tight"},
        }
        if hlines_arg:
            kw["hlines"] = hlines_arg
        mpf.plot(sub, **kw)
        plt.close("all")
        return buf.getvalue()
    except Exception as e:  # noqa: BLE001
        log.warning("Render chart gagal: %s", type(e).__name__)
        return None
