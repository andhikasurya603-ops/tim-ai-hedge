"""Pemantau listing tiap 10 menit: koin baru aktif → rapat kilat; delist → alert ke pemegang.

Jalankan: python -m hedge.pipeline.listing [--dry-run]   (log tidak mencetak posisi atau modal)
"""
from __future__ import annotations

import argparse
import logging
from datetime import datetime, timedelta, timezone

from hedge import runlog
from hedge.data import listings
from hedge.intel.normalize import IntelItem
from hedge.listing.watcher import ListingChange, diff_listings
from hedge.notify import telegram
from hedge.report.format import esc
from hedge.store import db

log = logging.getLogger(__name__)

FLASH_DEDUP = timedelta(hours=24)
FALLBACK_ALERT_EVERY = timedelta(hours=6)
FLASH_KEY = "listing_flash_sent"
FALLBACK_KEY = "listing_fallback_alert"
SUSPECT_KEY = "listing_suspect_alert"
SILENT_NEW_EXCHANGES = frozenset({"Triv"})  # koin baru tetap disimpan di DB, tapi tanpa notif Telegram
EXCHANGE_URL = {"Tokocrypto": "https://www.tokocrypto.com/id/markets", "Pintu": "https://pintu.co.id/market",
                "Triv": "https://triv.co.id/id/markets", "FLOQ": "https://floq.co.id/pasar"}


def announcements(now: datetime) -> dict[str, set[str]]:
    """Pengumuman listing exchange lokal. Halamannya tidak bisa dibaca script (Fase 2), jadi kosong; koin baru
    terdeteksi saat muncul di daftar pasar."""
    return {}


def _run_flash(market: str, symbol: str, reason: str) -> None:
    from hedge.listing.flash import run_flash

    run_flash(market, symbol, reason)


def _per_exchange(cl: listings.CryptoListings) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {ex: set() for ex in listings.EXCHANGES}
    for sym, exs in cl.by_symbol.items():
        for ex in exs:
            out.setdefault(ex, set()).add(sym.upper())
    return out


def _row(c: ListingChange, now: datetime) -> dict:
    r = {"exchange": c.exchange, "symbol": c.symbol, "status": c.to_status, "missing_runs": c.missing_runs,
         "seeded": c.seeded}
    if c.transition:
        r[{"aktif": "live_at", "delist": "delisted_at", "diumumkan": "announced_at"}[c.to_status]] = now
    if c.to_status == "diumumkan":
        r["source_url"] = EXCHANGE_URL.get(c.exchange)
    return r


def _fallback_warning(live: dict[str, bool], now: datetime) -> None:
    sent = dict(db.get_setting(FALLBACK_KEY) or {})
    due = []
    for ex in listings.EXCHANGES:
        if live.get(ex):
            continue
        last = sent.get(ex)
        if last and now - datetime.fromisoformat(last) < FALLBACK_ALERT_EVERY:
            continue
        due.append(ex)
        sent[ex] = now.isoformat()
    if due:
        telegram.send(f"⚠️ Daftar koin {esc(', '.join(due))} gagal diambil; pemantau listing exchange itu dijeda "
                      "(data cadangan tidak dipakai untuk mendeteksi listing atau delist).")
        db.set_setting(FALLBACK_KEY, sent)


def _suspect_warning(suspect: set[str], now: datetime) -> None:
    """Daftar koin exchange tiba-tiba kehilangan banyak koin: status tidak diubah, beri tahu maks. tiap 6 jam."""
    sent = dict(db.get_setting(SUSPECT_KEY) or {})
    due = [ex for ex in sorted(suspect)
           if not sent.get(ex) or now - datetime.fromisoformat(sent[ex]) >= FALLBACK_ALERT_EVERY]
    if not due:
        return
    telegram.send(f"⚠️ Daftar koin {esc(', '.join(due))} tiba-tiba kehilangan banyak koin sekaligus. Dianggap gangguan "
                  "ambil data: status listing/delist exchange itu tidak diubah sampai daftarnya normal lagi.")
    for ex in due:
        sent[ex] = now.isoformat()
    db.set_setting(SUSPECT_KEY, sent)


