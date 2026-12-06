"""Peran agent: Makro, Teknikal, Fundamental, Bull, Bear, CIO.

Skema keluaran AI tidak punya field harga. Semua level harga dari risk.levels.compute_levels.
"""
from __future__ import annotations

import json
import logging
from contextlib import nullcontext
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field, ValidationError, model_validator

from hedge import config
from hedge.agents import ai_cost, budget
from hedge.agents.llm import ask_json
from hedge.analysis import basis, fundamentals
from hedge.analysis.indicators import atr, ema, rsi, volume_ratio
from hedge.analysis.scanner import score
from hedge.config import Market, Style
from hedge.models import Asset, Levels
from hedge.risk.levels import compute_levels

log = logging.getLogger(__name__)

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


ReasonKind = Literal["teknikal", "fundamental", "tokenomics", "katalis", "fakta_resmi", "berita", "rumor", "makro", "whale"]


class Reason(BaseModel):
    kind: ReasonKind
    ref: str = ""


class CioPickRaw(BaseModel):
    """Skema keluaran AI. Aturan "rumor saja" dicek per pick setelah parsing (lihat CioPick)."""
    symbol: str
    conviction: int = Field(ge=1, le=10)
    thesis: str
    reasons: list[Reason] = Field(default_factory=list)


class CioPick(CioPickRaw):
    """Pick tervalidasi: wajib punya minimal satu alasan yang bukan rumor."""

    @model_validator(mode="after")
    def _not_rumor_only(self) -> "CioPick":
        if not any(r.kind != "rumor" for r in self.reasons):
            raise ValueError("pick wajib punya minimal satu alasan selain rumor")
        return self


class CioPicks(BaseModel):
    picks: list[CioPickRaw]


class CheckAnalystOut(BaseModel):
    """Tahap 1 /cek pro: teknikal (multi-timeframe) + fundamental (saham) dalam 1 panggilan."""
    tech: TechView
    fund: FundView | None = None


class BearOut(BaseModel):
    """Tahap 2 /cek pro: kritik independen Bear lintas-model."""
    bear: str


class ThesisDraft(BaseModel):
    """Draf tesis hidup dari Tahap 3 /cek; dikonversi dan divalidasi menjadi `thesis.Thesis`."""
    story: str
    catalysts: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    invalidation: list[dict] = Field(default_factory=list)


class CheckVerdictOut(BaseModel):
    """Tahap 3 /cek pro: Bull + keputusan CIO + pembaruan Tesis Hidup dalam 1 panggilan."""
    bull: str
    pick: CioPickRaw | None = None
    tesis_hidup: ThesisDraft | None = None


class ScreenedPickRaw(BaseModel):
    """Pilihan kurasi screener oleh Kepala Tim (CIO), tanpa field harga."""
    symbol: str
    conviction: int = Field(ge=1, le=10)
    tesis: str
    katalis: list[str] = Field(default_factory=list)
    risiko: list[str] = Field(default_factory=list)
    reasons: list[Reason] = Field(default_factory=list)


class ScreenedPick(ScreenedPickRaw):
    @model_validator(mode="after")
    def _not_rumor_only(self) -> "ScreenedPick":
        if not any(r.kind != "rumor" for r in self.reasons):
            raise ValueError("pilihan screener wajib punya minimal satu alasan selain rumor")
        return self


class ScreenerCioOut(BaseModel):
    pilihan: list[ScreenedPickRaw] = Field(default_factory=list)
    catatan: str = ""


@dataclass
class ScreenedResult:
    picks: list[ScreenedPick]
    notes: str = ""


ALL_SCHEMAS = (MacroView, TechView, TechViews, FundView, FundViews, Argument, Arguments, Debate, Reason,
               CioPickRaw, CioPick, CioPicks, CheckAnalystOut, BearOut, ThesisDraft, CheckVerdictOut,
               ScreenedPickRaw, ScreenedPick, ScreenerCioOut)


@lru_cache(maxsize=None)
def load_prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# ---------- fungsi peran ----------

def macro_view(snapshot: dict) -> MacroView:
    return ask_json(load_prompt("macro"), _dump({"makro": snapshot}), MacroView)


