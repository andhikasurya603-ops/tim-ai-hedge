"""Job on-chain (tiap 15 menit; 60 menit saat kuota hampir habis): transfer token → aktivitas dompet → sinyal.

Memantau koin dengan rekomendasi terbuka, posisimu, shortlist hari ini, dan listing baru (7 hari).
Sinyal disimpan sebagai intel `onchain`; dompet tim/whale ke exchange = alert darurat hanya untuk koin yang
direkomendasikan atau kamu pegang.

  python -m hedge.pipeline.onchain [--dry-run]      (log tidak mencetak kode koin, posisi, atau modal)
"""
from __future__ import annotations

import argparse
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from hedge import config, runlog
from hedge.data import prices
from hedge.intel.normalize import IntelItem
from hedge.models import Asset
from hedge.notify import telegram
from hedge.onchain import anomaly, contracts, evm, labels, quota, solana
from hedge.onchain.contracts import EVM_CHAINS
from hedge.onchain.smartmoney import refresh_smart_money
from hedge.report.format import esc, fmt_link
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
PROVIDERS = ("etherscan", "helius")
NEW_LISTING_DAYS = 7
FLASH_PER_DAY = 2
MAX_AI_READS_PER_DAY = 5
MAX_CONTRACT_LOOKUPS = 10  # koin tanpa data kontrak yang dicari ke CoinGecko per run
ROLLING_SCAN_COINS = 15  # koin tambahan bergilir per run di luar shortlist agar cakupan merata
ALERT_COOLDOWN = timedelta(hours=12)
FAIL_ALERT_EVERY = timedelta(hours=6)
EXPLORER = {"ethereum": "https://etherscan.io", "base": "https://basescan.org", "binance-smart-chain": "https://bscscan.com",
            "arbitrum-one": "https://arbiscan.io", "polygon-pos": "https://polygonscan.com", "solana": "https://solscan.io"}
TITLE = {"akumulasi_berulang": "akumulasi berulang oleh satu dompet",
         "distribusi_berulang": "distribusi berulang oleh satu dompet",
         "dompet_baru_serempak": "dompet-dompet baru membeli serempak",
         "dompet_tim_bergerak": "dompet tim memindahkan token",
         "whale_ke_exchange": "whale mengirim token ke exchange"}
EMERGENCY = {"dompet_tim_bergerak", "whale_ke_exchange"}


@dataclass
class OnchainResult:
    coins: int = 0
    activities: int = 0
    signals: int = 0
    alerts: int = 0
    skipped: bool = False
    failures: list[str] = field(default_factory=list)


# ---------- status & peringatan ----------

def _period(provider: str, now: datetime) -> str:
    local = now.astimezone(WIB)
    return local.strftime("%Y-%m-%d") if provider == "etherscan" else local.strftime("%Y-%m")


def _warn_once(key: str, period: str, text: str, dry_run: bool) -> None:
    """Satu peringatan per kunci per periode (hari/bulan WIB)."""
    seen = dict(db.get_setting("onchain_warned") or {})
    if seen.get(key) == period:
        return
    if dry_run:
        log.info("Dry run: peringatan on-chain tidak dikirim")
        return
    telegram.send(text)
    seen[key] = period
    db.set_setting("onchain_warned", seen)


def _report_failures(failures: list[str], now: datetime) -> None:
    try:
        last = db.get_setting("onchain_fail_alert")
        if last and now - datetime.fromisoformat(last) < FAIL_ALERT_EVERY:
            return
        telegram.send("⚠️ Job on-chain berjalan dengan gangguan: " + esc("; ".join(dict.fromkeys(failures)))
                      + ". Job tetap berjalan; peringatan ini maks sekali per 6 jam.")
        db.set_setting("onchain_fail_alert", now.isoformat())
    except Exception as e:  # noqa: BLE001
        log.warning("Laporan gangguan on-chain gagal: %s", type(e).__name__)


# ---------- daftar koin ----------

