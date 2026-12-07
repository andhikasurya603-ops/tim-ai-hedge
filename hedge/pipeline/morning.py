"""Laporan pagi: universe → harga → pemindai → tim AI → level & porsi → simpan → Telegram.

Jalankan: python -m hedge.pipeline.morning   (log tidak pernah mencetak isi laporan/modal)
"""
from __future__ import annotations


import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from hedge import config, runlog
from hedge.agents import budget, roles, thesis
from hedge.agents.llm import LLMUnavailable
from hedge.analysis import crypto_mood, fundamentals, hunters, macro, scanner, screener
from hedge.audit import attribution
from hedge.data import dexboost, prices, universe
from hedge.intel import catalysts, rotation, symbol_news
from hedge.models import Asset, Pick, Sizing
from hedge.notify import telegram
from hedge.report.format import FLAG_TEXT, MARKET_NAME, format_listing_micin, format_morning, format_whale
from hedge.risk.levels import compute_levels
from hedge.risk.sizing import apply_micin_cap, apply_total_risk_cap, drawdown_scale, open_risk_idr, size_position
from hedge.store import db
from hedge.whale import stocks

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
NY = ZoneInfo("America/New_York")
SESSION_END = {"IDX": (WIB, time(16, 15)), "US": (NY, time(16, 0))}
HEARTBEAT_MAX_AGE = timedelta(minutes=10)
CATALYST_REPORT_DAYS = 7
CATALYST_AGENT_DAYS = 14
CATALYST_REPORT_MAX = 15
MAX_PICKS_PER_SECTOR = 2
_ORIG_SCANNER_SHORTLIST = scanner.shortlist


# ---------- batas waktu ----------

def add_trading_days(d: date, n: int, market: str = "IDX") -> date:
    from hedge.data.calendars import add_trading_days as _add

    return _add(d, n, market=market)


def _next_trading_day(d: date, market: str = "IDX") -> date:
    from hedge.data.calendars import next_trading_day as _next

    return _next(d, market=market)


def expires_at(style: str, market: str, now: datetime) -> datetime:
    """harian: akhir sesi (crypto 24 jam); swing: maks 3 minggu (15 hari bursa / 21 hari crypto); investasi: 90 hari."""
    if style == "investasi":
        return now + timedelta(days=90)
    if market == "CRYPTO":
        return now + (timedelta(hours=24) if style == "harian" else timedelta(days=21))
    tz, close = SESSION_END[market]
    local = now.astimezone(tz)
    day = _next_trading_day(local.date(), market)
    if day == local.date() and local.time() >= close:
        day = _next_trading_day(day + timedelta(days=1), market)
    if style == "swing":
        day = min(add_trading_days(day, 15, market), local.date() + timedelta(days=21))
    return datetime.combine(day, close, tzinfo=tz).astimezone(timezone.utc)


# ---------- helper ----------

def _safe(fn, default, what: str, failures: list[str] | None = None):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", what, type(e).__name__)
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


def _sources(asset: Asset, has_fund: bool, has_tok: bool = False) -> list[str]:
    src = [prices.price_source(asset), "Makro: Yahoo Finance & CoinGecko", "Analisis: tim AI (Gemini/Groq)"]
    if has_fund:
        src.insert(1, "Fundamental: Yahoo Finance")
    if has_tok:
        src.insert(1, "Tokenomics: CoinGecko & whitepaper")
    return src


def _rotation_brief(rows) -> dict:
    """Ringkasan rotasi untuk AI: nama kelompok terkuat dan terlemah (kinerja relatif 5 & 20 hari + kuadran RRG)."""
    rows = sorted(rows, key=lambda r: r.score, reverse=True)
    pick = lambda rs: [{"nama": r.name, "relatif_5h_pct": round(r.rel5, 2),  # noqa: E731
                        "relatif_20h_pct": None if r.rel20 is None else round(r.rel20, 2),
                        **({"kuadran_rrg": r.quadrant} if getattr(r, "quadrant", None) else {})} for r in rs]
    return {"menguat": pick(rows[:3]), "melemah": pick(rows[-3:]) if len(rows) > 3 else []}


def _cat_rows(cats: list, today: date, days: int, keys: set | None = None) -> list[dict]:
    """Katalis dalam `days` hari; keys=None → semua; selain itu katalis makro + aset di keys."""
    end = today + timedelta(days=days)
    return [c.row() for c in cats if today <= c.date <= end
            and (keys is None or c.symbol is None or (c.market, c.symbol) in keys)]


