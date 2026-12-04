"""Biaya DeepSeek: dihitung kode dari jumlah token, dijaga batas bulanan rupiah (settings).

Tarif per 1 juta token (US$) dari api-docs.deepseek.com/quick_start/pricing, dicek 4 Desember 2026.
Jam sibuk 01.00-04.00 dan 06.00-10.00 UTC (08.00-11.00 dan 13.00-17.00 WIB) Senin-Jumat; di luar itu
tarif separuh. Libur nasional Tiongkok (juga tarif murah) tetap dihitung tarif sibuk supaya taksiran aman.

Kebijakan (`mode`):
- biaya bulan ini >= `maks_rp`: DeepSeek tidak dipakai sampai bulan berikutnya ("mati").
- `/cek` (job "cek"): DeepSeek dulu ("utama") selama belum maks.
- biaya >= `target_rp`: job lain memakai Gemini/Groq gratis dulu, DeepSeek terakhir ("cadangan").
- job "intel" di jam sibuk: "cadangan".
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
# (input cache hit, input cache miss, output) per 1 juta token, tarif jam sibuk
PRICES_PEAK_USD = {"deepseek-flash": (0.006, 0.30, 1.20), "deepseek-v4-flash": (0.006, 0.30, 1.20),
                   "deepseek-v4-pro": (0.044, 1.32, 3.96)}
PRO_MODEL = "deepseek-v4-pro"
PRO_BUDGET_RATIO = 0.75  # pakai v4-pro selama belanja bulanan < 75% target (otomatis turun ke flash bila mendekati target)
UNKNOWN_MODEL = "deepseek-v4-pro"  # model tak dikenal: dihitung tarif termahal
PEAK_UTC = ((1, 4), (6, 10))
CAP_KEY = "deepseek_cap"
SPEND_KEY = "deepseek_spend"
DEFAULT_CAP = {"target_rp": 75_000, "maks_rp": 100_000}
KURS_CADANGAN = 17_000.0  # kalau kurs gagal diambil: sengaja di atas kurs pasar supaya biaya tidak diremehkan
PEAK_FREE_FIRST = {"intel"}


def is_peak(at: datetime) -> bool:
    u = at.astimezone(timezone.utc)
    return u.weekday() < 5 and any(a <= u.hour < b for a, b in PEAK_UTC)


def cost_usd(model: str, usage: dict, at: datetime) -> float:
    hit_p, miss_p, out_p = PRICES_PEAK_USD.get(model, PRICES_PEAK_USD[UNKNOWN_MODEL])
    hit = int(usage.get("prompt_cache_hit_tokens") or 0)
    miss = usage.get("prompt_cache_miss_tokens")
    miss = int(miss) if miss is not None else max(0, int(usage.get("prompt_tokens") or 0) - hit)
    out = int(usage.get("completion_tokens") or 0)
    usd = (hit * hit_p + miss * miss_p + out * out_p) / 1_000_000
    return usd if is_peak(at) else usd / 2


def _get(key: str):
    from hedge.store import db

    return db.get_setting(key)


def _set(key: str, value) -> None:
    from hedge.store import db

    db.set_setting(key, value)


def _send(text: str) -> None:
    from hedge.notify import telegram

    telegram.send(text)


@lru_cache(maxsize=1)
def _kurs() -> float:
    try:
        from hedge.data import prices

        return float(prices._usd_idr_last())
    except Exception as e:  # noqa: BLE001
        log.warning("Kurs untuk biaya DeepSeek gagal: %s", type(e).__name__)
        return KURS_CADANGAN


def _month(at: datetime) -> str:
    return at.astimezone(WIB).strftime("%Y-%m")


def _cap() -> dict:
    cap = _get(CAP_KEY)
    return {**DEFAULT_CAP, **cap} if isinstance(cap, dict) else dict(DEFAULT_CAP)


def _spend(at: datetime) -> dict:
    s = _get(SPEND_KEY)
    if not isinstance(s, dict) or s.get("bulan") != _month(at):
        return {"bulan": _month(at), "usd": 0.0, "rp": 0.0, "kabar": []}
    return s


def mode(job: str | None, now: datetime | None = None) -> str:
    """'utama' (DeepSeek dulu), 'cadangan' (Gemini/Groq dulu), atau 'mati'. Tanpa Supabase: 'utama'."""
    if not os.environ.get("SUPABASE_URL"):
        return "utama"
    now = now or datetime.now(timezone.utc)
    try:
        cap, rp = _cap(), float(_spend(now).get("rp") or 0)
    except Exception as e:  # noqa: BLE001 - DB sesaat gagal: jangan hentikan analisis
        log.warning("Cek biaya DeepSeek gagal: %s", type(e).__name__)
        return "utama"
    if rp >= cap["maks_rp"]:
        return "mati"
    if job == "cek":
        return "utama"
    if rp >= cap["target_rp"] or (job in PEAK_FREE_FIRST and is_peak(now)):
        return "cadangan"
    return "utama"


def pro_allowed(now: datetime | None = None) -> bool:
    """True bila belanja bulanan masih < 75% target (aman memakai deepseek-v4-pro untuk keputusan akhir /cek)."""
    if not os.environ.get("SUPABASE_URL"):
        return True
    now = now or datetime.now(timezone.utc)
    try:
        cap, rp = _cap(), float(_spend(now).get("rp") or 0)
    except Exception as e:  # noqa: BLE001
        log.warning("Cek batas pro DeepSeek gagal: %s", type(e).__name__)
        return False
    return rp < float(cap["target_rp"]) * PRO_BUDGET_RATIO


def record(model: str, usage: dict, at: datetime | None = None) -> None:
    """Tambah biaya panggilan ke total bulan ini; kabari Telegram sekali saat lewat target dan maks."""
    if not os.environ.get("SUPABASE_URL"):
        return
    from hedge.report.format import fmt_idr

    at = at or datetime.now(timezone.utc)
    try:
        usd = cost_usd(model, usage, at)
        s = _spend(at)
        s["usd"] = float(s.get("usd") or 0) + usd
        s["rp"] = float(s.get("rp") or 0) + usd * _kurs()
        cap = _cap()
        kabar = list(s.get("kabar") or [])
        notes = []
        if s["rp"] >= cap["target_rp"] and "target" not in kabar:
            kabar.append("target")
            notes.append(f"💸 Biaya DeepSeek bulan ini sudah {fmt_idr(s['rp'])} (target {fmt_idr(cap['target_rp'])}). "
                         f"Job terjadwal sekarang memakai Gemini/Groq gratis lebih dulu; /cek tetap memakai DeepSeek "
                         f"sampai {fmt_idr(cap['maks_rp'])}.")
        if s["rp"] >= cap["maks_rp"] and "maks" not in kabar:
            kabar.append("maks")
            notes.append(f"🛑 Biaya DeepSeek bulan ini mencapai batas {fmt_idr(cap['maks_rp'])} "
                         f"({fmt_idr(s['rp'])}). Sampai akhir bulan semua analisis memakai Gemini/Groq gratis.")
        s["kabar"] = kabar
        _set(SPEND_KEY, s)
        for n in notes:
            _send(n)
    except Exception as e:  # noqa: BLE001 - pencatatan biaya gagal tidak boleh menggagalkan analisis
        log.warning("Catat biaya DeepSeek gagal: %s", type(e).__name__)