def technical_views(market: Market, items: list[dict], context: dict | None = None) -> list[TechView]:
    if not items:
        return []
    res = ask_json(load_prompt("technical"), _dump({"pasar": market, **(context or {}), "kandidat": items}),
                   TechViews)
    known = {i["symbol"] for i in items}
    return [v for v in res.views if v.symbol in known]


def fundamental_views(market: Market, items: list[dict], context: dict | None = None) -> list[FundView]:
    if not items or market == "CRYPTO":
        return []
    res = ask_json(load_prompt("fundamental"), _dump({"pasar": market, **(context or {}), "kandidat": items}),
                   FundViews)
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
    for raw in res.picks:
        if raw.symbol not in known or raw.symbol in {x.symbol for x in out}:
            continue
        try:
            out.append(CioPick.model_validate(raw.model_dump()))
        except ValidationError:
            log.info("Satu pilihan CIO dibuang: alasannya hanya rumor")
    return out[:limit]


def check_analyst(market: Market, payload: dict) -> CheckAnalystOut:
    """Tahap 1 /cek (deepseek-flash): teknikal multi-timeframe + fundamental (saham) dalam 1 panggilan."""
    return ask_json(load_prompt("cek_analyst"), _dump({"pasar": market, **payload}), CheckAnalystOut)


def bear_critique(market: Market, payload: dict) -> str:
    """Tahap 2 /cek (prefer_free=True → Gemini/Groq gratis dulu): kritik Bear independen lintas-model."""
    res = ask_json(load_prompt("bear"), _dump({"pasar": market, "kandidat": [payload]}), BearOut, prefer_free=True)
    return res.bear.strip() or "-"


def check_verdict(market: Market, stance: str, payload: dict, *, use_pro: bool = False):
    """Tahap 3 /cek: Bull + CIO + Tesis Hidup (deepseek-v4-pro bila `use_pro=True`, else deepseek-flash)."""
    import os
    from hedge.agents import thesis as thesis_mod

    pro_model = (os.environ.get("DEEPSEEK_PRO_MODEL") or ai_cost.PRO_MODEL) if use_pro else None
    res = ask_json(
        load_prompt("cek_verdict"),
        _dump({"pasar": market, "sikap_makro": stance, **payload}),
        CheckVerdictOut,
        deepseek_model=pro_model,
    )
    pick: CioPick | None = None
    if res.pick is not None:
        try:
            pick = CioPick.model_validate(res.pick.model_dump())
        except ValidationError:
            log.info("Pilihan CIO /cek dibuang: alasannya hanya rumor")
    th = None
    if res.tesis_hidup is not None:
        try:
            th = thesis_mod.Thesis.model_validate(res.tesis_hidup.model_dump())
        except ValidationError:
            log.info("Draf tesis /cek gagal validasi; dilewati")
    return res.bull.strip() or "-", pick, th


# ---------- ringkasan indikator untuk AI ----------

