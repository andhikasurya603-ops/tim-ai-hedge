"""Uji asap lokal.

  python scripts/smoke.py --dry-run            # laporan pagi dengan data nyata, tanpa kirim Telegram & tanpa tulis DB
  python scripts/smoke.py --dry-run --cek BBCA  # /cek satu aset, dicetak ke layar
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hedge.agents.llm import CALLS  # noqa: E402
from hedge.pipeline.check import run_check  # noqa: E402
from hedge.pipeline.morning import run_morning  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", required=True, help="wajib: tidak kirim, tidak tulis DB")
    ap.add_argument("--cek", metavar="SIMBOL")
    ap.add_argument("--market", default=None)
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.cek:
        text = run_check(a.cek, a.market, dry_run=True)
    else:
        text = run_morning(datetime.now(timezone.utc), dry_run=True)
    print(text)
    print(f"\n[panggilan AI per provider: {dict(CALLS)}]")


if __name__ == "__main__":
    main()
