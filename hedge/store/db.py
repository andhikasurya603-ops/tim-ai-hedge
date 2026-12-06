"""Akses Supabase (service key). Semua tabel ber-RLS tanpa policy."""
from __future__ import annotations

import os

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from hedge.config import QUOTE_CCY, Market
from hedge.models import Asset, Pick, Sizing

if TYPE_CHECKING:
    from hedge.rules import Rules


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


def watchlist_keys() -> set[tuple[str, str]]:
    """Daftar pantauan pribadi dari `settings.watchlist` (`[[market, symbol], ...]`)."""
    raw = get_setting("watchlist")
    if not isinstance(raw, list):
        return set()
    out: set[tuple[str, str]] = set()
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) == 2 and item[0] and item[1]:
            out.add((str(item[0]).upper(), str(item[1]).upper()))
    return out


def insert_check_history(row: dict) -> str | None:
    """Simpan hasil terstruktur /cek ke `check_history` (terpisah dari `recommendations`)."""
    rows = client().table("check_history").insert(row).execute().data
    return rows[0]["id"] if rows else None


def recent_check_history(limit: int = 50) -> list[dict]:
    return (client().table("check_history").select("*")
            .order("created_at", desc=True).limit(limit).execute().data)


# ---------- riwayat alert sentimen (Backlog #8/#9) ----------

def record_sentiment_alert(*, market: str, symbol: str, direction: str, score: float,
                           price_at_alert: float | None, alerted_at: datetime) -> None:
    client().table("sentiment_alert_history").insert({
        "market": market, "symbol": symbol, "direction": direction, "score": score,
        "price_at_alert": price_at_alert, "alerted_at": alerted_at.isoformat(),
    }).execute()


def unevaluated_sentiment_alerts(before: datetime) -> list[dict]:
    return (client().table("sentiment_alert_history").select("*")
            .eq("evaluated", False).lte("alerted_at", before.isoformat())
            .order("alerted_at").limit(200).execute().data)


def update_sentiment_alert_eval(alert_id: str, patch: dict) -> None:
    client().table("sentiment_alert_history").update(patch).eq("id", alert_id).execute()


def recent_evaluated_sentiment_alerts(since: datetime) -> list[dict]:
    return (client().table("sentiment_alert_history").select("*")
            .eq("evaluated", True).gte("alerted_at", since.isoformat())
            .order("alerted_at", desc=True).limit(500).execute().data)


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


def rules_row(version: int | None = None) -> dict | None:
    """Baris tabel `rules` (`None` = versi terbaru)."""
    q = client().table("rules").select("version,params")
    q = q.eq("version", version) if version is not None else q.order("version", desc=True).limit(1)
    rows = q.execute().data
    return rows[0] if rows else None