def curate_screener(
    market: str,
    strategy: str,
    stance: str,
    candidates: list,
    *,
    context: dict | None = None,
    max_picks_out: int = 3,
) -> ScreenedResult:
    """Kurasi Kepala Tim (CIO) atas hasil screener kode + tesis kontekstual (harian tanpa fundamental)."""
    if not candidates:
        return ScreenedResult(picks=[], notes="")
    ctx = context or {}
    intel = ctx.get("intel") or {}
    cats = ctx.get("katalis") or {}
    whale = ctx.get("whale") or {}
    fund_map = ctx.get("fund") or {}
    tok_map = ctx.get("tokenomics") or {}
    theses_map = ctx.get("tesis") or {}

    items = []
    for c in candidates:
        a = c.asset
        sym = a.symbol
        m = c.metrics
        summary = {
            "close_di_atas_ema20": m.get("close", 0) > m.get("e20", 0),
            "ema20_di_atas_ema50": m.get("e20", 0) > m.get("e50", 0),
            "breakout_high_20h": bool(m.get("breakout_20h")),
            "overextended": bool(m.get("overextended")),
            "rasio_volume": m.get("vol_ratio", 1.0),
        }
        f_data = c.fund if c.fund is not None else fund_map.get(sym)
        b = basis.classify(a.market, c.style, summary, whale=whale.get(sym), fund_metrics=f_data)
        if not b:
            b = ["teknikal"]
        row = {
            "symbol": sym,
            "nama": a.name,
            "lapis": a.tier,
            "strategi_screener": c.strategy,
            "gaya": c.style,
            "skor_screener": c.score,
            "rasio_untung_rugi": round(c.levels.rr, 2),
            "dasar_setup": b,
            "teknikal": {k: m.get(k) for k in ("rsi14", "adx14", "clv", "cmf20", "vol_ratio",
                                                "atr_contraction", "dist_ema20_atr", "dist_vwap_atr",
                                                "higher_low", "liquidity_sweep", "weekly",
                                                "rs_20d_pct", "rs_new_high") if m.get(k) is not None},
        }
        if intel.get(sym) and (c.style != "harian" or "fundamental" in b):
            row["intel_7_hari"] = intel[sym] if "fundamental" in b else intel[sym][:3]
        if cats.get(sym):
            row["katalis_14_hari"] = cats[sym]
        if whale.get(sym):
            if "arus" in b:
                row["whale"] = whale[sym]
            elif basis.flow_direction(a.market, whale[sym]) < 0:
                row["peringatan_arus"] = "arus dana/whale sedang keluar (distribusi)"
        # Day trade (harian): jangan kirim fundamental/tokenomics ke Kepala Tim.
        if basis.needs_fundamental(a.market, c.style, b) and f_data:
            row["fundamental"] = f_data
        if basis.needs_tokenomics(a.market, c.style) and tok_map.get(sym):
            row["tokenomics"] = tok_map[sym]
        if theses_map.get(sym) and c.style != "harian":
            row["tesis_sebelumnya"] = theses_map[sym]
        items.append(row)

    payload = {
        "pasar": market,
        "strategi": strategy,
        "sikap_makro": stance,
        "maks_pilihan": max_picks_out,
        "kandidat": items,
    }
    if ctx.get("rotasi"):
        payload["rotasi"] = ctx["rotasi"]
    res = ask_json(load_prompt("screener_cio"), _dump(payload), ScreenerCioOut)
    known = {c.asset.symbol for c in candidates}
    seen: set[str] = set()
    picks: list[ScreenedPick] = []
    for raw in res.pilihan:
        if raw.symbol not in known or raw.symbol in seen:
            continue
        try:
            p = ScreenedPick.model_validate(raw.model_dump())
        except ValidationError:
            log.info("Pilihan screener dibuang: alasannya hanya rumor")
            continue
        seen.add(p.symbol)
        picks.append(p)
        if len(picks) >= max_picks_out:
            break
    return ScreenedResult(picks=picks, notes=res.catatan.strip())


def _weekly_trend(df: pd.DataFrame) -> str | None:
    """Tren mingguan dari resample candle harian (EMA20 vs EMA50 mingguan; atau EMA10 vs EMA20 bila riwayat 15–49 minggu)."""
    close = df["close"].dropna()
    if len(close) < 40:
        return None
    if isinstance(close.index, pd.DatetimeIndex):
        wk = close.resample("W").last().dropna()
    else:
        wk = close.iloc[::5]
    if len(wk) < 12:
        return None
    fast_n, slow_n = (20, 50) if len(wk) >= 50 else (10, 20)
    c = float(wk.iloc[-1])
    ef, es = float(ema(wk, fast_n).iloc[-1]), float(ema(wk, slow_n).iloc[-1])
    if c > ef > es:
        return "naik"
    if c < ef < es:
        return "turun"
    return "datar"


