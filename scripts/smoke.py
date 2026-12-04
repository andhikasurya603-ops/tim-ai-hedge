"""Uji asap lokal.

  python scripts/smoke.py --dry-run            # laporan pagi dengan data nyata, tanpa kirim Telegram & tanpa tulis DB
  python scripts/smoke.py --dry-run --cek BBCA  # /cek satu aset, dicetak ke layar
  python scripts/smoke.py --dry-run --phase 2   # job intel + ringkasan sore + briefing malam (kering)
  python scripts/smoke.py --dry-run --phase 3   # pemantau listing + on-chain + cek kesehatan PEPE (kering)
  python scripts/smoke.py --dry-run --phase 4   # backtest 3 bulan (sampel 30) + rapor mingguan (kering)
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load_env(path: Path = ROOT / ".env") -> None:
    """Muat .env lokal (tanpa menimpa variabel yang sudah ada). Nilai kunci tidak pernah dicetak."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    if os.environ.get("SUPABASE_URL"):
        os.environ.setdefault("IDX_RELAY_URLS", os.environ["SUPABASE_URL"].rstrip("/") + "/functions/v1/idx-relay")


_load_env()

from hedge.agents.llm import CALLS  # noqa: E402
from hedge.pipeline.check import run_check  # noqa: E402
from hedge.pipeline.evening import run_afternoon, run_night  # noqa: E402
from hedge.pipeline.intel import run_intel  # noqa: E402
from hedge.pipeline.morning import run_morning  # noqa: E402


def smoke_phase3() -> None:
    """Listing, on-chain, dan cek kesehatan dengan data nyata (kering: tanpa Telegram, kursor tidak disimpan)."""
    from hedge.onchain import quota
    from hedge.pipeline.listing import run_listing
    from hedge.pipeline.onchain import run_onchain
    from hedge.risk.health import check_health, health_lines
    from hedge.store import db

    now = datetime.now(timezone.utc)
    changes = run_listing(now, dry_run=True)
    seeds: dict[str, int] = {}
    for c in changes:
        if c.seeded:
            seeds[c.exchange] = seeds.get(c.exchange, 0) + 1
    real = [c for c in changes if not c.seeded]
    print(f"== listing: {len(real)} perubahan; seed pertama kali per exchange: {seeds or '-'}")
    for c in real[:20]:
        print(f"   {c.exchange} {c.symbol}: {c.from_status or '-'} -> {c.to_status}")
    r = run_onchain(now, dry_run=True)
    print(f"== onchain: {r.coins} koin dipantau, {r.activities} aktivitas, {r.signals} sinyal, {r.alerts} alert"
          f"{' (dilewati: mode hemat kuota)' if r.skipped else ''}")
    print(f"   gangguan: {r.failures or '-'}")
    for p in ("etherscan", "helius"):
        print(f"   kuota {p}: {quota.usage_ratio(p) * 100:.1f}% anggaran terpakai")
    try:
        print(f"   onchain_used: {db.get_setting('onchain_used')}")
    except Exception as e:  # noqa: BLE001
        print(f"   onchain_used tidak terbaca: {type(e).__name__}")
    h = check_health("PEPE")
    print("== cek kesehatan PEPE ==")
    for line in health_lines(h):
        print(line)


def smoke_phase4() -> None:
    """Backtest kecil dengan aturan terbaru dan rapor mingguan kering (tanpa Telegram, tanpa tulis DB)."""
    import time

    from hedge.backtest.engine import run_backtest
    from hedge.backtest.report import format_backtest
    from hedge.pipeline.weekly import run_weekly
    from hedge.rules import load_rules

    rules = load_rules()
    t0 = time.monotonic()
    res = run_backtest(rules, ["IDX", "US", "CRYPTO"], months=3, universe_sample=30)
    print(f"== backtest selesai dalam {time.monotonic() - t0:.0f} detik ==")
    print(format_backtest(res))
    print("\n== rapor mingguan (kering) ==")
    print(run_weekly(datetime.now(timezone.utc), dry_run=True))
    print(f"\n[panggilan AI per provider: {dict(CALLS)}]")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", required=True, help="wajib: tidak kirim, tidak tulis DB")
    ap.add_argument("--cek", metavar="SIMBOL")
    ap.add_argument("--market", default=None)
    ap.add_argument("--mode", default="cek", help="dengan --cek: cek | whale | berita | whitepaper | bandingkan")
    ap.add_argument("--phase", type=int, default=1, choices=(1, 2, 3, 4))
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.phase == 4 and not a.cek:
        smoke_phase4()
        return
    if a.phase == 3 and not a.cek:
        smoke_phase3()
        return
    if a.phase == 2 and not a.cek:
        now = datetime.now(timezone.utc)
        r = run_intel(now, dry_run=True)
        kinds = len(r.by_source)
        print(f"== intel: {r.new} item baru dari {kinds} sumber {r.by_source}")
        print(f"   sumber gagal: {r.failures or '-'}")
        print(f"   {'OK' if kinds >= 3 else 'KURANG'}: target minimal 3 sumber")
        sore = run_afternoon(now, dry_run=True)
        day = now.replace(hour=9, minute=30)
        for _ in range(7):  # belum ada data hari ini (mis. pagi/akhir pekan): pakai hari bursa terakhir
            if sore:
                break
            day -= timedelta(days=1)
            sore = run_afternoon(day, dry_run=True)
            if sore:
                print(f"\n(ringkasan sore hari ini belum ada; memakai {day.date().isoformat()})")
        print("\n== ringkasan sore ==\n" + (sore or "(dilewati: tidak ada hari bursa dalam 7 hari)"))
        print("\n== briefing malam ==\n" + run_night(now, dry_run=True))
        print(f"\n[panggilan AI per provider: {dict(CALLS)}]")
        return
    if a.cek and a.mode != "cek":
        from hedge.pipeline.tasks import run_task

        text = run_task(a.mode, a.cek, a.market, dry_run=True)
    elif a.cek:
        text = run_check(a.cek, a.market, dry_run=True)
    else:
        text = run_morning(datetime.now(timezone.utc), dry_run=True)
    print(text)
    print(f"\n[panggilan AI per provider: {dict(CALLS)}]")


if __name__ == "__main__":
    main()