def insert_recommendation(pick: Pick, sizing: Sizing, *, fx_at_entry: float, expires_at: datetime,
                          price_source: str, rules: "Rules | None" = None, origin: str = "morning") -> str:
    """`rules` = aturan yang dipakai menghitung level (None = versi terbaru); versinya disimpan di `rule_version`."""
    from hedge.rules import load_rules

    rules = rules or load_rules()
    lv = pick.levels
    row = {
        "market": pick.asset.market, "symbol": pick.asset.symbol, "tier": pick.asset.tier, "style": pick.style,
        "origin": origin,
        "venues": pick.asset.venues, "quote_ccy": pick.asset.quote_ccy or QUOTE_CCY[pick.asset.market],
        "fx_at_entry": fx_at_entry,
        "entry_low": lv.entry_low, "entry_high": lv.entry_high, "sl": lv.sl, "tp1": lv.tp1, "tp2": lv.tp2,
        "rr": lv.rr, "atr": lv.atr, "trail_mult": rules.sl_atr_mult[pick.style], "rule_version": rules.version,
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




# ---------- intel (Fase 2) ----------

def _intel_row(it) -> dict:
    return {
        "kind": it.kind, "source": it.source, "source_market": it.source_market, "source_url": it.source_url,
        "hash": it.hash, "title": it.title[:1000], "summary": (it.summary or "")[:4000],
        "published_at": it.published_at.isoformat() if it.published_at else None,
        "fetched_at": it.fetched_at.isoformat(), "credibility": it.credibility,
        "independent_sources": it.independent_sources, "importance": it.importance, "direction": it.direction,
        "data": it.data, "story_id": it.story_id, "alerted": it.alerted,
    }


def _item_from_row(r: dict, assets: list[tuple[str, str]] | None = None):
    from hedge.intel.normalize import IntelItem

    fields = {k: r.get(k) for k in IntelItem.model_fields if k in r and r.get(k) is not None}
    if fields.get("credibility") is not None:
        fields["credibility"] = float(fields["credibility"])
    return IntelItem(**fields, assets=assets or [])


def upsert_intel(items: list) -> list:
    """Simpan item yang hash-nya belum ada. Mengembalikan hanya item baru (dengan `id` terisi)."""
    uniq: dict[str, Any] = {}
    for it in items:
        uniq.setdefault(it.hash, it)
    if not uniq:
        return []
    existing: set[str] = set()
    hashes = list(uniq)
    for i in range(0, len(hashes), 200):
        rows = client().table("intel_items").select("hash").in_("hash", hashes[i : i + 200]).execute().data
        existing |= {r["hash"] for r in rows}
    new = [it for h, it in uniq.items() if h not in existing]
    if not new:
        return []
    inserted = client().table("intel_items").upsert([_intel_row(it) for it in new], on_conflict="hash",
                                                   ignore_duplicates=True).execute().data
    ids = {r["hash"]: r["id"] for r in inserted}
    out = []
    links = []
    for it in new:
        if it.hash not in ids:
            continue  # disisipkan proses lain di antara cek dan insert
        it.id = ids[it.hash]
        out.append(it)
        links += [{"intel_id": it.id, "market": m, "symbol": s} for m, s in dict.fromkeys(it.assets)]
    if links:
        client().table("intel_assets").upsert(links).execute()
    return out


def intel_for(market: str, symbol: str, days: int = 7) -> list:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    links = (client().table("intel_assets").select("intel_id").eq("market", market).eq("symbol", symbol)
             .execute().data)
    ids = [r["intel_id"] for r in links]
    out = []
    for i in range(0, len(ids), 200):
        rows = (client().table("intel_items").select("*").in_("id", ids[i : i + 200])
                .or_(f"published_at.gte.{since},and(published_at.is.null,fetched_at.gte.{since})").execute().data)
        out += [_item_from_row(r, [(market, symbol)]) for r in rows]
    out.sort(key=lambda it: it.published_at or it.fetched_at, reverse=True)
    return out


def mark_alerted(ids: list[str]) -> None:
    for i in range(0, len(ids), 200):
        client().table("intel_items").update({"alerted": True}).in_("id", ids[i : i + 200]).execute()


# ---------- tesis ----------

def get_thesis(market: str, symbol: str) -> dict | None:
    rows = client().table("theses").select("*").eq("market", market).eq("symbol", symbol).execute().data
    return rows[0] if rows else None


def save_thesis(market: str, symbol: str, body: dict, invalidation: list, reason: str, sources: list) -> int:
    cur = get_thesis(market, symbol)
    version = (cur["version"] + 1) if cur else 1
    client().table("theses").upsert({"market": market, "symbol": symbol, "version": version, "body": body,
                                     "invalidation": invalidation, "updated_at": _now()}).execute()
    client().table("thesis_history").insert({"market": market, "symbol": symbol, "version": version, "body": body,
                                             "change_reason": reason, "sources": sources, "at": _now()}).execute()
    return version


# ---------- katalis ----------

def upsert_catalysts(rows: list[dict]) -> None:
    clean = [{k: (v.isoformat() if isinstance(v, date) else v) for k, v in r.items()} for r in rows]
    for i in range(0, len(clean), 500):
        client().table("catalysts").upsert(clean[i : i + 500], on_conflict="date,market,symbol,kind,title",
                                           ignore_duplicates=True).execute()


def catalysts_between(d1: date, d2: date, keys: set[tuple[str, str]] | None = None) -> list[dict]:
    rows = (client().table("catalysts").select("*").gte("date", d1.isoformat()).lte("date", d2.isoformat())
            .order("date").execute().data)
    if keys is not None:
        rows = [r for r in rows if (r["market"], r["symbol"]) in keys]
    return rows


def recent_intel(hours: int = 48) -> list:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    out, start = [], 0
    while True:
        rows = (client().table("intel_items").select("*").gte("fetched_at", since).order("fetched_at")
                .range(start, start + 999).execute().data)
        out += [_item_from_row(r) for r in rows]
        if len(rows) < 1000:
            return out
        start += 1000


def update_stories(items: list) -> None:
    for it in items:
        if it.id:
            client().table("intel_items").update({"story_id": it.story_id,
                                                  "independent_sources": it.independent_sources}).eq("id", it.id).execute()


# ---------- reputasi sumber ----------

def seed_reputation(priors: dict[str, float]) -> None:
    rows = [{"source": s, "prior": p} for s, p in priors.items()]
    if rows:
        client().table("source_reputation").upsert(rows, on_conflict="source", ignore_duplicates=True).execute()


def source_reputation() -> dict[str, dict]:
    rows = client().table("source_reputation").select("*").execute().data
    return {r["source"]: {"prior": float(r["prior"]), "hits": r["hits"], "misses": r["misses"]} for r in rows}


def existing_hashes(hashes: list[str]) -> set[str]:
    out: set[str] = set()
    for i in range(0, len(hashes), 200):
        rows = client().table("intel_items").select("hash").in_("hash", hashes[i : i + 200]).execute().data
        out |= {r["hash"] for r in rows}
    return out


def user_position_keys() -> set[tuple[str, str]]:
    return {(p["market"], p["symbol"]) for p in _open_positions("user")}


def thesis_keys() -> set[tuple[str, str]]:
    return {(r["market"], r["symbol"]) for r in client().table("theses").select("market,symbol").execute().data}


def thesis_triggered(market: str, symbol: str, version: int, reason: str) -> bool:
    rows = (client().table("thesis_history").select("id").eq("market", market).eq("symbol", symbol)
            .eq("version", version).eq("change_reason", reason).limit(1).execute().data)
    return bool(rows)


def log_thesis_trigger(market: str, symbol: str, version: int, body: dict, reason: str, detail: str) -> None:
    client().table("thesis_history").insert({"market": market, "symbol": symbol, "version": version, "body": body,
                                             "change_reason": reason, "sources": [detail], "at": _now()}).execute()


def user_positions() -> list[dict]:
    return _open_positions("user")


# ---------- on-chain & listing (Fase 3) ----------

def _iso(v: Any) -> Any:
    return v.isoformat() if isinstance(v, (datetime, date)) else v


def insert_activity(rows: list[dict]) -> int:
    """Simpan aktivitas dompet; transaksi yang sudah ada (chain, tx_hash, address, symbol) diabaikan. Return jumlah baru."""
    seen, clean = set(), []
    for r in rows:
        k = (r["chain"], r["tx_hash"], r["address"], r["symbol"])
        if k not in seen:
            seen.add(k)
            clean.append({k2: _iso(v) for k2, v in r.items()})
    added = 0
    for i in range(0, len(clean), 500):
        res = (client().table("wallet_activity").upsert(clean[i : i + 500], on_conflict="chain,tx_hash,address,symbol",
                                                        ignore_duplicates=True).execute())
        added += len(res.data or [])
    return added


def activity(symbol: str, since: datetime) -> list[dict]:
    out, start = [], 0
    while True:
        rows = (client().table("wallet_activity").select("*").eq("symbol", symbol).gte("at", since.isoformat())
                .order("at").range(start, start + 999).execute().data)
        out += rows
        if len(rows) < 1000:
            return out
        start += 1000


def upsert_listings(rows: list[dict]) -> None:
    """Upsert per (exchange, symbol). Kolom yang tidak disebut di baris tetap (tidak ditimpa).

    Baris dikelompokkan menurut susunan kolomnya (satu permintaan per 500 baris sekelompok), supaya kolom yang
    tidak disebut tidak terisi null oleh baris lain dalam permintaan yang sama."""
    now = _now()
    groups: dict[frozenset, list[dict]] = {}
    for r in rows:
        row = {k: _iso(v) for k, v in r.items()} | {"updated_at": now}
        groups.setdefault(frozenset(row), []).append(row)
    for batch in groups.values():
        for i in range(0, len(batch), 500):
            client().table("listings").upsert(batch[i : i + 500], on_conflict="exchange,symbol").execute()


def listing_status(exchange: str, symbol: str) -> dict | None:
    rows = client().table("listings").select("*").eq("exchange", exchange).eq("symbol", symbol).execute().data
    return rows[0] if rows else None


def all_listings() -> list[dict]:
    out, start = [], 0
    while True:
        rows = (client().table("listings").select("*")
                .order("exchange").order("symbol").range(start, start + 999).execute().data or [])
        out += rows
        if len(rows) < 1000:
            return out
        start += 1000


def upsert_wallet(chain: str, address: str, label: str, *, score: float | None = None,
                  first_seen: datetime | None = None, notes: str | None = None) -> None:
    row: dict[str, Any] = {"chain": chain, "address": address, "label": label, "updated_at": _now()}
    if score is not None:
        row["score"] = score
    if notes is not None:
        row["notes"] = notes
    existing = (client().table("wallets").select("first_seen").eq("chain", chain).eq("address", address)
                .execute().data)
    if not existing:
        row["first_seen"] = _iso(first_seen) if first_seen else _now()
    client().table("wallets").upsert(row, on_conflict="chain,address").execute()


def save_health(h: dict) -> None:
    client().table("coin_health").upsert({k: _iso(v) for k, v in h.items()}, on_conflict="symbol").execute()


def get_health(symbol: str) -> dict | None:
    rows = client().table("coin_health").select("*").eq("symbol", symbol).execute().data
    return rows[0] if rows else None


def save_contracts(rows: list[dict]) -> None:
    rows = [r | {"updated_at": _now()} for r in rows]
    for i in range(0, len(rows), 500):
        client().table("token_contracts").upsert(rows[i : i + 500], on_conflict="symbol,chain").execute()


def contracts_for(symbols: list[str]) -> list[dict]:
    if not symbols:
        return []
    return client().table("token_contracts").select("*").in_("symbol", list(symbols)).execute().data


def all_contracts() -> list[dict]:
    """Semua kontrak token tersimpan di `token_contracts` untuk rotasi pemantauan on-chain."""
    return client().table("token_contracts").select("*").limit(1000).execute().data


def set_contract_monitored(symbol: str, chain: str, monitored: bool) -> None:
    (client().table("token_contracts").update({"monitored": monitored, "updated_at": _now()})
     .eq("symbol", symbol).eq("chain", chain).execute())


def wallet_labels() -> dict[tuple[str, str], str]:
    out, start = {}, 0
    while True:
        rows = (client().table("wallets").select("chain,address,label").range(start, start + 999).execute().data)
        out.update({(r["chain"], r["address"]): r["label"] for r in rows})
        if len(rows) < 1000:
            return out
        start += 1000


def take_onchain(provider: str, n: int = 1) -> bool:
    return bool(client().rpc("take_onchain", {"provider": provider, "n": n}).execute().data)


def get_cursor(chain: str, key: str) -> str | None:
    rows = (client().table("onchain_cursors").select("last_block_or_sig").eq("chain", chain)
            .eq("address_or_mint", key).execute().data)
    return rows[0]["last_block_or_sig"] if rows else None


def set_cursor(chain: str, key: str, value: str) -> None:
    client().table("onchain_cursors").upsert({"chain": chain, "address_or_mint": key, "last_block_or_sig": value,
                                              "updated_at": _now()}, on_conflict="chain,address_or_mint").execute()


def force_exit(market: str, symbol: str, reason: str) -> None:
    """Tandai rekomendasi terbuka untuk ditutup monitor (mis. delist) di harga terakhir."""
    (client().table("recommendations").update({"force_exit_reason": reason}).eq("market", market)
     .eq("symbol", symbol).in_("status", list(OPEN_STATUSES)).execute())


def set_rec_venues(market: str, symbol: str, venues: list[str]) -> None:
    (client().table("recommendations").update({"venues": venues}).eq("market", market).eq("symbol", symbol)
     .in_("status", list(OPEN_STATUSES)).execute())


def activity_since(since: datetime) -> list[dict]:
    """Semua aktivitas dompet sejak `since` (untuk skor smart money mingguan)."""
    out, start = [], 0
    while True:
        rows = (client().table("wallet_activity").select("*").gte("at", since.isoformat()).order("at")
                .range(start, start + 999).execute().data)
        out += rows
        if len(rows) < 1000:
            return out
        start += 1000


# ---------- Fase 4: atribusi, disiplin, reputasi ----------

FINISHED_STATUSES = ("tp2", "trailing", "sl", "kedaluwarsa")


def insert_opinions(rec_id: str, ops: list) -> None:
    rows = [{"rec_id": rec_id, "agent": o.agent, "stance": o.stance, "score": o.score, "notes": o.notes or None}
            for o in ops]
    if rows:
        client().table("agent_opinions").upsert(rows, on_conflict="rec_id,agent").execute()


def finished_recs(since: datetime) -> list[dict]:
    """Rekomendasi yang selesai (tp2/trailing/sl/kedaluwarsa) sejak `since`."""
    return (client().table("recommendations")
            .select("id,market,symbol,tier,style,status,status_at,fill_price,sl,tp1,tp2,rule_version,conviction,thesis")
            .in_("status", list(FINISHED_STATUSES)).gte("status_at", _iso(since)).execute().data)


def rec_events(rec_ids: list[str]) -> dict[str, list[tuple[str, float]]]:
    out: dict[str, list[tuple[str, float]]] = {i: [] for i in rec_ids}
    for i in range(0, len(rec_ids), 200):
        rows = (client().table("events").select("rec_id,kind,price,at,id").in_("rec_id", rec_ids[i:i + 200])
                .is_("position_id", "null").order("at").order("id").execute().data)
        for r in rows:
            out[r["rec_id"]].append((r["kind"], float(r["price"]) if r["price"] is not None else float("nan")))
    return out


def opinions_for(rec_ids: list[str]) -> dict[str, list]:
    from hedge.audit.attribution import Opinion

    out: dict[str, list] = {i: [] for i in rec_ids}
    for i in range(0, len(rec_ids), 200):
        rows = (client().table("agent_opinions").select("rec_id,agent,stance,score,notes")
                .in_("rec_id", rec_ids[i:i + 200]).execute().data)
        for r in rows:
            out[r["rec_id"]].append(Opinion(r["agent"], r["stance"], r["score"], r["notes"] or ""))
    return out


def user_positions_since(since: datetime) -> list[dict]:
    """Posisi user yang masih terbuka atau ditutup sejak `since`."""
    return (client().table("positions").select("*").eq("source", "user")
            .or_(f"status.neq.ditutup,closed_at.gte.{_iso(since)}").execute().data)


def recs_by_ids(ids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 200):
        for r in client().table("recommendations").select("*").in_("id", ids[i:i + 200]).execute().data:
            out[r["id"]] = r
    return out


def position_events(position_ids: list[str]) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {i: [] for i in position_ids}
    for i in range(0, len(position_ids), 200):
        rows = (client().table("events").select("position_id,kind,at").in_("position_id", position_ids[i:i + 200])
                .order("at").execute().data)
        for r in rows:
            out[r["position_id"]].append((r["kind"], r["at"]))
    return out


def rumors_unscored(since: datetime) -> list[dict]:
    """Rumor sejak `since` yang belum dinilai untuk reputasi sumber."""
    rows = (client().table("intel_items").select("id,source,direction,published_at,intel_assets(market,symbol)")
            .eq("kind", "rumor").gte("published_at", _iso(since)).is_("data->>reputasi", "null")
            .order("published_at").limit(1000).execute().data)
    return [{"id": r["id"], "source": r["source"], "direction": r["direction"], "published_at": r["published_at"],
             "assets": [(a["market"], a["symbol"]) for a in r.get("intel_assets") or []]} for r in rows]


def official_for(market: str, symbol: str, start: datetime, end: datetime) -> list[dict]:
    return (client().table("intel_items").select("direction,published_at,intel_assets!inner(market,symbol)")
            .eq("kind", "fakta_resmi").eq("intel_assets.market", market).eq("intel_assets.symbol", symbol)
            .gte("published_at", _iso(start)).lte("published_at", _iso(end)).order("published_at")
            .execute().data)


def add_reputation(source: str, hits: int, misses: int) -> None:
    rows = client().table("source_reputation").select("*").eq("source", source).execute().data
    cur = rows[0] if rows else {"source": source, "hits": 0, "misses": 0}
    client().table("source_reputation").upsert({**cur, "hits": int(cur["hits"]) + hits,
                                                 "misses": int(cur["misses"]) + misses}).execute()


def mark_rumor_scored(intel_id: str, verdict: str) -> None:
    rows = client().table("intel_items").select("data").eq("id", intel_id).execute().data
    data = (rows[0].get("data") if rows else None) or {}
    client().table("intel_items").update({"data": {**data, "reputasi": verdict}}).eq("id", intel_id).execute()


def insert_proposal(params_diff: dict, rationale: str, backtest: dict, base_version: int | None = None) -> str:
    """Simpan usulan aturan berstatus `menunggu` (dihitung dari aturan `base_version`); kembalikan id-nya."""
    return client().table("rule_proposals").insert(
        {"params_diff": params_diff, "rationale": rationale, "backtest": backtest,
         "base_version": base_version}).execute().data[0]["id"]


def expire_proposals(before: datetime) -> int:
    """Tandai `kedaluwarsa` usulan `menunggu` yang dibuat sebelum `before`. Kembalikan jumlahnya."""
    now = _iso(datetime.now(timezone.utc))
    rows = (client().table("rule_proposals").update({"status": "kedaluwarsa", "decided_at": now})
            .eq("status", "menunggu").lt("created_at", _iso(before)).execute().data)
    return len(rows)


def equity_since(start: date) -> list[dict]:
    """Snapshot ekuitas harian sejak `start`, urut tanggal."""
    return (client().table("equity_snapshots").select("date,sim_equity,user_value")
            .gte("date", start.isoformat()).order("date").execute().data)
