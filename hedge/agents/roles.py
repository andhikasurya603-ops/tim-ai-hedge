"""Peran agent: Makro, Teknikal, Fundamental, Bull, Bear, CIO.

Skema keluaran AI tidak punya field harga. Semua level harga dari risk.levels.compute_levels.
"""
from __future__ import annotations

import json
from contextlib import nullcontext
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

from hedge import config
from hedge.agents import budget
from hedge.agents.llm import ask_json
from hedge.analysis import fundamentals
from hedge.analysis.indicators import atr, ema, rsi, volume_ratio
from hedge.analysis.scanner import score
from hedge.config import Market, Style
from hedge.models import Asset, Levels
from hedge.risk.levels import compute_levels

PROMPTS = Path(__file__).parent / "prompts"
MIN_QUALITY = 6


# ---------- skema ----------

class MacroView(BaseModel):
    stance: Literal["agresif", "normal", "bertahan"]
    notes: str


class TechView(BaseModel):
    symbol: str
    style: Style
    quality: int = Field(ge=0, le=10)
    notes: str


class TechViews(BaseModel):
    views: list[TechView]


class FundView(BaseModel):
    symbol: str
    score: int = Field(ge=0, le=10)
    notes: str
    personas: dict[str, str] = Field(default_factory=dict)


class FundViews(BaseModel):
    views: list[FundView]


class Argument(BaseModel):
    symbol: str
    argument: str


class Arguments(BaseModel):
    arguments: list[Argument]


class Debate(BaseModel):
    symbol: str
    bull: str
    bear: str


class CioPick(BaseModel):
    symbol: str
    conviction: int = Field(ge=1, le=10)
    thesis: str


class CioPicks(BaseModel):
    picks: list[CioPick]


ALL_SCHEMAS = (MacroView, TechView, TechViews, FundView, FundViews, Argument, Arguments, Debate, CioPick, CioPicks)


@lru_cache(maxsize=None)
def load_prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# ---------- fungsi peran ----------

def macro_view(snapshot: dict) -> MacroView:
    return ask_json(load_prompt("macro"), _dump({"makro": snapshot}), MacroView)


def technical_views(market: Market, items: list[dict]) -> list[TechView]:
    if not items:
        return []
    res = ask_json(load_prompt("technical"), _dump({"pasar": market, "kandidat": items}), TechViews)
    known = {i["symbol"] for i in items}
    return [v for v in res.views if v.symbol in known]


def fundamental_views(market: Market, items: list[dict]) -> list[FundView]:
    if not items or market == "CRYPTO":
        return []
    res = ask_json(load_prompt("fundamental"), _dump({"pasar": market, "kandidat": items}), FundViews)
    known = {i["symbol"] for i in items}
    return [v for v in res.views if v.symbol in known]


def debate(market: Market, items: list[dict]) -> list[Debate]:
    if not items:
        return []
    payload = _dump({"pasar": market, "kandidat": items})
    bull = {a.symbol: a.argument for a in ask_json(load_prompt("bull"), payload, Arguments).arguments}
    bear = {a.symbol: a.argument for a in ask_json(load_prompt("bear"), payload, Arguments).arguments}
    return [Debate(symbol=i["symbol"], bull=bull.get(i["symbol"], "-"), bear=bear.get(i["symbol"], "-"))
            for i in items]


def max_picks(stance: str) -> int:
    return 1 if stance == "bertahan" else config.MAX_PICKS_PER_MARKET


def cio_decide(market: Market, stance: str, items: list[dict]) -> list[CioPick]:
    if not items:
        return []
    limit = max_picks(stance)
    reserved = budget.RESERVED.get(budget.current_job() or "")
    with budget.job(reserved) if reserved else nullcontext():
        res = ask_json(load_prompt("cio"),
                       _dump({"pasar": market, "sikap_makro": stance, "maks_pilihan": limit, "kandidat": items}),
                       CioPicks)
    known = {i["symbol"] for i in items}
    out: list[CioPick] = []
    for p in res.picks:
        if p.symbol in known and p.symbol not in {x.symbol for x in out}:
            out.append(p)
    return out[:limit]