def _coin_tiers() -> dict[str, str]:
    tiers: dict[str, str] = {s: "MAJOR" for s in config.CRYPTO_MAJORS}
    if hasattr(db, "load_assets"):
        try:
            for a in db.load_assets("CRYPTO") or []:
                tiers[a.symbol.upper()] = a.tier
        except Exception as e:  # noqa: BLE001
            log.info("Muat tier koin gagal: %s", type(e).__name__)
    return tiers


def _allow_alert_cooldown(symbol: str, side: str, value_idr: float, now: datetime, *, save: bool = True) -> bool:
    """Cooldown 12 jam per (koin, arah), kecuali nilainya melonjak ≥ 2x dari alert sebelumnya."""
    raw = db.get_setting("onchain_alert_cd")
    cd = dict(raw) if isinstance(raw, dict) else {}
    fresh: dict[str, dict] = {}
    for k, v in cd.items():
        if not isinstance(v, dict) or not v.get("at"):
            continue
        try:
            at = datetime.fromisoformat(str(v["at"]).replace("Z", "+00:00"))
            if now - at < timedelta(hours=24):
                fresh[k] = v
        except ValueError:
            continue
    key = f"{symbol.upper()}:{side}"
    prev = fresh.get(key)
    if prev:
        at = datetime.fromisoformat(str(prev["at"]).replace("Z", "+00:00"))
        prev_val = float(prev.get("val") or 0.0)
        if now - at < ALERT_COOLDOWN and not (value_idr > 0 and prev_val > 0 and value_idr >= 2.0 * prev_val):
            return False
    fresh[key] = {"at": now.isoformat(), "val": float(value_idr)}
    if save:
        db.set_setting("onchain_alert_cd", fresh)
    return True


def _rolling_coins(base: set[str], now: datetime, *, save: bool = True) -> set[str]:
    """Ambil koin bergilir di luar watchlist/shortlist agar notifikasi tidak berhenti di koin itu-itu saja."""
    pool: set[str] = set()
    if hasattr(db, "all_contracts"):
        try:
            for r in db.all_contracts() or []:
                if r.get("chain") in contracts.SUPPORTED and r.get("monitored", True) is not False and r.get("symbol"):
                    pool.add(str(r["symbol"]).upper())
        except Exception as e:  # noqa: BLE001
            log.info("Daftar kontrak rotasi gagal: %s", type(e).__name__)
    if hasattr(db, "load_assets"):
        try:
            for a in db.load_assets("CRYPTO") or []:
                if a.tier in ("MAJOR", "ALT"):
                    pool.add(a.symbol.upper())
        except Exception as e:  # noqa: BLE001
            log.info("Daftar aset crypto rotasi gagal: %s", type(e).__name__)
    candidates = sorted(pool - base)
    if not candidates:
        return set()
    offset = int(db.get_setting("onchain_scan_offset") or 0) % len(candidates)
    picked = [candidates[(offset + i) % len(candidates)] for i in range(min(ROLLING_SCAN_COINS, len(candidates)))]
    if save:
        db.set_setting("onchain_scan_offset", (offset + len(picked)) % len(candidates))
    return set(picked)


def _watch(now: datetime, *, include_rolling: bool = True, save: bool = True) -> tuple[set[str], set[str]]:
    """(semua koin yang dipantau, koin yang direkomendasikan/dipegang)."""
    held = {s for m, s in db.user_position_keys() if m == "CRYPTO"}
    watch = {s for m, s in (db.watchlist_keys() if hasattr(db, "watchlist_keys") else set()) if m == "CRYPTO"}
    open_ = {r["symbol"] for r in db.open_recommendations() if r.get("market") == "CRYPTO"}
    short = {s for m, s in (db.get_setting("shortlist_today") or []) if m == "CRYPTO"}
    fresh = set()
    for r in db.all_listings():
        live = r.get("live_at")
        if r.get("seeded"):  # koin yang sudah ada saat exchange pertama kali dipantau bukan listing baru
            continue
        if r.get("status") == "aktif" and live and \
                now - datetime.fromisoformat(str(live).replace("Z", "+00:00")) <= timedelta(days=NEW_LISTING_DAYS):
            fresh.add(r["symbol"])
    base = held | watch | open_ | short | fresh
    extra = _rolling_coins(base, now, save=save) if include_rolling else set()
    return base | extra, held | watch | open_


