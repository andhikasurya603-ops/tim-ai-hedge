"""Anggaran API on-chain (Etherscan per hari WIB, Helius per bulan WIB) dan tipe bersama adapter."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from hedge.store import db

log = logging.getLogger(__name__)
WIB = ZoneInfo("Asia/Jakarta")

NEAR = 0.8  # pemakaian ≥ 80% anggaran → pemanggil menurunkan frekuensi


class QuotaNear(Exception):
    def __init__(self, provider: str):
        super().__init__(f"kuota {provider} hampir habis")
        self.provider = provider


class QuotaExhausted(Exception):
    def __init__(self, provider: str):
        super().__init__(f"kuota {provider} habis")
        self.provider = provider


class UnsupportedChain(Exception):
    """Jaringan tidak termasuk free tier: kontrak ditandai "tidak terpantau"."""


@dataclass
class Transfer:
    chain: str
    tx_hash: str
    from_addr: str  # "" = tidak diketahui (perubahan saldo Solana)
    to_addr: str
    amount: float
    at: datetime
    via: str = "transfer"  # "transfer" (log/riwayat transaksi) | "saldo" (selisih saldo antar run)


def _active() -> bool:
    return bool(os.environ.get("SUPABASE_URL"))


def take(provider: str, n: int = 1) -> None:
    """Catat pemakaian n unit; raise QuotaExhausted kalau anggaran habis. Tanpa DB (lokal/tes) selalu boleh."""
    if not _active():
        return
    try:
        ok = db.take_onchain(provider, n)
    except Exception as e:  # noqa: BLE001  (DB gangguan: jangan hentikan pemantauan)
        log.warning("Catat kuota %s gagal: %s", provider, type(e).__name__)
        return
    if not ok:
        raise QuotaExhausted(provider)


def usage_ratio(provider: str) -> float:
    if not _active():
        return 0.0
    try:
        u = db.get_setting("onchain_used") or {}
        # penghitung direset di take_onchain; kalau periodenya sudah lewat, pemakaian periode ini = 0
        now = datetime.now(WIB)
        if provider == "etherscan":
            current = u.get("day") == now.strftime("%Y-%m-%d")
        else:
            current = u.get("month") == now.strftime("%Y-%m")
        used = (u.get(provider) or 0) if current else 0
        budget = (db.get_setting("onchain_budget") or {}).get(provider) or 0
    except Exception as e:  # noqa: BLE001
        log.warning("Baca kuota %s gagal: %s", provider, type(e).__name__)
        return 0.0
    return float(used) / float(budget) if budget else 0.0


def check(provider: str, *, allow_near: bool = False) -> None:
    """Raise QuotaNear saat pemakaian ≥ 80% anggaran (kecuali allow_near), QuotaExhausted saat ≥ 100%."""
    r = usage_ratio(provider)
    if r >= 1.0:
        raise QuotaExhausted(provider)
    if r >= NEAR and not allow_near:
        raise QuotaNear(provider)