# ---------- ringkasan indikator untuk AI ----------

def indicator_summary(asset: Asset, df: pd.DataFrame) -> dict:
    close = df["close"]
    c = float(close.iloc[-1])

    def chg(n: int) -> float | None:
        return round((c / float(close.iloc[-n - 1]) - 1) * 100, 2) if len(close) > n else None

    e20, e50 = float(ema(close, 20).iloc[-1]), float(ema(close, 50).iloc[-1])
    return {
        "symbol": asset.symbol,
        "nama": asset.name,
        "lapis": asset.tier,
        "chg_1h_pct": chg(1), "chg_5h_pct": chg(5), "chg_20h_pct": chg(20),
        "rsi14": round(rsi(close), 1),
        "close_di_atas_ema20": c > e20,
        "ema20_di_atas_ema50": e20 > e50,
        "rasio_volume": round(volume_ratio(df), 2),
        "breakout_high_20h": c >= float(df["high"].iloc[-21:-1].max()),
        "atr_pct": round(atr(df) / c * 100, 2),
        "skor_pemindai": round(score(df, asset.market) or 0, 3),
    }


# ---------- alur satu pasar ----------

@dataclass
class Analyzed:
    asset: Asset
    style: Style
    levels: Levels
    conviction: int
    thesis: str
    bull: str
    bear: str
    tech: TechView
    fund: FundView | None


def analyze_market(market: Market, stance: str, candidates: list[tuple[Asset, pd.DataFrame]],
                   macro_notes: str = "") -> list[Analyzed]:
    """technical → compute_levels → fundamental → debat → CIO. Raise LLMUnavailable kalau AI mati."""
    if not candidates:
        return []
    by_sym = {a.symbol: (a, df) for a, df in candidates}
    tech = {v.symbol: v for v in technical_views(market, [indicator_summary(a, df) for a, df in candidates])}

    levels: dict[str, Levels] = {}
    for sym, v in tech.items():
        if v.quality < MIN_QUALITY:
            continue
        a, df = by_sym[sym]
        lv = compute_levels(df, a.market, a.tier, v.style)
        if lv is not None:
            levels[sym] = lv
    if not levels:
        return []

    fund_items = []
    if market != "CRYPTO":
        for sym in levels:
            if tech[sym].style in ("swing", "investasi"):
                fund_items.append({"symbol": sym, "metrik": fundamentals.metrics(sym, market)})
    funds = {f.symbol: f for f in fundamental_views(market, fund_items)}

    def item(sym: str) -> dict:
        a, _ = by_sym[sym]
        lv = levels[sym]
        d = {"symbol": sym, "nama": a.name, "lapis": a.tier, "gaya": tech[sym].style,
             "teknikal": {"kualitas": tech[sym].quality, "catatan": tech[sym].notes},
             "rasio_untung_rugi": round(lv.rr, 2)}
        if sym in funds:
            d["fundamental"] = funds[sym].model_dump()
        if macro_notes:
            d["makro"] = macro_notes
        return d

    debate_items = [item(s) for s in levels]
    debates = {d.symbol: d for d in debate(market, debate_items)}
    cio_items = [{**item(s), "bull": debates[s].bull, "bear": debates[s].bear} if s in debates else item(s)
                 for s in levels]
    picks = cio_decide(market, stance, cio_items)

    out: list[Analyzed] = []
    for p in picks:
        a, _ = by_sym[p.symbol]
        d = debates.get(p.symbol)
        out.append(Analyzed(asset=a, style=tech[p.symbol].style, levels=levels[p.symbol], conviction=p.conviction,
                            thesis=p.thesis, bull=d.bull if d else "-", bear=d.bear if d else "-",
                            tech=tech[p.symbol], fund=funds.get(p.symbol)))
    return out