def _contracts(symbols: set[str]) -> list[dict]:
    rows = db.contracts_for(sorted(symbols))
    missing = sorted(symbols - {r["symbol"] for r in rows})[:MAX_CONTRACT_LOOKUPS]
    if missing:
        rows += [c.row() | {"monitored": True} for c in contracts.refresh_contracts(missing)]
    return [r for r in rows if r.get("chain") in contracts.SUPPORTED and r.get("monitored", True) is not False]


def _ensure_pools(c: dict, now: datetime) -> None:
    """Cari kontrak pool DEX sekali sehari per token (DexScreener) supaya pool tidak dihitung sebagai pembeli."""
    key = f"{c['chain']}:{c['address']}"
    done = dict(db.get_setting("onchain_pools_checked") or {})
    today = now.astimezone(WIB).strftime("%Y-%m-%d")
    if done.get(key) == today:
        return
    labels.discover_pools(c["chain"], c["address"])
    done[key] = today
    db.set_setting("onchain_pools_checked", done)


def _market(symbol: str) -> tuple[float | None, float | None, float | None]:
    """(harga terakhir IDR, volume 24 jam dalam unit token, suplai beredar). Suplai di-cache sehari."""
    df = prices.fetch_hourly(Asset(symbol, "CRYPTO", "MICIN"), hours=48)
    price = vol = None
    if df is not None and not df.empty:
        price = float(df["close"].iloc[-1])
        vol = float(df["volume"].tail(24).sum())
    cache = dict(db.get_setting("onchain_supply") or {})
    today = datetime.now(WIB).strftime("%Y-%m-%d")
    hit = cache.get(symbol)
    if hit and hit[0] == today:
        return price, vol, hit[1]
    circ = None
    try:
        from hedge.agents.tokenomics import supply_data

        coin = contracts._coin(symbol)
        circ = supply_data(coin).get("circulating") if coin else None
    except Exception as e:  # noqa: BLE001
        log.info("Suplai beredar gagal: %s", type(e).__name__)
    cache[symbol] = [today, circ]
    try:
        db.set_setting("onchain_supply", cache)
    except Exception as e:  # noqa: BLE001
        log.info("Simpan cache suplai gagal: %s", type(e).__name__)
    return price, vol, circ


def _wallet_age(chain: str, address: str, now: datetime) -> timedelta | None:
    """Umur dompet EVM dari transaksi pertamanya (Etherscan, 1 unit kuota, di-cache di tabel wallets).
    Solana / tidak diketahui → None (tidak dianggap dompet baru)."""
    if chain not in EVM_CHAINS or not os.environ.get("ETHERSCAN_API_KEY"):
        return None
    try:
        quota.check("etherscan", allow_near=True)
        with httpx.Client() as c:
            rows = evm._call(c, {"chainid": EVM_CHAINS[chain], "module": "account", "action": "txlist",
                                 "address": address, "startblock": 0, "endblock": 99_999_999, "page": 1,
                                 "offset": 1, "sort": "asc"})
    except Exception as e:  # noqa: BLE001
        log.info("Umur dompet gagal: %s", type(e).__name__)
        return None
    if not rows:
        return None
    first = datetime.fromtimestamp(int(rows[0]["timeStamp"]), tz=timezone.utc)
    if labels.label_of(chain, address) is None:
        try:
            db.upsert_wallet(chain, address, "lainnya", first_seen=first, notes="umur dari transaksi pertama")
        except Exception as e:  # noqa: BLE001
            log.info("Simpan dompet gagal: %s", type(e).__name__)
    return now - first


# ---------- transfer ----------

def _defer_cursor(st: dict, chain: str, key: str, value: str, dry_run: bool) -> None:
    """Kursor baru disimpan setelah aktivitas koin itu berhasil disimpan (lihat run_onchain)."""
    if not dry_run:
        st.setdefault("cursors", []).append((chain, key, value))


def _commit_cursors(st: dict) -> None:
    for chain, key, value in st.pop("cursors", []):
        db.set_cursor(chain, key, value)