def indicator_summary(asset: Asset, df: pd.DataFrame, *, benchmark: pd.DataFrame | None = None) -> dict:
    close = df["close"]
    c = float(close.iloc[-1])

    def chg(n: int) -> float | None:
        return round((c / float(close.iloc[-n - 1]) - 1) * 100, 2) if len(close) > n else None

    e20, e50 = float(ema(close, 20).iloc[-1]), float(ema(close, 50).iloc[-1])
    a = atr(df)
    dist_atr = round((c - e20) / a, 2) if a and not pd.isna(a) and a > 0 else 0.0
    win52 = df.tail(252)
    hi52 = float(win52["high"].max())
    lo52 = float(win52["low"].min())
    rel_idx = None
    if benchmark is not None and len(close) > 20 and len(benchmark) > 20:
        bc = benchmark["close"].dropna()
        if len(bc) > 20 and float(bc.iloc[-21]) > 0 and float(close.iloc[-21]) > 0:
            rel_idx = round(((c / float(close.iloc[-21]) - 1) - (float(bc.iloc[-1]) / float(bc.iloc[-21]) - 1)) * 100, 2)
    from hedge.analysis.indicators import clenow_momentum, smc_signals, squeeze_on, supertrend_bull, volume_profile

    vp = volume_profile(df, lookback=60, bins=30)
    smc_s = smc_signals(df)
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
        "atr_pct": round(a / c * 100, 2) if c else 0.0,
        "skor_pemindai": round(score(df, asset.market) or 0, 3),
        "tren_mingguan": _weekly_trend(df),
        "jarak_ema20_atr": dist_atr,
        "overextended": dist_atr > 2.5,
        "posisi_52m_pct": {
            "dari_puncak_pct": round((c / hi52 - 1) * 100, 1) if hi52 > 0 else 0.0,
            "dari_dasar_pct": round((c / lo52 - 1) * 100, 1) if lo52 > 0 else 0.0,
        },
        "relatif_indeks_20h_pct": rel_idx,
        "squeeze_ttm": squeeze_on(df),
        "supertrend_naik": supertrend_bull(df),
        "di_atas_poc": bool(vp.get("poc") is not None and c >= float(vp["poc"])),
        "clenow_momentum": round(clenow_momentum(close), 3),
        "struktur_smc": {
            "dekat_ob_bull": smc_s["near_bull_ob"],
            "dekat_fvg_bull": smc_s["near_bull_fvg"],
            "bos_bull": smc_s["bos_bull"],
        },
    }


# ---------- alur satu pasar ----------

TOKENOMICS_MAX = 5  # kandidat crypto teratas yang dinilai tokenomics-nya per rapat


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
    tokenomics: dict | None = None
    reasons: list[Reason] = field(default_factory=list)
    basis: list[str] = field(default_factory=list)


