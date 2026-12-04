"""Kirim pesan Telegram (parse_mode HTML), dipecah di batas baris."""
from __future__ import annotations

import os
import time

import httpx

LIMIT = 4096


def split_message(text: str, limit: int = LIMIT) -> list[str]:
    """Pecah di batas baris; baris yang lebih panjang dari limit dipotong keras. '\n'.join(hasil) == text
    kecuali ada potongan keras (potongan keras digabung tanpa pemisah)."""
    parts: list[str] = []
    cur: str | None = None
    for line in text.split("\n"):
        while len(line) > limit:
            if cur is not None:
                parts.append(cur)
                cur = None
            parts.append(line[:limit])
            line = line[limit:]
        if cur is None:
            cur = line
        elif len(cur) + 1 + len(line) <= limit:
            cur += "\n" + line
        else:
            parts.append(cur)
            cur = line
    if cur is not None:
        parts.append(cur)
    return parts


def send(text: str, client: httpx.Client | None = None, chat_id: str | None = None,
         reply_markup: dict | None = None) -> None:
    """`reply_markup` (mis. inline keyboard) hanya dipasang di potongan terakhir."""
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = chat_id or os.environ["TELEGRAM_CHAT_ID"]
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        chunks = split_message(text)
        for i, chunk in enumerate(chunks):
            body = {"chat_id": chat, "text": chunk, "parse_mode": "HTML", "disable_web_page_preview": True}
            if reply_markup is not None and i == len(chunks) - 1:
                body["reply_markup"] = reply_markup
            for attempt in range(3):
                r = client.post(f"https://api.telegram.org/bot{token}/sendMessage", json=body)
                if r.status_code == 429 and attempt < 2:
                    time.sleep(int(r.json().get("parameters", {}).get("retry_after", 3)))
                    continue
                if r.status_code != 200:
                    raise RuntimeError(f"Telegram sendMessage gagal: HTTP {r.status_code}")
                break
    finally:
        if own:
            client.close()


CAPTION_LIMIT = 1024


def send_photo(png: bytes, caption: str, client: httpx.Client | None = None, chat_id: str | None = None) -> None:
    """Kirim gambar PNG dengan keterangan (parse_mode HTML, dipotong ke 1024 karakter)."""
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat = chat_id or os.environ["TELEGRAM_CHAT_ID"]
    own = client is None
    client = client or httpx.Client(timeout=60)
    try:
        for attempt in range(3):
            r = client.post(f"https://api.telegram.org/bot{token}/sendPhoto",
                            data={"chat_id": chat, "caption": caption[:CAPTION_LIMIT], "parse_mode": "HTML"},
                            files={"photo": ("kurva.png", png, "image/png")})
            if r.status_code == 429 and attempt < 2:
                time.sleep(int(r.json().get("parameters", {}).get("retry_after", 3)))
                continue
            if r.status_code != 200:
                raise RuntimeError(f"Telegram sendPhoto gagal: HTTP {r.status_code}")
            break
    finally:
        if own:
            client.close()
