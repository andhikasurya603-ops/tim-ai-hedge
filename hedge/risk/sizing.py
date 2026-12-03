"""Porsi modal. Aturan identik dengan supabase/functions/_shared/sizing.ts (fixture paritas)."""
from __future__ import annotations

import math
from dataclasses import replace

from hedge.config import (
    FULL_CONVICTION,
    MAX_POSITION_VALUE,
    MICIN_MAX_EXPOSURE,
    RISK_PCT,
    Market,
    Tier,
)
from hedge.models import Sizing


def size_position(
    capital_idr: float,
    market: Market,
    tier: Tier,
    conviction: int,
    entry: float,
    sl: float,
    fx_to_idr: float = 1.0,
) -> Sizing:
    """`entry` = entry_mid. Level dalam quote_ccy; modal dan nilai dalam IDR."""
    risk_pct = RISK_PCT[tier] * (1.0 if conviction >= FULL_CONVICTION else 0.5)
    per_unit_risk = (entry - sl) * fx_to_idr
    if per_unit_risk <= 0:
        raise ValueError("entry harus di atas sl")
    units = capital_idr * risk_pct / per_unit_risk
    flag: str | None = None

    cap_value = MAX_POSITION_VALUE * capital_idr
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
) -> list[Sizing]:
    """Pangkas porsi micin berurutan supaya total nilai micin ≤ MICIN_MAX_EXPOSURE·modal."""
    room = MICIN_MAX_EXPOSURE * capital - existing_micin_value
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