def _merge_stored_catalysts(fresh: list, stored_rows: list[dict]) -> list:
    """Katalis segar + katalis yang sudah tersimpan di DB (mis. dari job intel sebelumnya), tanpa dobel."""
    def ident(c) -> tuple:
        return (c.date, c.market, c.symbol, c.kind, c.title.strip().lower())

    out, seen = list(fresh), {ident(c) for c in fresh}
    for r in stored_rows:
        try:
            c = catalysts.Catalyst(**{k: r.get(k) for k in ("date", "market", "symbol", "kind", "title",
                                                             "source_url", "data")})
        except ValueError:
            continue
        if ident(c) not in seen:
            seen.add(ident(c))
            out.append(c)
    return sorted(out, key=lambda c: c.date)


def _update_theses(picks_by_market: dict, analyzed: dict, intel_by: dict, cats: list, today: date) -> None:
    """Perbarui tesis tiap pilihan pagi (anggaran "morning"). Kuota habis → berhenti, tidak menggagalkan job."""
    by_key = {r.asset.key: r for m in analyzed for r in analyzed[m]}
    for m in config.MARKETS:
        for pick, _ in picks_by_market.get(m) or []:
            key = pick.asset.key
            r = by_key.get(key)
            inputs = thesis.ThesisInputs(
                tech=r.tech.model_dump() if r else None, fund=r.fund.model_dump() if r and r.fund else None,
                tokenomics=r.tokenomics if r else None, intel=thesis.intel_brief(intel_by.get(key, [])),
                catalysts=thesis.catalyst_brief(_cat_rows([c for c in cats if (c.market, c.symbol) == key],
                                                          today, 30)))
            try:
                thesis.update_thesis(key[0], key[1], inputs, job="morning", reason="rekomendasi pagi")
            except (budget.BudgetExhausted, LLMUnavailable) as e:
                log.warning("Pembaruan tesis berhenti: %s", type(e).__name__)
                return
            except Exception as e:  # noqa: BLE001
                log.warning("Satu tesis gagal diperbarui: %s", type(e).__name__)


# ---------- pipeline ----------

LISTING_HOURS = 24
WHALE_SIGNALS = 5


def _ts(v) -> datetime | None:
    if not v:
        return None
    return v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _listing_section(now: datetime, micin: list[str], failures: list[str] | None = None) -> list[str]:
    """Listing baru (bukan seed) dalam 24 jam di aplikasi pengguna, dengan status cek kesehatan tersimpan."""
    since = now - timedelta(hours=LISTING_HOURS)
    by_sym: dict[str, dict] = {}
    for r in db.all_listings():
        if r.get("seeded") or r.get("status") == "delist":
            continue
        at = max([t for t in (_ts(r.get("live_at")), _ts(r.get("announced_at"))) if t], default=None)
        if at is None or at < since:
            continue
        cur = by_sym.setdefault(r["symbol"], {"symbol": r["symbol"], "exchanges": [], "status": "diumumkan",
                                              "source_url": None})
        cur["exchanges"].append(r["exchange"])
        if r.get("status") == "aktif":
            cur["status"] = "aktif"
        cur["source_url"] = cur["source_url"] or r.get("source_url")
    rows = sorted(by_sym.values(), key=lambda x: x["symbol"])
    health = {}
    for r in rows:
        h = _safe(lambda s=r["symbol"]: db.get_health(s), None, "Kesehatan koin")
        if h is not None:
            health[r["symbol"]] = h
    syms = sorted({r["symbol"] for r in rows} | set(micin))
    boosted = _safe(lambda: dexboost.boosted_symbols(db.contracts_for(syms), dexboost.boosted()), [],
                    "Boost DexScreener", failures) if syms else []
    return format_listing_micin(rows, health, micin, boosted=boosted)


