"""Porsi modal. Aturan identik dengan supabase/functions/_shared/sizing.ts (fixture paritas)."""
from __future__ import annotations

import math
from dataclasses import replace

from hedge.config import DRAWDOWN_BRAKE_PCT, MAX_TOTAL_RISK_PCT, Market, Tier
from hedge.models import Sizing
from hedge.rules import Rules, load_rules


def drawdown_scale(equity: float, peak_equity: float, threshold: float = DRAWDOWN_BRAKE_PCT) -> float:
    """Rem drawdown otomatis: bila ekuitas turun >= threshold dari puncak, ukuran risiko jadi separuh."""
    if peak_equity > 0 and (peak_equity - equity) / peak_equity >= threshold:
        return 0.5
    return 1.0


def open_risk_idr(positions: list[dict]) -> float:
    """Total risiko terbuka ke SL (dalam IDR) dari semua posisi aktif yang punya stop_current."""
    total = 0.0
    for p in positions:
        stop = p.get("stop_current")
        entry = p.get("entry_price")
        qty = p.get("qty_open")
        if stop is None or entry is None or qty is None:
            continue
        fx = float(p.get("fx_at_entry") or 1.0)
        risk = max(0.0, (float(entry) - float(stop)) * float(qty) * fx)
        total += risk
    return total


def size_position(
    capital_idr: float,
    market: Market,
    tier: Tier,
    conviction: int,
    entry: float,
    sl: float,
    fx_to_idr: float = 1.0,
    rules: Rules | None = None,
    *,
    risk_scale: float = 1.0,
) -> Sizing:
    """`entry` = entry_mid. Level dalam quote_ccy; modal dan nilai dalam IDR. RISK_PCT tidak tunable."""
    rules = rules or load_rules()
    risk_pct = rules.risk_pct[tier] * (1.0 if conviction >= rules.full_conviction else 0.5) * risk_scale
    per_unit_risk = (entry - sl) * fx_to_idr
    if per_unit_risk <= 0:
        raise ValueError("entry harus di atas sl")
    units = capital_idr * risk_pct / per_unit_risk
    flag: str | None = None

    cap_value = rules.max_position_value * capital_idr
    if units * entry * fx_to_idr > cap_value + 1e-9:
        units = cap_value / (entry * fx_to_idr)
        flag = "batas_posisi"

    lots: int | None = None
    if market == "IDX":
        lots = math.floor(units / 100 + 1e-9)
        if lots == 0:
            flag = "lot_melebihi_risiko"
        units = lots * 100

    return Sizing(risk_pct=risk_pct, units=units, lots=lots, value=units * entry * fx_to_idr, flag=flag)


def apply_micin_cap(
    picks_sizing: list[Sizing],
    tiers: list[Tier],
    capital: float,
    existing_micin_value: float,
    rules: Rules | None = None,
) -> list[Sizing]:
    """Pangkas porsi micin berurutan supaya total nilai micin ≤ MICIN_MAX_EXPOSURE·modal."""
    room = (rules or load_rules()).micin_max_exposure * capital - existing_micin_value
    out: list[Sizing] = []
    for s, tier in zip(picks_sizing, tiers, strict=True):
        if tier != "MICIN":
            out.append(s)
            continue
        if room <= 1e-9:
            out.append(replace(s, units=0, value=0, lots=0 if s.lots is not None else None, flag="batas_micin"))
            continue
        if s.value > room:
            ratio = room / s.value
            s = replace(s, units=s.units * ratio, value=room, flag="dipangkas_batas_micin")
        room -= s.value
        out.append(s)
    return out


def apply_total_risk_cap(
    picks_sizing: list[Sizing],
    capital: float,
    existing_risk_idr: float,
    max_total_risk_pct: float = MAX_TOTAL_RISK_PCT,
) -> list[Sizing]:
    """Pangkas porsi berurutan supaya total risiko terbuka (posisi lama + pilihan baru) <= max_total_risk_pct·modal."""
    room = max_total_risk_pct * capital - existing_risk_idr
    out: list[Sizing] = []
    for s in picks_sizing:
        if s.units <= 0:
            out.append(s)
            continue
        pick_risk = s.risk_pct * capital
        if room <= 1e-9:
            out.append(replace(s, units=0, value=0, lots=0 if s.lots is not None else None, flag="batas_risiko_total"))
            continue
        if pick_risk > room + 1e-9:
            ratio = room / pick_risk
            if s.lots is not None:
                new_lots = math.floor(s.lots * ratio + 1e-9)
                new_units = new_lots * 100
                new_val = (s.value / s.units * new_units) if s.units else 0.0
                flag = "batas_risiko_total" if new_lots == 0 else "dipangkas_batas_risiko"
                s = replace(s, units=new_units, lots=new_lots, value=new_val,
                            risk_pct=s.risk_pct * (new_units / s.units if s.units else 0.0), flag=flag)
            else:
                s = replace(s, units=s.units * ratio, value=s.value * ratio, risk_pct=s.risk_pct * ratio,
                            flag="dipangkas_batas_risiko")
        room -= s.risk_pct * capital
        out.append(s)
    return out