def _flash_new(changes: list[ListingChange], prev: dict, now: datetime) -> None:
    """Alert info koin baru tersedia di aplikasi (tanpa entry/TP/SL; rekomendasi hanya di rapat pagi)."""
    active_before = {sym for (_, sym), r in prev.items() if r.get("status") == "aktif"}
    sent = dict(db.get_setting(FLASH_KEY) or {})
    sent = {s: t for s, t in sent.items() if now - datetime.fromisoformat(t) < FLASH_DEDUP}
    try:
        for c in changes:
            if c.seeded or not c.transition or c.to_status != "aktif":
                continue
            if c.exchange in SILENT_NEW_EXCHANGES:
                continue
            if c.symbol in active_before or c.symbol in sent:
                continue  # sudah bisa dibeli di aplikasi lain / sudah dikabari 24 jam terakhir
            telegram.send(f"🆕 Koin baru di {esc(c.exchange)}: <b>{esc(c.symbol)}</b> — sudah bisa dibeli; "
                          "akan dinilai di rapat pagi bila layak.")
            sent[c.symbol] = now.isoformat()
    finally:
        db.set_setting(FLASH_KEY, sent)


def _delist(c: ListingChange, per_ex: dict[str, set[str]], live: dict[str, bool], rows: dict) -> None:
    """Alert pemegang; venue tersisa → perbarui venues rekomendasi; tidak ada → monitor menutup rekomendasi."""
    remaining = sorted(ex for ex in listings.EXCHANGES if ex != c.exchange and (
        (live.get(ex) and c.symbol in per_ex.get(ex, set()))
        or (not live.get(ex) and (rows.get((ex, c.symbol)) or {}).get("status") == "aktif")))
    key = ("CRYPTO", c.symbol)
    held = key in db.user_position_keys()
    recs = [r for r in db.open_recommendations() if (r["market"], r["symbol"]) == key]
    if remaining:
        if recs:
            db.set_rec_venues("CRYPTO", c.symbol, remaining)
        if held or recs:
            telegram.send(f"⚠️ <b>{esc(c.symbol)}</b> dihapus dari {esc(c.exchange)}. Masih bisa diperdagangkan di "
                          f"{esc(', '.join(remaining))}.")
        return
    if recs:
        db.force_exit("CRYPTO", c.symbol, "delist")
    if held or recs:
        telegram.send(f"🚨 <b>{esc(c.symbol)}</b> delist dari {esc(c.exchange)} dan tidak ada lagi di aplikasimu "
                      "(Tokocrypto, FLOQ, Triv, Pintu). Segera tinjau posisimu"
                      + ("; rekomendasi terbuka ditutup sebagai kedaluwarsa." if recs else "."))


def run_listing(now: datetime, *, dry_run: bool = False) -> list[ListingChange]:
    cl = listings.crypto_listings()
    per_ex = _per_exchange(cl)
    prev = {(r["exchange"], r["symbol"]): r for r in db.all_listings()}
    suspect: set[str] = set()
    changes = diff_listings(prev, per_ex, cl.live, announcements(now), suspect=suspect)
    if dry_run:
        return [c for c in changes if c.transition]
    if changes:
        db.upsert_listings([_row(c, now) for c in changes])
    rows = {**prev, **{(c.exchange, c.symbol): {"status": c.to_status} for c in changes}}
    announced = [c for c in changes if c.transition and c.to_status == "diumumkan" and not c.seeded]
    if announced:
        db.upsert_intel([IntelItem(kind="fakta_resmi", source=f"listing_{c.exchange.lower()}", source_market="CRYPTO",
                                   source_url=f"{EXCHANGE_URL.get(c.exchange, '')}?diumumkan={c.symbol}",
                                   title=f"{c.symbol} diumumkan akan listing di {c.exchange}", published_at=now,
                                   assets=[("CRYPTO", c.symbol)],
                                   data={"jenis": "listing_diumumkan", "exchange": c.exchange})
                         for c in announced])
    _flash_new(changes, prev, now)
    for c in changes:
        if c.transition and c.to_status == "delist" and not c.seeded:
            _delist(c, per_ex, cl.live, rows)
    _fallback_warning(cl.live, now)
    if suspect:
        _suspect_warning(suspect, now)
    return [c for c in changes if c.transition]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    now = datetime.now(timezone.utc)
    if a.dry_run:
        ch = run_listing(now, dry_run=True)
        print(f"listing: {len(ch)} perubahan: " + ", ".join(f"{c.exchange}:{c.symbol}→{c.to_status}" for c in ch))
        return
    with runlog.guard("listing"):
        ch = run_listing(now)
        log.info("listing: %d perubahan status", len(ch))


if __name__ == "__main__":
    main()