def _whale_section(now: datetime, dry_run: bool) -> list[str]:
    """Sinyal on-chain terkuat 24 jam (akumulasi/distribusi), pelaku KSEI/Form 4, dan net asing BEI."""
    from hedge.pipeline.intel import ownership_flow_note

    recent = _safe(lambda: db.recent_intel(24), [], "Intel whale") or []
    onchain_items = [it for it in recent if it.kind == "onchain"]
    onchain_items.sort(key=lambda it: float((it.data or {}).get("kekuatan") or 0), reverse=True)
    signals = [{"title": it.title, "url": it.source_url, "note": it.summary} for it in onchain_items[:WHALE_SIGNALS]]
    actors = []
    for it in recent:
        note = ownership_flow_note(it)
        if note:
            sym = ", ".join(s for _, s in it.assets[:2])
            actors.append({"text": f"{sym}: {note}" if sym else note, "src": it.source, "url": it.source_url})
        if len(actors) >= WHALE_SIGNALS:
            break
    day, buys, sells = _safe(lambda: stocks.top_foreign(now, save=not dry_run), None, "Net asing BEI") or (None, [], [])
    return format_whale(signals, buys=buys, sells=sells, day=day, actors=actors)


def active_markets_for(now: datetime, session: str = "pagi") -> tuple[str, ...]:
    """Tentukan pasar aktif berdasarkan sesi jadwal (`pagi`, `idx_sore`, `us_malam`) dan hari WIB."""
    is_weekend = now.astimezone(WIB).weekday() >= 5
    if session == "idx_sore":
        return () if is_weekend else ("IDX",)
    if session == "us_malam":
        return ("CRYPTO",) if is_weekend else ("US", "CRYPTO")
    return ("CRYPTO",) if is_weekend else config.MARKETS