def _evm(c: dict, now: datetime, slow: bool, st: dict, dry_run: bool) -> list[quota.Transfer]:
    chain, addr = c["chain"], c["address"]
    cid = EVM_CHAINS[chain]
    cur = db.get_cursor(chain, addr)
    use_rpc = st.get("etherscan_out") or not os.environ.get("ETHERSCAN_API_KEY")
    if not os.environ.get("ETHERSCAN_API_KEY"):
        _warn_once("kunci:etherscan", _period("etherscan", now),
                   "⚠️ ETHERSCAN_API_KEY belum di-set: pemantauan on-chain EVM memakai RPC publik gratis "
                   "(lebih lambat, riwayat lebih pendek). Lihat runbook A.7.", dry_run)
    if not use_rpc:
        try:
            start = int(cur) if cur else evm.initial_block(cid, now)
            out, nxt = evm.evm_transfers(cid, addr, start, allow_near=slow)
            _defer_cursor(st, chain, addr, str(nxt), dry_run)
            return out
        except quota.QuotaExhausted:
            st["etherscan_out"] = True
            _warn_once("habis:etherscan", _period("etherscan", now),
                       "⚠️ Kuota Etherscan hari ini habis: pemantauan on-chain EVM pindah ke RPC publik gratis "
                       "sampai kuota pulih besok 00.00 WIB.", dry_run)
        except quota.UnsupportedChain:
            pass  # jaringan di luar free tier Etherscan → coba RPC publik
    try:
        start = int(cur) if cur else evm.rpc_initial_block(chain, now)
        out, nxt = evm.rpc_transfers(chain, addr, start, decimals=c.get("decimals"))
    except quota.UnsupportedChain:
        if not dry_run:
            db.set_contract_monitored(c["symbol"], chain, False)  # "tidak terpantau"
        return []
    _defer_cursor(st, chain, addr, str(nxt), dry_run)
    return out


def _sol(c: dict, now: datetime, slow: bool, st: dict, dry_run: bool) -> list[quota.Transfer]:
    if st.get("helius_out"):
        return []
    if not os.environ.get("HELIUS_API_KEY"):
        _warn_once("kunci:helius", _period("etherscan", now),
                   "⚠️ HELIUS_API_KEY belum di-set: koin Solana tidak terpantau on-chain (lihat runbook).", dry_run)
        st["helius_out"] = True
        return []
    try:
        out, nxt = solana.solana_transfers(c["address"], db.get_cursor("solana", c["address"]), now=now,
                                           allow_near=slow)
    except quota.QuotaExhausted:
        st["helius_out"] = True
        _warn_once("habis:helius", _period("helius", now),
                   "⚠️ Kuota Helius bulan ini habis: pemantauan koin Solana berhenti sampai awal bulan depan.", dry_run)
        return []
    if nxt:
        _defer_cursor(st, "solana", c["address"], nxt, dry_run)
    return out


# ---------- sinyal → intel & alert ----------

def _intel(sym: str, s: anomaly.Signal, important: bool, now: datetime) -> IntelItem:
    chain = s.chain or "ethereum"
    path = "account" if chain == "solana" else "address"
    first = sorted(s.addresses)[0]
    neg = s.kind in EMERGENCY or s.kind == "distribusi_berulang"
    return IntelItem(kind="onchain", source="onchain", source_market="CRYPTO",
                     source_url=f"{EXPLORER.get(chain, EXPLORER['ethereum'])}/{path}/{first}?sinyal={s.kind}&tgl={now.astimezone(WIB):%Y%m%d}",
                     title=f"{sym}: {TITLE[s.kind]}", summary=s.summary, published_at=now, assets=[("CRYPTO", sym)],
                     importance="tinggi" if neg and important else "sedang",
                     direction="negatif" if neg else "positif",
                     data={"jenis": s.kind, "alamat": s.addresses[:10], "kekuatan": round(s.strength, 4), "chain": chain})


def _ask_onchain_read(payload: dict) -> tuple[str, str]:
    import json
    from typing import Literal
    from pydantic import BaseModel
    from hedge.agents import budget, roles
    from hedge.agents.llm import ask_json

    class _OnchainOut(BaseModel):
        pola: Literal["akumulasi", "distribusi", "transfer_biasa", "belum_jelas"]
        ringkasan: str

    with budget.job("intel"):
        res = ask_json(roles.load_prompt("onchain_read"),
                       json.dumps(payload, ensure_ascii=False, default=str), _OnchainOut)
    return res.pola, res.ringkasan.strip()


