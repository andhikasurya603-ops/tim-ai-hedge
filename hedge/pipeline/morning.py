"""Laporan pagi: universe → harga → pemindai → tim AI → level & porsi → simpan → Telegram.

Jalankan: python -m hedge.pipeline.morning   (log tidak pernah mencetak isi laporan/modal)
"""
from __future__ import annotations


import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from hedge import config, runlog
from hedge.agents import roles
from hedge.agents import budget
from hedge.agents.llm import LLMUnavailable
from hedge.analysis import macro, scanner
from hedge.data import prices, universe
from hedge.models import Asset, Pick, Sizing
from hedge.notify import telegram
from hedge.report.format import MARKET_NAME, format_morning
from hedge.risk.sizing import apply_micin_cap, size_position
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
NY = ZoneInfo("America/New_York")
SESSION_END = {"IDX": (WIB, time(16, 15)), "US": (NY, time(16, 0))}
HEARTBEAT_MAX_AGE = timedelta(minutes=10)


# ---------- batas waktu ----------

def add_trading_days(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def _next_trading_day(d: date) -> date:
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def expires_at(style: str, market: str, now: datetime) -> datetime:
    """harian: akhir sesi (crypto 24 jam); swing: 10 hari bursa; investasi: 90 hari."""
    if style == "investasi":
        return now + timedelta(days=90)
    if market == "CRYPTO":
        return now + (timedelta(hours=24) if style == "harian" else timedelta(days=10))
    tz, close = SESSION_END[market]
    local = now.astimezone(tz)
    day = _next_trading_day(local.date())
    if day == local.date() and local.time() >= close:
        day = _next_trading_day(day + timedelta(days=1))
    if style == "swing":
        day = add_trading_days(day, 10)
    return datetime.combine(day, close, tzinfo=tz).astimezone(timezone.utc)


# ---------- helper ----------

def _safe(fn, default, what: str, failures: list[str] | None = None):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", what, e)
        if failures is not None:
            failures.append(f"{what}: gagal")
        return default


def _check_heartbeat(now: datetime, dry_run: bool) -> None:
    hb = _safe(lambda: db.get_setting("monitor_heartbeat"), None, "heartbeat monitor")
    try:
        stale = hb is None or now - datetime.fromisoformat(str(hb)) > HEARTBEAT_MAX_AGE
    except ValueError:
        stale = True
    if stale and not dry_run:
        telegram.send("⚠️ Monitor harga mati: heartbeat terakhir lebih dari 10 menit lalu. "
                      "Cek pg_cron dan log Edge Function monitor (lihat runbook).")


def _sources(asset: Asset, has_fund: bool) -> list[str]:
    src = [prices.price_source(asset), "Makro: Yahoo Finance & CoinGecko", "Analisis: tim AI (Gemini/Groq)"]
    if has_fund:
        src.insert(1, "Fundamental: Yahoo Finance")
    return src


# ---------- pipeline ----------

def run_morning(now: datetime, *, dry_run: bool = False) -> str:
    failures: list[str] = []
    notes: list[str] = []

    # 1. universe → harga → shortlist
    warnings: list[str] = []
    loaders = {
        "IDX": lambda: universe.idx_universe(cache_loader=lambda: db.load_assets("IDX"), warnings=warnings),
        "US": lambda: universe.us_universe(warnings=warnings),
        "CRYPTO": lambda: universe.crypto_universe(warnings=warnings),
    }
    assets_by_market: dict[str, list[Asset]] = {}
    for m, load in loaders.items():
        assets_by_market[m] = _safe(load, [], f"{MARKET_NAME[m]}: daftar aset", failures)
    all_assets = [a for lst in assets_by_market.values() for a in lst]
    if not dry_run and all_assets:
        _safe(lambda: db.save_assets(all_assets), None, "Simpan daftar aset", failures)

    frames, failed = prices.fetch_many(all_assets)
    for m, lst in assets_by_market.items():
        if not lst:
            continue
        got = sum(1 for a in lst if a.key in frames)
        if got == 0:
            failures.append(f"{MARKET_NAME[m]}: data gagal")
        elif got < len(lst):
            notes.append(f"{MARKET_NAME[m]}: {len(lst) - got} dari {len(lst)} aset tanpa data harga")
    notes += warnings

    open_keys = _safe(db.open_keys, set(), "Daftar rekomendasi terbuka", failures)
    short = scanner.shortlist(all_assets, frames, open_keys)
    if not dry_run:
        _safe(lambda: db.set_setting("shortlist_today", [[a.market, a.symbol] for a, _ in short]), None,
              "Simpan shortlist", failures)

    # 2. tim AI
    snap = _safe(macro.snapshot, {}, "Data makro", failures)
    fx_usd = snap.get("fx_to_idr")
    ai_ok = True
    stance = "normal"
    analyzed: dict[str, list] = {m: [] for m in config.MARKETS}
    try:
        with budget.job("morning"):
            mv = roles.macro_view(snap)
            stance = mv.stance
            for m in config.MARKETS:
                cands = [(a, frames[a.key]) for a, _ in short if a.market == m]
                if m == "US" and cands and not fx_usd:
                    failures.append("Saham US: kurs USD/IDR gagal, porsi tidak bisa dihitung")
                    continue
                analyzed[m] = roles.analyze_market(m, stance, cands, mv.notes)
    except LLMUnavailable as e:
        ai_ok = False
        failures.append(f"AI: {e}")
        analyzed = {m: [] for m in config.MARKETS}
    except budget.BudgetExhausted:
        ai_ok = False
        failures.append("Kuota AI rapat pagi hari ini habis")
        analyzed = {m: [] for m in config.MARKETS}

    # 3. porsi
    capital = float(_safe(lambda: db.get_setting("capital"), None, "Modal") or config.SIM_START_CAPITAL)
    existing_micin = float(_safe(lambda: db.micin_exposure("user"), 0.0, "Paparan micin") or 0.0)
    picks_by_market: dict[str, list[tuple[Pick, Sizing]]] = {}
    fx_by_key: dict[tuple[str, str], float] = {}
    for m in config.MARKETS:
        rows: list[tuple[Pick, Sizing]] = []
        for r in analyzed[m]:
            if r.conviction < config.MIN_CONVICTION:
                continue
            fx = float(fx_usd) if r.asset.quote_ccy == "USD" else 1.0
            s = size_position(capital, r.asset.market, r.asset.tier, r.conviction, r.levels.entry_mid,
                              r.levels.sl, fx)
            pick = Pick(asset=r.asset, style=r.style, levels=r.levels, conviction=r.conviction,
                        risk_pct=s.risk_pct, thesis=r.thesis, bull=r.bull, bear=r.bear,
                        sources=_sources(r.asset, r.fund is not None))
            fx_by_key[r.asset.key] = fx
            rows.append((pick, s))
        picks_by_market[m] = rows
    flat = [x for m in config.MARKETS for x in picks_by_market[m]]
    capped = apply_micin_cap([s for _, s in flat], [p.asset.tier for p, _ in flat], capital, existing_micin)
    it = iter(capped)
    picks_by_market = {m: [(p, next(it)) for p, _ in picks_by_market[m]] for m in config.MARKETS}

    # 4. simpan
    if not dry_run:
        for m in config.MARKETS:
            for p, s in picks_by_market[m]:
                db.insert_recommendation(p, s, fx_at_entry=fx_by_key[p.asset.key],
                                         expires_at=expires_at(p.style, p.asset.market, now),
                                         price_source=prices.price_source(p.asset))
        _safe(lambda: db.snapshot_equity(now.astimezone(WIB).date()), None, "Snapshot ekuitas", failures)

    # 5. laporan
    sim_eq = float(_safe(db.sim_equity, config.SIM_START_CAPITAL, "Ekuitas simulasi") or 0)
    text = format_morning(stance, picks_by_market, failures, sim_eq, ai_ok, notes)
    if not dry_run:
        telegram.send(text)
        _check_heartbeat(now, dry_run)
    return text


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    with runlog.guard("morning"):
        run_morning(datetime.now(timezone.utc))
        log.info("Laporan pagi terkirim")


if __name__ == "__main__":
    main()


