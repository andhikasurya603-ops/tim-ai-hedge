"""Tipe data bersama."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import pandas as pd

from hedge.config import QUOTE_CCY, Market, Style, Tier

# Candle = DataFrame dengan kolom open high low close volume, index tanggal.
Candle = pd.DataFrame


@dataclass
class Asset:
    symbol: str
    market: Market
    tier: Tier
    name: str = ""
    venues: list[str] = field(default_factory=list)
    mcap: float | None = None
    quote_ccy: Literal["IDR", "USD"] | None = None

    def __post_init__(self) -> None:
        if self.quote_ccy is None:
            self.quote_ccy = QUOTE_CCY[self.market]  # type: ignore[assignment]

    @property
    def key(self) -> tuple[str, str]:
        return (self.market, self.symbol)


@dataclass
class Levels:
    entry_low: float
    entry_high: float
    sl: float
    tp1: float
    tp2: float
    rr: float
    atr: float

    @property
    def entry_mid(self) -> float:
        return (self.entry_low + self.entry_high) / 2


@dataclass
class Pick:
    asset: Asset
    style: Style
    levels: Levels
    conviction: int
    risk_pct: float
    thesis: str
    bull: str
    bear: str
    sources: list[str] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)  # (judul, url) intel teratas, maks 3
    expires_at: datetime | None = None


@dataclass
class Sizing:
    risk_pct: float
    units: float
    lots: int | None
    value: float
    flag: str | None = None
