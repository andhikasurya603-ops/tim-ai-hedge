"""Daftarkan daftar perintah bot ke Telegram (`setMyCommands`) supaya muncul otomatis saat mengetik `/`."""
from __future__ import annotations

from pathlib import Path


def _load_dotenv() -> None:
    import os

    env = Path(__file__).resolve().parents[1] / ".env"
    if not env.exists():
        return
    for raw in env.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> None:
    _load_dotenv()
    from hedge.notify.telegram import BOT_COMMANDS, set_my_commands

    set_my_commands()
    print(f"Berhasil mendaftarkan {len(BOT_COMMANDS)} perintah ke menu Telegram.")


if __name__ == "__main__":
    main()