def run_morning(now: datetime, *, dry_run: bool = False, session: str = "pagi") -> str:
    failures: list[str] = []
    notes: list[str] = []
    active_markets = active_markets_for(now, session=session)
    if not active_markets:
        return ""

    # 1. universe → harga → shortlist
    warnings: list[str] = []
    loaders = {
        "IDX": lambda: universe.idx_universe(cache_loader=lambda: db.load_assets("IDX"), warnings=warnings),
        "US": lambda: universe.us_universe(warnings=warnings),
        "CRYPTO": lambda: universe.crypto_universe(warnings=warnings),
    }
    assets_by_market: dict[str, list[Asset]] = {}
    for m in active_markets:
        assets_by_market[m] = _safe(loaders[m], [], f"{MARKET_NAME[m]}: daftar aset", failures)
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
    user_keys = _safe(db.user_position_keys, set(), "Daftar posisi pengguna") or set()
    blocked_keys = set(open_keys) | set(user_keys)
    benchmarks: dict = {}
    if ("CRYPTO", "BTC") in frames:
        benchmarks["CRYPTO"] = frames[("CRYPTO", "BTC")]
    if ("US", "SPY") in frames:
        benchmarks["US"] = frames[("US", "SPY")]
    if "IDX" in active_markets:
        idx_bm = _safe(prices.fetch_idx_benchmark, None, "Indeks acuan IHSG")
        if idx_bm is not None:
            benchmarks["IDX"] = idx_bm

    hints_by_market: dict[str, dict[str, str]] = {}
    sc_cands: list[screener.ScreenCandidate] = []
    if scanner.shortlist is not _ORIG_SCANNER_SHORTLIST:
        try:
            short = scanner.shortlist(all_assets, frames, blocked_keys, benchmarks=benchmarks or None)
        except TypeError:
            short = scanner.shortlist(all_assets, frames, blocked_keys)
    else:
        sc_cands = screener.shortlist_multi(all_assets, frames, blocked_keys, benchmarks=benchmarks or None)
        short = [(c.asset, c.score) for c in sc_cands]
        for c in sc_cands:
            hints_by_market.setdefault(c.asset.market, {})[c.asset.symbol] = c.strategy
        if "IDX" in active_markets and assets_by_market.get("IDX"):
            # Umpankan kandidat momentum IDX terbaik dari Hunters agar Tim AI ikut menganalisisnya.
            ai_hunters = {"bsjp_hunter", "pocket_pivot", "minervini_vcp", "foreign_hunter", "breakout_hunter", "canslim_id"}
            idx_regime = scanner.market_regime(benchmarks.get("IDX"))
            existing_keys = {a.key for a, _ in short}
            idx_pool = [
                a for a in assets_by_market["IDX"]
                if a.key not in blocked_keys and not (idx_regime == "bear" and a.tier == "L3")
            ]
            h_hits = _safe(
                lambda: hunters.run_hunters(
                    idx_pool, frames, benchmark=benchmarks.get("IDX"),
                    enabled_presets=ai_hunters, fund_fetcher=fundamentals.metrics,
                    as_of=now.astimezone(WIB).date(), limit_per_hunter=5,
                ),
                [], "IDX Momentum Hunters",
            ) or []
            added_h = 0
            for hh in sorted(h_hits, key=lambda x: x.score, reverse=True):
                if added_h >= 3:
                    break
                if hh.asset.key in existing_keys or hh.asset.key not in frames:
                    continue
                df_h = frames[hh.asset.key]
                if compute_levels(df_h, "IDX", hh.asset.tier, "swing") is None and \
                   compute_levels(df_h, "IDX", hh.asset.tier, "harian") is None:
                    continue
                existing_keys.add(hh.asset.key)
                short.append((hh.asset, hh.score))
                hints_by_market.setdefault("IDX", {})[hh.asset.symbol] = hh.hunter_id
                added_h += 1
    if not dry_run:
        _safe(lambda: db.set_setting("shortlist_today", [[a.market, a.symbol] for a, _ in short]), None,
              "Simpan shortlist", failures)

    # 2. konteks intel (tanpa AI): katalis, rotasi, intel 7 hari per kandidat
    today = now.astimezone(WIB).date()
    watch_keys = (_safe(db.watchlist_keys, set(), "Daftar pantauan") or set()) if hasattr(db, "watchlist_keys") else set()
    focus = {a.key for a, _ in short} | set(open_keys) | set(user_keys) | set(watch_keys)
    cats = _safe(lambda: catalysts.collect_catalysts(
        today, 30, focus={k for k in focus if k[0] != "CRYPTO"},
        intel_items=_safe(lambda: db.recent_intel(48), [], "Intel terbaru"),
        crypto_symbols={a.symbol for a in assets_by_market.get("CRYPTO", [])}, failures=failures),
        [], "Kalender katalis", failures) or []
    if not dry_run and cats:
        _safe(lambda: db.upsert_catalysts([c.row() for c in cats]), None, "Simpan katalis", failures)
    cats = _merge_stored_catalysts(cats, _safe(lambda: db.catalysts_between(today, today + timedelta(days=30)),
                                               [], "Katalis tersimpan", failures) or [])
    rot = _safe(lambda: rotation.rotation_snapshot(now), None, "Rotasi", failures)
    if rot is not None:
        failures += rot.failures
    rot_by_market = {"IDX": getattr(rot, "idx", []), "US": getattr(rot, "us", []),
                     "CRYPTO": getattr(rot, "crypto", [])}
    intel_by = {a.key: _safe(lambda a=a: db.intel_for(a.market, a.symbol, days=7), [], "Intel aset") or []
                for a, _ in short}
    _safe(lambda: symbol_news.enrich(intel_by, [a for a, _ in short], now - timedelta(days=7)), None,
          "Berita per aset", failures)
    whale_by = {a.key: _safe(lambda a=a: stocks.whale_view(a.market, a.symbol, now=now, save=not dry_run), None,
                             "Whale") for a, _ in short}

    def context_for(m: str) -> dict:
        keys = [a.key for a, _ in short if a.market == m]
        return {"intel": {k[1]: thesis.intel_brief(intel_by.get(k, []), 8) for k in keys if intel_by.get(k)},
                "katalis": {k[1]: thesis.catalyst_brief(_cat_rows([c for c in cats if (c.market, c.symbol) == k],
                                                                  today, CATALYST_AGENT_DAYS))
                            for k in keys if any((c.market, c.symbol) == k for c in cats)},
                "whale": {k[1]: whale_by[k].data for k in keys if whale_by.get(k) is not None and whale_by[k].data},
                "rotasi": _rotation_brief(rot_by_market[m]) if rot_by_market[m] else None}

    macro_ctx = {"rotasi": {m: _rotation_brief(rows) for m, rows in rot_by_market.items() if rows},
                 "katalis_makro": thesis.catalyst_brief([c for c in _cat_rows(cats, today, CATALYST_AGENT_DAYS)
                                                         if c["symbol"] is None])}
    breadth = {m: scanner.market_breadth(frames, m) for m in active_markets if any(a.market == m for a, _ in short)}
    if breadth:
        macro_ctx["breadth_pasar"] = breadth
    hmm_regimes = {m: scanner.hmm_regime(benchmarks[m]) for m in active_markets if m in benchmarks}
    hmm_regimes = {m: r for m, r in hmm_regimes.items() if r != "netral"}
    if hmm_regimes:
        macro_ctx["rezim_hmm"] = hmm_regimes
    if not dry_run:
        def _rot_rows_json(rows):
            return [
                {"code": r.code, "name": r.name, "ret5": round(r.ret5, 2), "rel5": round(r.rel5, 2),
                 "rel20": None if r.rel20 is None else round(r.rel20, 2),
                 "rs_ratio": getattr(r, "rs_ratio", None), "rs_mom": getattr(r, "rs_mom", None),
                 "quadrant": getattr(r, "quadrant", None)}
                for r in (rows or [])
            ]

        snap_payload = {
            "updated_at": now.isoformat(),
            "source": "morning",
            "candidates": screener.serialize_candidates(sc_cands) if sc_cands else [],
            "breadth": breadth,
            "hmm_regimes": hmm_regimes,
            "rotation": {m: _rot_rows_json(rot_by_market[m]) for m in rot_by_market},
        }
        _safe(lambda: db.set_setting("screener_snapshot", snap_payload), None, "Simpan snapshot screener")

    # 3. tim AI
    snap = _safe(macro.snapshot, {}, "Data makro", failures)
    fx_usd = snap.get("fx_to_idr")
    mood = _safe(crypto_mood.snapshot, None, "Suasana pasar crypto", failures)
    if mood is not None:
        failures += [f"{name}: gagal" for name in mood.failures]
        mood_ai = crypto_mood.as_dict(mood)
        if mood_ai:
            macro_ctx["suasana_crypto"] = mood_ai
    ai_ok = True
    stance = "normal"
    mv = None
    analyzed: dict[str, list] = {m: [] for m in active_markets}
    try:
        with budget.job("morning"):
            mv = roles.macro_view({**snap, **macro_ctx})
            stance = mv.stance
            if not dry_run:
                macro.save_macro_cache(snap, mv, now=now)
            for m in active_markets:
                cands = [(a, frames[a.key]) for a, _ in short if a.market == m]
                if m == "US" and cands and not fx_usd:
                    failures.append("Saham US: kurs USD/IDR gagal, porsi tidak bisa dihitung")
                    continue
                try:
                    analyzed[m] = roles.analyze_market(
                        m, stance, cands, mv.notes, context=context_for(m), notes=notes,
                        benchmark=benchmarks.get(m), strategy_hints=hints_by_market.get(m),
                    )
                except TypeError:
                    analyzed[m] = roles.analyze_market(m, stance, cands, mv.notes, context=context_for(m), notes=notes)
    except LLMUnavailable as e:
        ai_ok = False
        failures.append(f"AI: {e}")
        analyzed = {m: [] for m in active_markets}
    except budget.BudgetExhausted:
        if mv is None:
            ai_ok = False
            failures.append("Kuota AI rapat pagi hari ini habis")
        else:  # hasil pasar yang sudah dianalisis tetap dilaporkan
            done = [MARKET_NAME[m] for m in active_markets if analyzed[m]]
            failures.append("Kuota AI habis di tengah rapat: pasar yang belum selesai dianalisis dilewati"
                            + (f" (selesai: {', '.join(done)})" if done else ""))

    analyzed_by_key = {r.asset.key: r for m in active_markets for r in analyzed[m]}

    # 4. porsi
    capital = float(_safe(lambda: db.get_setting("capital"), None, "Modal") or config.SIM_START_CAPITAL)
    existing_micin = float(_safe(lambda: db.micin_exposure("user"), 0.0, "Paparan micin") or 0.0)
    sim_eq = float(_safe(db.sim_equity, config.SIM_START_CAPITAL, "Ekuitas simulasi") or 0)
    snaps = _safe(lambda: db.equity_since(today - timedelta(days=90)), [], "Riwayat ekuitas") or []
    peak_eq = max([sim_eq] + [float(r["sim_equity"]) for r in snaps if r.get("sim_equity") is not None])
    dd_scale = drawdown_scale(sim_eq, peak_eq)
    if dd_scale < 1.0:
        notes.append("⚠️ Rem drawdown aktif (ekuitas turun ≥ 10% dari puncak): ukuran risiko dipotong setengah.")
    existing_risk = open_risk_idr(_safe(db.user_positions, [], "Risiko posisi terbuka") or [])
    picks_by_market: dict[str, list[tuple[Pick, Sizing]]] = {}
    fx_by_key: dict[tuple[str, str], float] = {}
    min_conv_session = config.FULL_CONVICTION if session != "pagi" else config.MIN_CONVICTION
    max_picks_session = 2 if session != "pagi" else config.MAX_PICKS_PER_DAY
    for m in active_markets:
        rows: list[tuple[Pick, Sizing]] = []
        for r in analyzed[m]:
            if r.conviction < min_conv_session:
                continue
            if r.asset.tier in ("L3", "MICIN") and r.conviction < config.L3_MIN_CONVICTION:
                notes.append(f"{r.asset.symbol} dilewati: aset lapis 3 butuh keyakinan ≥ {config.L3_MIN_CONVICTION}/10")
                continue
            fx = float(fx_usd) if r.asset.quote_ccy == "USD" else 1.0
            s = size_position(capital, r.asset.market, r.asset.tier, r.conviction, r.levels.entry_mid,
                              r.levels.sl, fx, risk_scale=dd_scale)
            links = [(it.title, it.source_url) for it in thesis.top_intel(intel_by.get(r.asset.key, []))
                     if it.source_url][:3]
            exp = expires_at(r.style, r.asset.market, now)
            pick = Pick(asset=r.asset, style=r.style, levels=r.levels, conviction=r.conviction,
                        risk_pct=s.risk_pct, thesis=r.thesis, bull=r.bull, bear=r.bear,
                        sources=_sources(r.asset, r.fund is not None, r.tokenomics is not None), links=links,
                        expires_at=exp)
            fx_by_key[r.asset.key] = fx
            rows.append((pick, s))
        picks_by_market[m] = rows
    flat = [x for m in active_markets for x in picks_by_market[m]]
    # Batas konsentrasi sektor (maks 2 per sektor untuk saham agar risiko tidak menumpuk di satu tema).
    sector_counts: dict[str, int] = {}
    sector_drop: set[tuple[str, str]] = set()
    for p, _ in sorted(
        flat, key=lambda ps: (config.TIER_RANK.get(ps[0].asset.tier, 0), ps[0].conviction, ps[0].levels.rr), reverse=True,
    ):
        if p.asset.market == "CRYPTO":
            continue
        f_info = _safe(lambda p=p: fundamentals.metrics(p.asset.symbol, p.asset.market), {}, "Cek sektor") or {}
        sec = str(f_info.get("sektor") or "").strip()
        if not sec:
            continue
        if sector_counts.get(sec, 0) >= MAX_PICKS_PER_SECTOR:
            sector_drop.add(p.asset.key)
            notes.append(f"{p.asset.symbol} dilewati: batas maks {MAX_PICKS_PER_SECTOR} rekomendasi per sektor ({sec})")
        else:
            sector_counts[sec] = sector_counts.get(sec, 0) + 1
    if sector_drop:
        for m in active_markets:
            picks_by_market[m] = [ps for ps in picks_by_market[m] if ps[0].asset.key not in sector_drop]
        flat = [x for m in active_markets for x in picks_by_market[m]]

    if len(flat) > max_picks_session:
        keep = {
            p.asset.key for p, _ in sorted(
                flat,
                key=lambda ps: (config.TIER_RANK.get(ps[0].asset.tier, 0), ps[0].conviction, ps[0].levels.rr),
                reverse=True,
            )[:max_picks_session]
        }
        for m in active_markets:
            dropped = [p.asset.symbol for p, _ in picks_by_market[m] if p.asset.key not in keep]
            if dropped:
                unit_lbl = "hari" if session == "pagi" else "sesi"
                notes.append(f"{', '.join(dropped)} dilewati: batas maks {max_picks_session} rekomendasi/{unit_lbl}")
            picks_by_market[m] = [ps for ps in picks_by_market[m] if ps[0].asset.key in keep]
        flat = [x for m in active_markets for x in picks_by_market[m]]
    capped = apply_micin_cap([s for _, s in flat], [p.asset.tier for p, _ in flat], capital, existing_micin)
    capped = apply_total_risk_cap(capped, capital, existing_risk)
    it = iter(capped)
    filtered: dict[str, list[tuple[Pick, Sizing]]] = {}
    for m in active_markets:
        kept: list[tuple[Pick, Sizing]] = []
        for p, _ in picks_by_market[m]:
            s = next(it)
            if s.units <= 0:
                reason = FLAG_TEXT.get(s.flag or "", "porsi modal 0")
                notes.append(f"{p.asset.symbol} dilewati: {reason}")
                continue
            kept.append((p, s))
        filtered[m] = kept
    picks_by_market = filtered

    # 5. simpan
    rec_buttons: list[tuple[str, str]] = []
    if not dry_run:
        for m in active_markets:
            for p, s in picks_by_market[m]:
                rec_id = db.insert_recommendation(p, s, fx_at_entry=fx_by_key[p.asset.key],
                                                  expires_at=p.expires_at or expires_at(p.style, p.asset.market, now),
                                                  price_source=prices.price_source(p.asset))
                rec_buttons.append((rec_id, p.asset.symbol))
                an = analyzed_by_key.get(p.asset.key)
                wv = whale_by.get(p.asset.key)
                if an is not None:
                    _safe(lambda rec_id=rec_id, an=an, wv=wv: attribution.write_opinions(
                        rec_id, attribution.opinions_for(an, wv.data if wv is not None else None)),
                        None, "Atribusi agent", failures)
        _safe(lambda: db.snapshot_equity(now.astimezone(WIB).date()), None, "Snapshot ekuitas", failures)

    # 6. laporan (ringkas + tombol 📄 Lengkap per pilihan)
    pick_keys = {p.asset.key for m in active_markets for p, _ in picks_by_market[m]}
    report_cats = _cat_rows(cats, today, CATALYST_REPORT_DAYS, pick_keys | set(open_keys) | set(user_keys))
    micin = [p.asset.symbol for p, _ in picks_by_market.get("CRYPTO", []) if p.asset.tier == "MICIN"]
    text = format_morning(stance, picks_by_market, failures, sim_eq, ai_ok, notes,
                          catalysts=report_cats[:CATALYST_REPORT_MAX], rotation=rot, crypto_mood=mood,
                          listings=_safe(lambda: _listing_section(now, micin, failures), [], "Listing baru", failures),
                          whale=_safe(lambda: _whale_section(now, dry_run), [], "Whale", failures),
                          active_markets=active_markets, compact=True)
    if session != "pagi":
        sess_label = "Sesi Sore IDX (15:15 WIB)" if session == "idx_sore" else "Sesi Malam US & Crypto (20:15 WIB)"
        text = f"<b>🕒 Scan Tambahan · {sess_label}</b>\n\n" + text
    if not dry_run:
        has_picks = any(picks_by_market[m] for m in active_markets)
        if session == "pagi" or has_picks:
            markup = None
            if rec_buttons:
                btns = [{"text": f"📄 Lengkap {sym}", "callback_data": f"rec:{rid}"} for rid, sym in rec_buttons]
                markup = {"inline_keyboard": [btns[i:i + 3] for i in range(0, len(btns), 3)]}
            telegram.send(text, **({"reply_markup": markup} if markup else {}))
        if flat_picks := [p for m in active_markets for p, _ in picks_by_market[m]]:
            if os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"):
                top_pick = max(flat_picks, key=lambda p: (config.TIER_RANK.get(p.asset.tier, 0), p.conviction, p.levels.rr))
                df_top = frames.get(top_pick.asset.key)
                if df_top is not None:
                    try:
                        from hedge.report.chart import render_candlestick

                        png = render_candlestick(top_pick.asset.symbol, top_pick.asset.market, df_top,
                                                 levels=top_pick.levels, style=top_pick.style)
                        if png:
                            telegram.send_photo(
                                png,
                                f"📊 Pilihan utama pagi: <b>{top_pick.asset.symbol}</b> "
                                f"({MARKET_NAME.get(top_pick.asset.market, top_pick.asset.market)}) · "
                                f"keyakinan {top_pick.conviction}/10",
                            )
                    except Exception as e:  # noqa: BLE001
                        log.info("Chart pagi gagal: %s", type(e).__name__)
        _check_heartbeat(now, dry_run)
        _update_theses(picks_by_market, analyzed, intel_by, cats, today)
        from hedge.intel import earnings_result
        _safe(lambda: earnings_result.check_post_earnings(now, focus, dry_run=False), [],
              "Hasil laporan keuangan")
    return text


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="pagi", choices=["pagi", "idx_sore", "us_malam"])
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    job_name = "morning" if args.session == "pagi" else f"session_{args.session}"
    with runlog.guard(job_name):
        run_morning(datetime.now(timezone.utc), session=args.session)
        log.info("Laporan sesi %s selesai", args.session)


if __name__ == "__main__":
    main()


