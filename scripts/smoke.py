"""Uji asap lokal.

  python scripts/smoke.py --dry-run            # laporan pagi dengan data nyata, tanpa kirim Telegram & tanpa tulis DB
  python scripts/smoke.py --dry-run --cek BBCA  # /cek satu aset, dicetak ke layar
  python scripts/smoke.py --dry-run --phase 2   # job intel + ringkasan sore + briefing malam (kering)
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hedge.agents.llm import CALLS  # noqa: E402
from hedge.pipeline.check import run_check  # noqa: E402
from hedge.pipeline.evening import run_afternoon, run_night  # noqa: E402
from hedge.pipeline.intel import run_intel  # noqa: E402
from hedge.pipeline.morning import run_morning  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", required=True, help="wajib: tidak kirim, tidak tulis DB")
    ap.add_argument("--cek", metavar="SIMBOL")
    ap.add_argument("--market", default=None)
    ap.add_argument("--phase", type=int, default=1, choices=(1, 2))
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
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
    if a.cek:
        text = run_check(a.cek, a.market, dry_run=True)
    else:
        text = run_morning(datetime.now(timezone.utc), dry_run=True)
    print(text)
    print(f"\n[panggilan AI per provider: {dict(CALLS)}]")


if __name__ == "__main__":
    main()