def read_anomaly_ai(sym: str, sig: anomaly.Signal, *, smart_present: bool, now: datetime) -> str | None:
    """Backlog #5: bacaan AI pola transfer (akumulasi/distribusi/transfer biasa) untuk anomali non-kilat."""
    today = now.astimezone(WIB).strftime("%Y-%m-%d")
    cnt = dict(db.get_setting("onchain_ai_count") or {})
    n = int(cnt.get("n", 0)) if cnt.get("date") == today else 0
    if n >= MAX_AI_READS_PER_DAY:
        return None
    payload = {
        "koin": sym,
        "jenis_sinyal": TITLE.get(sig.kind, sig.kind),
        "jaringan": sig.chain,
        "jumlah_alamat": len(sig.addresses),
        "kekuatan": round(sig.strength, 4),
        "ringkasan_kode": sig.summary,
        "ada_smart_money": smart_present,
    }
    try:
        pola, ringkas = _ask_onchain_read(payload)
    except Exception as e:  # noqa: BLE001
        log.info("Bacaan AI on-chain dilewati: %s", type(e).__name__)
        return None
    db.set_setting("onchain_ai_count", {"date": today, "n": n + 1})
    label = {"akumulasi": "akumulasi", "distribusi": "distribusi",
             "transfer_biasa": "transfer biasa", "belum_jelas": "belum jelas"}.get(pola, pola)
    return f"pola {label}: {ringkas}"


def _maybe_flash(cands: list[tuple[str, anomaly.Signal]], smart_buyers: dict[str, bool], now: datetime) -> set[str]:
    """Rekomendasi kilat dimatikan: rekomendasi hanya dari rapat pagi. Anomali tetap dikabarkan sebagai info."""
    return set()


def _smart_items(moves: list[tuple[str, str, list[str], float, str]], now: datetime,
                 failures: list[str]) -> list[tuple[str, IntelItem]]:
    """Smart money membeli/menjual koin yang tersedia di aplikasimu → (teks alert 🧠/🔴, intel).
    `moves`: [(sym, chain, addrs, total, side)] dengan side 'beli' atau 'jual'."""
    if not moves:
        return []
    from hedge.data import listings

    try:
        venues = listings.crypto_listings().by_symbol
    except Exception as e:  # noqa: BLE001
        failures.append(f"Daftar koin exchange: {type(e).__name__}")
        return []
    out = []
    for sym, chain, addrs, total, side in moves:
        where = venues.get(sym)
        if not where:
            continue
        path = "account" if chain == "solana" else "address"
        url = f"{EXPLORER.get(chain, EXPLORER['ethereum'])}/{path}/{addrs[0]}?sinyal=smart_money_{side}&tgl={now:%Y%m%d}"
        actors = ", ".join(labels.entity_name(chain, a) for a in addrs[:3])
        if len(addrs) > 3:
            actors += f" (+{len(addrs) - 3} lainnya)"
        verb = "membeli (akumulasi)" if side == "beli" else "menjual/distribusi"
        summary = f"{len(addrs)} dompet smart money ({actors}) {verb} {anomaly._amt(total, sym)}"
        it = IntelItem(kind="onchain", source="onchain", source_market="CRYPTO", source_url=url,
                       title=f"{sym}: smart money {side}", summary=summary, published_at=now,
                       assets=[("CRYPTO", sym)],
                       importance="tinggi" if side == "jual" else "sedang",
                       direction="negatif" if side == "jual" else "positif",
                       data={"jenis": f"smart_money_{side}", "alamat": addrs[:10], "chain": chain})
        icon = "🧠" if side == "beli" else "🔴"
        text = (f"{icon} Smart money {verb} <b>{esc(sym)}</b>: {esc(summary)}. Di aplikasi: {esc(', '.join(where))}"
                f" — {fmt_link('jejak on-chain', url)}")
        out.append((text, it))
    return out


