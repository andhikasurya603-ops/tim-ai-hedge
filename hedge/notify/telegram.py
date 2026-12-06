"""Kirim pesan Telegram (parse_mode HTML), dipecah di batas baris."""
from __future__ import annotations

import os
import re
import time

import httpx

LIMIT = 4096
_TAG_RE = re.compile(r"<(/?)(b|i|code|u|s|pre|a)(\s[^>]*)?>", re.IGNORECASE)
_ENTITY_RE = re.compile(r"&[a-zA-Z0-9#]+;$")


def _update_stack(stack: list[tuple[str, str]], s: str) -> list[tuple[str, str]]:
    out = list(stack)
    for m in _TAG_RE.finditer(s):
        closing, name = m.group(1) == "/", m.group(2).lower()
        if closing:
            for idx in range(len(out) - 1, -1, -1):
                if out[idx][0] == name:
                    out.pop(idx)
                    break
        else:
            out.append((name, m.group(0)))
    return out


def _close_tags(stack: list[tuple[str, str]]) -> str:
    return "".join(f"</{name}>" for name, _ in reversed(stack))


def _open_tags(stack: list[tuple[str, str]]) -> str:
    return "".join(raw for _, raw in stack)


def _safe_cut(s: str, max_len: int) -> int:
    """Potong tidak di tengah tag HTML (<...>) atau entitas (&...;)."""
    if len(s) <= max_len:
        return len(s)
    cut = max_len
    lt = s.rfind("<", 0, cut)
    gt = s.rfind(">", 0, cut)
    if lt > gt and lt > 0:
        cut = lt
    amp = s.rfind("&", 0, cut)
    semi = s.rfind(";", 0, cut)
    if amp > semi and cut - amp < 12 and amp > 0:
        cut = amp
    return cut if cut > 0 else max_len


def split_message(text: str, limit: int = LIMIT) -> list[str]:
    """Pecah di batas baris tanpa merusak tag HTML atau entitas. Tag yang terbuka lintas potongan ditutup & dibuka lagi."""
    parts: list[str] = []
    cur: str | None = None
    stack: list[tuple[str, str]] = []

    def flush() -> None:
        nonlocal cur, stack
        if cur is None:
            return
        if stack:
            parts.append(cur + _close_tags(stack))
        else:
            parts.append(cur)
        cur = None

    for line in text.split("\n"):
        while True:
            prefix = _open_tags(stack) if cur is None else ""
            if cur is None:
                cand = prefix + line
                cand_stack = _update_stack(stack, line)
                if len(cand) + len(_close_tags(cand_stack)) <= limit:
                    cur = cand
                    stack = cand_stack
                    break
                # baris terlalu panjang: potong aman
                budget_len = max(1, limit - len(prefix) - len(_close_tags(stack)))
                cut = _safe_cut(line, budget_len)
                piece = line[:cut]
                new_stack = _update_stack(stack, piece)
                # pastikan pas termasuk closing tag baru
                while cut > 1 and len(prefix) + len(piece) + len(_close_tags(new_stack)) > limit:
                    cut = _safe_cut(line, cut - 1)
                    piece = line[:cut]
                    new_stack = _update_stack(stack, piece)
                parts.append(prefix + piece + _close_tags(new_stack))
                stack = new_stack
                line = line[cut:]
                if not line:
                    break
            else:
                cand_stack = _update_stack(stack, line)
                if len(cur) + 1 + len(line) + len(_close_tags(cand_stack)) <= limit:
                    cur += "\n" + line
                    stack = cand_stack
                    break
                flush()
    flush()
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


BOT_COMMANDS: list[dict[str, str]] = [
    {"command": "menu", "description": "Daftar semua perintah + perkiraan biayanya (Rp0)"},
    {"command": "cek", "description": "Analisis lengkap pro 3 tahap (±Rp150–280)"},
    {"command": "screen", "description": "Screener multi-strategi + kurasi Kepala Tim (±Rp50–100)"},
    {"command": "posisi", "description": "Daftar posisi terbuka & untung/rugi (Rp0)"},
    {"command": "portofolio", "description": "Tinjauan AI atas seluruh posisi nyata (±Rp50–170)"},
    {"command": "rapor", "description": "Rekam jejak sistem: menang, expectancy R, vs indeks (Rp0)"},
    {"command": "beli", "description": "Catat beli + opsional sl/tp manual (Rp0)"},
    {"command": "jual", "description": "Catat penjualan posisi (Rp0)"},
    {"command": "sl", "description": "Ubah level stop loss posisi terbuka (Rp0)"},
    {"command": "batal", "description": "Hapus posisi terakhir yang salah catat (Rp0)"},
    {"command": "pantau", "description": "Kelola daftar pantauan pribadi (Rp0)"},
    {"command": "modal", "description": "Set modal untuk hitung porsi (Rp0)"},
    {"command": "tesis", "description": "Lihat tesis terbaru satu aset (Rp0)"},
    {"command": "whale", "description": "Jejak pemain besar + bacaan AI (±Rp50–170)"},
    {"command": "berita", "description": "Berita, keterbukaan, katalis + AI (±Rp50–170)"},
    {"command": "whitepaper", "description": "Tokenomics & whitepaper crypto + AI (±Rp50–170)"},
    {"command": "bandingkan", "description": "Bandingkan dua aset berdampingan (±Rp50–170)"},
    {"command": "tanya", "description": "Tanya bebas berbasis data tim AI (±Rp50–170)"},
    {"command": "biaya", "description": "Cek biaya DeepSeek bulan ini (Rp0)"},
    {"command": "bantuan", "description": "Ringkasan contoh pemakaian perintah (Rp0)"},
]


def action_buttons(market: str, symbol: str) -> dict:
    """Tombol inline cepat [🔍 Cek] dan [📰 Berita] untuk alert Telegram."""
    m, s = market.upper(), symbol.upper()
    return {"inline_keyboard": [[
        {"text": f"🔍 Cek {s}", "callback_data": f"act:cek:{m}:{s}"},
        {"text": f"📰 Berita {s}", "callback_data": f"act:berita:{m}:{s}"},
    ]]}


def detail_buttons(market: str, symbol: str, *, can_promote: bool = False) -> dict:
    """Tombol inline detail [📰 Berita], [🐋 Whale], dan opsional [🚀 Jadikan Rekomendasi] untuk /cek."""
    m, s = market.upper(), symbol.upper()
    rows = [[
        {"text": f"📰 Berita {s}", "callback_data": f"act:berita:{m}:{s}"},
        {"text": f"🐋 Whale {s}", "callback_data": f"act:whale:{m}:{s}"},
    ]]
    if can_promote:
        rows.append([{"text": f"🚀 Jadikan Rekomendasi {s}", "callback_data": f"prom:cek:{m}:{s}"}])
    return {"inline_keyboard": rows}


def set_my_commands(client: httpx.Client | None = None) -> None:
    """Daftarkan daftar perintah ke menu autocomplete Telegram."""
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        r = client.post(f"https://api.telegram.org/bot{token}/setMyCommands", json={"commands": BOT_COMMANDS})
        if r.status_code != 200:
            raise RuntimeError(f"Telegram setMyCommands gagal: HTTP {r.status_code}")
    finally:
        if own:
            client.close()
