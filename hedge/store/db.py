"""Akses Supabase (service key). Semua tabel ber-RLS tanpa policy."""
from __future__ import annotations

import os

from datetime import date, datetime, timezone
from functools import lru_cache
from typing import Any

from hedge.config import QUOTE_CCY, SL_ATR_MULT, Market
from hedge.models import Asset, Pick, Sizing


@lru_cache(maxsize=1)
def client():
    from supabase import create_client

    return create_client(os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------- settings ----------

def get_setting(key: str) -> Any:
    rows = client().table("settings").select("value").eq("key", key).execute().data
    return rows[0]["value"] if rows else None


def set_setting(key: str, value: Any) -> None:
    client().table("settings").upsert({"key": key, "value": value}).execute()


# ---------- assets ----------

def save_assets(assets: list[Asset]) -> None:
    rows = [{"symbol": a.symbol, "market": a.market, "tier": a.tier, "name": a.name, "venues": a.venues,
             "mcap": a.mcap, "quote_ccy": a.quote_ccy, "updated_at": _now()} for a in assets]
    for i in range(0, len(rows), 500):
        client().table("assets").upsert(rows[i : i + 500]).execute()


def load_assets(market: Market) -> list[Asset]:
    out: list[Asset] = []
    start = 0
    while True:
        rows = (client().table("assets").select("*").eq("market", market)
                .range(start, start + 999).execute().data)
        for r in rows:
            out.append(Asset(symbol=r["symbol"], market=r["market"], tier=r["tier"], name=r.get("name") or "",
                             venues=r.get("venues") or [], mcap=r.get("mcap"), quote_ccy=r.get("quote_ccy")))
        if len(rows) < 1000:
            return out
        start += 1000


# ---------- rekomendasi ----------

OPEN_STATUSES = ("menunggu", "aktif", "tp1")


def open_keys() -> set[tuple[str, str]]:
    rows = client().table("recommendations").select("market,symbol").in_("status", list(OPEN_STATUSES)).execute().data
    return {(r["market"], r["symbol"]) for r in rows}


def insert_recommendation(pick: Pick, sizing: Sizing, *, fx_at_entry: float, expires_at: datetime,
                          price_source: str) -> str:
    lv = pick.levels
    row = {
        "market": pick.asset.market, "symbol": pick.asset.symbol, "tier": pick.asset.tier, "style": pick.style,
        "venues": pick.asset.venues, "quote_ccy": pick.asset.quote_ccy or QUOTE_CCY[pick.asset.market],
        "fx_at_entry": fx_at_entry,
        "entry_low": lv.entry_low, "entry_high": lv.entry_high, "sl": lv.sl, "tp1": lv.tp1, "tp2": lv.tp2,
        "rr": lv.rr, "atr": lv.atr, "trail_mult": SL_ATR_MULT[pick.style],
        "conviction": pick.conviction, "risk_pct": sizing.risk_pct, "thesis": pick.thesis, "bull": pick.bull,
        "bear": pick.bear, "sources": pick.sources, "price_source": price_source,
        "status": "menunggu", "status_at": _now(), "expires_at": expires_at.isoformat(),
        "high_since": lv.entry_high, "stop_current": lv.sl,
    }
    return client().table("recommendations").insert(row).execute().data[0]["id"]


def open_recommendations() -> list[dict]:
    return client().table("recommendations").select("*").in_("status", list(OPEN_STATUSES)).execute().data


# ---------- posisi & portofolio ----------

def _open_positions(source: str) -> list[dict]:
    return (client().table("positions").select("*").eq("source", source).neq("status", "ditutup")
            .execute().data)


def _position_value(p: dict) -> float:
    price = p.get("last_price") or p["entry_price"]
    return float(p["qty_open"]) * float(price) * float(p.get("fx_at_entry") or 1)


def micin_exposure(source: str) -> float:
    """Total nilai (IDR) posisi micin yang masih terbuka."""
    return sum(_position_value(p) for p in _open_positions(source) if p.get("tier") == "MICIN")


def sim_equity() -> float:
    """Modal simulasi + PnL terealisasi + PnL belum terealisasi posisi sim terbuka (IDR)."""
    start = float(get_setting("sim_capital") or 0)
    realized = client().table("positions").select("realized_pnl").eq("source", "sim").execute().data
    total = start + sum(float(r["realized_pnl"] or 0) for r in realized)
    for p in _open_positions("sim"):
        price = p.get("last_price") or p["entry_price"]
        total += float(p["qty_open"]) * (float(price) - float(p["entry_price"])) * float(p.get("fx_at_entry") or 1)
    return total


def user_value() -> float:
    return sum(_position_value(p) for p in _open_positions("user"))


def snapshot_equity(day: date) -> None:
    client().table("equity_snapshots").upsert(
        {"date": day.isoformat(), "sim_equity": sim_equity(), "user_value": user_value()}).execute()


# ---------- runs ----------

def run_start(job: str) -> int:
    return client().table("runs").insert({"job": job, "started_at": _now()}).execute().data[0]["id"]


def run_finish(run_id: int, ok: bool, error: str | None = None) -> None:
    client().table("runs").update({"finished_at": _now(), "ok": ok, "error": (error or "")[:2000] or None}) \
        .eq("id", run_id).execute()