def analyze_market(market: Market, stance: str, candidates: list[tuple[Asset, pd.DataFrame]],
                   macro_notes: str = "", *, context: dict | None = None,
                   notes: list[str] | None = None,
                   benchmark: pd.DataFrame | None = None,
                   strategy_hints: dict[str, str] | None = None) -> list[Analyzed]:
    """technical → compute_levels → fundamental/tokenomics → debat → CIO.

    `context`: {"intel": {sym: [...]}, "katalis": {sym: [...]}, "whale": {sym: {...}}, "rotasi": {...}}
    (semua opsional).
    Raise LLMUnavailable/BudgetExhausted kalau teknikal atau CIO gagal; fundamental, tokenomics, dan debat
    dilewati (dicatat di `notes`) bila kuota habis, supaya CIO (anggaran cadangan) tetap bisa memutuskan.
    """
    if not candidates:
        return []
    ctx = context or {}
    notes = notes if notes is not None else []
    intel = ctx.get("intel") or {}
    cats = ctx.get("katalis") or {}
    whale = ctx.get("whale") or {}
    market_ctx = {"rotasi": ctx["rotasi"]} if ctx.get("rotasi") else None

    def extra(sym: str, basis_list: list[str] | None = None, style: str | None = None) -> dict:
        """Konteks per kandidat. Bila dasar setup sudah diketahui, hanya dimensi relevan yang dikirim."""
        d = {}
        if basis_list is None:  # tahap teknikal: grafik + arus + katalis (tanpa berita panjang)
            if cats.get(sym):
                d["katalis_14_hari"] = cats[sym]
            if whale.get(sym):
                d["whale"] = whale[sym]
            return d
        if intel.get(sym) and (style != "harian" or "fundamental" in basis_list):
            d["intel_7_hari"] = intel[sym] if "fundamental" in basis_list else intel[sym][:3]
        if cats.get(sym):
            d["katalis_14_hari"] = cats[sym]
        if whale.get(sym):
            a, _ = by_sym[sym]
            if "arus" in basis_list:
                d["whale"] = whale[sym]
            elif basis.flow_direction(a.market, whale[sym]) < 0:
                d["peringatan_arus"] = "arus dana/whale sedang keluar (distribusi)"
        return d

    by_sym = {a.symbol: (a, df) for a, df in candidates}
    hints = strategy_hints or {}
    summaries = {a.symbol: {**indicator_summary(a, df, benchmark=benchmark),
                            **({"strategi_screener": hints[a.symbol]} if a.symbol in hints else {})}
                 for a, df in candidates}
    tech = {v.symbol: v for v in technical_views(
        market, [{**summaries[a.symbol], **extra(a.symbol)} for a, df in candidates], context=market_ctx)}

    levels: dict[str, Levels] = {}
    bases: dict[str, list[str]] = {}
    fund_metrics: dict[str, dict] = {}
    for sym, v in tech.items():
        if v.quality < MIN_QUALITY:
            continue
        a, df = by_sym[sym]
        if market != "CRYPTO" and v.style != "harian":
            fund_metrics[sym] = fundamentals.metrics(sym, market)
        b = basis.classify(market, v.style, summaries[sym], whale=whale.get(sym), fund_metrics=fund_metrics.get(sym))
        if not b:
            b = ["teknikal"]  # sudah lolos skor teknikal >= MIN_QUALITY; hemat token dimensi lain
        lv = compute_levels(df, a.market, a.tier, v.style)
        if lv is not None:
            levels[sym] = lv
            bases[sym] = b
    if not levels:
        return []

    funds: dict[str, FundView] = {}
    toks: dict[str, dict] = {}
    if market != "CRYPTO":
        fund_items = [{"symbol": sym, "metrik": fund_metrics.get(sym) or {}, **extra(sym, bases[sym], tech[sym].style)}
                      for sym in levels if basis.needs_fundamental(market, tech[sym].style, bases[sym])]
        try:
            funds = {f.symbol: f for f in fundamental_views(market, fund_items, context=market_ctx)}
        except budget.BudgetExhausted:
            notes.append(f"{market}: kuota AI habis, analisis fundamental dilewati")
    else:
        from hedge.agents import tokenomics

        need = [s for s in levels if basis.needs_tokenomics(market, tech[s].style)]
        top = sorted(need, key=lambda s: tech[s].quality, reverse=True)[:TOKENOMICS_MAX]
        for sym in top:
            try:
                tv = tokenomics.tokenomics_view(sym, job=budget.current_job() or "morning")
            except budget.BudgetExhausted:
                notes.append("Crypto: kuota AI habis, sebagian analisis tokenomics dilewati")
                break
            except Exception as e:  # noqa: BLE001  (LLMUnavailable, jaringan)
                log.warning("Tokenomics satu koin gagal: %s", type(e).__name__)
                continue
            toks[sym] = tv.model_dump()

    def item(sym: str) -> dict:
        a, _ = by_sym[sym]
        lv = levels[sym]
        d = {"symbol": sym, "nama": a.name, "lapis": a.tier, "gaya": tech[sym].style,
             "dasar_setup": bases[sym],
             "teknikal": {"kualitas": tech[sym].quality, "catatan": tech[sym].notes},
             "rasio_untung_rugi": round(lv.rr, 2), **extra(sym, bases[sym], tech[sym].style)}
        if sym in funds:
            d["fundamental"] = funds[sym].model_dump()
        if sym in toks:
            d["tokenomics"] = {k: v for k, v in toks[sym].items() if k != "data"}
        if macro_notes:
            d["makro"] = macro_notes
        return d

    debate_items = [item(s) for s in levels]
    try:
        debates = {d.symbol: d for d in debate(market, debate_items)}
    except budget.BudgetExhausted:
        notes.append(f"{market}: kuota AI habis, debat Bull vs Bear dilewati")
        debates = {}
    cio_items = [{**item(s), "bull": debates[s].bull, "bear": debates[s].bear} if s in debates else item(s)
                 for s in levels]
    picks = cio_decide(market, stance, cio_items)

    out: list[Analyzed] = []
    for p in picks:
        a, _ = by_sym[p.symbol]
        d = debates.get(p.symbol)
        out.append(Analyzed(asset=a, style=tech[p.symbol].style, levels=levels[p.symbol], conviction=p.conviction,
                            thesis=p.thesis, bull=d.bull if d else "-", bear=d.bear if d else "-",
                            tech=tech[p.symbol], fund=funds.get(p.symbol), tokenomics=toks.get(p.symbol),
                            reasons=list(p.reasons), basis=bases[p.symbol]))
    return out