def run_onchain(now: datetime, *, dry_run: bool = False) -> OnchainResult:
    from hedge.pipeline.intel import format_alert

    res = OnchainResult()
    f = res.failures
    near = [p for p in PROVIDERS if quota.usage_ratio(p) >= quota.NEAR]
    slow = bool(near)
    for p in near:
        _warn_once(f"dekat:{p}", _period(p, now),
                   f"⚠️ Kuota {'Etherscan' if p == 'etherscan' else 'Helius'} hampir habis (≥ 80%): pemantauan "
                   "on-chain diturunkan ke tiap 60 menit sampai kuota pulih.", dry_run)
    if slow and now.minute >= 15:  # mode hemat: hanya run pertama tiap jam yang bekerja
        res.skipped = True
        return res

    if not dry_run:
        try:
            if refresh_smart_money(now) is not None:
                labels.reset_cache()
        except Exception as e:  # noqa: BLE001
            f.append(f"Daftar smart money: {type(e).__name__}")

    symbols, important = _watch(now, include_rolling=not slow, save=not dry_run)
    if not symbols:
        return res
    tiers = _coin_tiers()
    try:
        cs = _contracts(symbols)
    except Exception as e:  # noqa: BLE001
        f.append(f"Data kontrak: {type(e).__name__}")
        cs = []
    st: dict = {}
    signals: list[tuple[str, anomaly.Signal]] = []
    smart: dict[str, bool] = {}
    smart_moves: list[tuple[str, str, list[str], float, str, float]] = []  # koin, chain, dompet, jumlah, beli/jual, nilai_idr
    by_sym: dict[str, list[dict]] = {}
    for c in cs:
        by_sym.setdefault(c["symbol"], []).append(c)
    res.coins = len(by_sym)
    for sym, lst in sorted(by_sym.items()):
        st.pop("cursors", None)  # kursor koin sebelumnya yang gagal disimpan tidak terbawa
        try:
            transfers: list[quota.Transfer] = []
            for c in lst:
                try:
                    _ensure_pools(c, now)
                except Exception as e:  # noqa: BLE001
                    log.info("Pool DEX gagal: %s", type(e).__name__)
                try:  # satu jaringan gagal tidak menggugurkan jaringan lain koin yang sama
                    transfers += (_sol(c, now, slow, st, dry_run) if c["chain"] == "solana"
                                  else _evm(c, now, slow, st, dry_run))
                except Exception as e:  # noqa: BLE001
                    f.append(f"Jaringan on-chain {c['chain']}: {type(e).__name__}")
            acts = anomaly.classify(transfers, labels.label_of, symbol=sym)
            price, vol, circ = _market(sym)
            for a in acts:
                a.value_idr = a.amount * price if price else None
            if acts and not dry_run:
                res.activities += db.insert_activity([a.row() for a in acts])
            _commit_cursors(st)  # baru maju setelah aktivitas tersimpan
            hist = [anomaly.Activity.from_row(r) for r in db.activity(sym, now - timedelta(hours=24))]
            seen = {(a.chain, a.tx_hash, a.address) for a in hist}
            allacts = hist + [a for a in acts if (a.chain, a.tx_hash, a.address) not in seen]
            tier = tiers.get(sym.upper(), "ALT")
            min_val = config.ONCHAIN_MIN_VALUE_IDR.get(tier, config.ONCHAIN_MIN_VALUE_IDR["ALT"])
            min_share = config.ONCHAIN_MIN_SHARE.get(tier, 0.03)
            sig = anomaly.detect(sym, allacts, vol, circ, now=now, labels=labels.label_of,
                                 wallet_age=lambda ch, ad: _wallet_age(ch, ad, now), who=labels.entity_name,
                                 price_idr=price, min_value_idr=min_val, min_share_of_volume=min_share)
            smart[sym] = any(a.direction == "beli" and labels.label_of(a.chain, a.address) == "smart_money"
                             for a in allacts)
            sm_new = [a for a in acts if a.direction == "beli" and labels.label_of(a.chain, a.address) == "smart_money"]
            if sm_new:
                tot = sum(a.amount for a in sm_new)
                val_idr = tot * price if price else 0.0
                smart_moves.append((sym, sm_new[0].chain, sorted({a.address for a in sm_new}), tot, "beli", val_idr))
            sm_sell = [a for a in acts if a.direction in ("jual", "ke_exchange")
                       and labels.label_of(a.chain, a.address) == "smart_money"]
            if sm_sell:
                tot = sum(a.amount for a in sm_sell)
                val_idr = tot * price if price else 0.0
                smart_moves.append((sym, sm_sell[0].chain, sorted({a.address for a in sm_sell}), tot, "jual", val_idr))
            signals += [(sym, s) for s in sig]
        except Exception as e:  # noqa: BLE001  — satu koin gagal tidak menghentikan koin lain
            f.append(f"Koin on-chain: {type(e).__name__}")
    res.signals = len(signals)

    items = [(sym, s, _intel(sym, s, sym in important, now)) for sym, s in signals]
    sm_items = _smart_items([(s, c, a, t, sd) for s, c, a, t, sd, _ in smart_moves], now, f)
    sm_val = {(s, sd): val for s, _, _, _, sd, val in smart_moves}
    if dry_run:
        for sym, s, it in items:
            print(format_alert(it, [sym], it.summary, emergency=s.kind in EMERGENCY and sym in important))
        for text, _ in sm_items:
            print(text)
        return res
    if sm_items:
        new_sm = {it.hash for it in db.upsert_intel([it for _, it in sm_items])}
        for text, it in sm_items:
            if it.hash in new_sm:
                sym_sm = it.assets[0][1] if it.assets else ""
                side_sm = "beli" if (it.data or {}).get("jenis") == "smart_money_beli" else "jual"
                if not _allow_alert_cooldown(sym_sm, f"smart_{side_sm}", sm_val.get((sym_sm, side_sm), 0.0), now):
                    continue
                try:
                    telegram.send(text)
                    res.alerts += 1
                except Exception as e:  # noqa: BLE001
                    f.append(f"Kirim alert smart money: {type(e).__name__}")
    new = {it.hash for it in db.upsert_intel([it for _, _, it in items])} if items else set()
    fresh = [(sym, s) for sym, s, it in items if it.hash in new]
    flashed: set[str] = set()
    try:
        flashed = _maybe_flash(fresh, smart, now) or set()
    except Exception as e:  # noqa: BLE001
        f.append(f"Rapat kilat on-chain: {type(e).__name__}")
    local_h = now.astimezone(WIB).hour
    quiet = local_h >= 22 or local_h < 6
    for sym, s, it in items:
        if it.hash not in new:
            continue
        emergency = s.kind in EMERGENCY
        if emergency and sym not in important:
            continue  # dompet tim / whale ke exchange pada koin lain: cukup jadi intel
        if not emergency and quiet:
            continue  # sinyal non-darurat malam hari (22.00-06.00 WIB): masuk ringkasan pagi saja
        if not (emergency and sym in important):
            if not _allow_alert_cooldown(sym, s.kind, s.value_idr, now):
                continue
        text = format_alert(it, [sym], it.summary, emergency=emergency)
        if sym not in flashed:
            ai_note = read_anomaly_ai(sym, s, smart_present=bool(smart.get(sym)), now=now)
            if ai_note:
                text += f"\n🧠 <i>Bacaan on-chain AI ({esc(ai_note)})</i>"
        try:
            telegram.send(text)
            res.alerts += 1
        except Exception as e:  # noqa: BLE001
            f.append(f"Kirim alert on-chain: {type(e).__name__}")
    if f:
        _report_failures(f, now)
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    now = datetime.now(timezone.utc)
    if a.dry_run:
        r = run_onchain(now, dry_run=True)
        print(f"on-chain: {r.coins} koin, {r.signals} sinyal, dilewati={r.skipped}, gagal: {r.failures}")
        return
    with runlog.guard("onchain"):
        r = run_onchain(now)
        log.info("on-chain: %d koin, %d aktivitas baru, %d sinyal, %d alert", r.coins, r.activities, r.signals,
                 r.alerts)


if __name__ == "__main__":
    main()
