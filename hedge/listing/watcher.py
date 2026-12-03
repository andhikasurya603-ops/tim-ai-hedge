"""Selisih status listing koin di Tokocrypto, FLOQ, Triv, dan Pintu.

Aturan:
- hanya exchange yang datanya live (bukan CSV cadangan) yang dibandingkan;
- pertama kali exchange terlihat → semua koinnya ditulis `aktif` dengan `seeded=True` (tanpa kilat/alert);
- ada di daftar pasar → `aktif`; hilang 2 run live berturut-turut → `delist` (sekali hilang = gangguan scraping);
- ada di pengumuman tapi belum di pasar → `diumumkan`; pengumuman ditarik tidak pernah mengubahnya jadi `aktif`;
- lebih dari 20% koin aktif (dan minimal 5) hilang sekaligus dalam satu run → dianggap gangguan ambil data:
  exchange itu dilewati run ini (tidak ada hitungan hilang) dan dicatat di `suspect`.
"""
from __future__ import annotations

from dataclasses import dataclass

DELIST_AFTER = 2
MASS_VANISH_SHARE = 0.2
MASS_VANISH_MIN = 5


@dataclass
class ListingChange:
    exchange: str
    symbol: str
    from_status: str | None
    to_status: str
    missing_runs: int = 0
    seeded: bool = False

    @property
    def transition(self) -> bool:
        return self.from_status != self.to_status


def diff_listings(prev: dict[tuple[str, str], dict], now_listed: dict[str, set[str]], live: dict[str, bool],
                  announcements: dict[str, set[str]], *, suspect: set[str] | None = None) -> list[ListingChange]:
    """`prev`: baris tabel listings per (exchange, symbol). Return perubahan status dan hitungan hilang.

    Exchange yang daftarnya tiba-tiba kehilangan banyak koin dimasukkan ke `suspect` dan tidak dibandingkan."""
    out: list[ListingChange] = []
    known_ex = {ex for ex, _ in prev}
    for ex in sorted(now_listed):
        if not live.get(ex):
            continue
        listed = {s.upper() for s in now_listed[ex]}
        rows = {sym: r for (e, sym), r in prev.items() if e == ex}
        if ex not in known_ex:  # mode seed
            out += [ListingChange(ex, s, None, "aktif", 0, True) for s in sorted(listed)]
            continue
        active = [s for s, r in rows.items() if r["status"] == "aktif"]
        gone = [s for s in active if s not in listed]
        if len(gone) >= MASS_VANISH_MIN and len(gone) > MASS_VANISH_SHARE * len(active):
            if suspect is not None:
                suspect.add(ex)
            continue
        for s in sorted(listed):
            r = rows.get(s)
            if r is None or r["status"] != "aktif":
                out.append(ListingChange(ex, s, r["status"] if r else None, "aktif"))
            elif int(r.get("missing_runs") or 0):
                out.append(ListingChange(ex, s, "aktif", "aktif", 0))
        for s, r in sorted(rows.items()):
            if r["status"] != "aktif" or s in listed:
                continue
            missing = int(r.get("missing_runs") or 0) + 1
            out.append(ListingChange(ex, s, "aktif", "delist" if missing >= DELIST_AFTER else "aktif", missing))
        for s in sorted({x.upper() for x in announcements.get(ex, set())} - listed):
            if s not in rows:
                out.append(ListingChange(ex, s, None, "diumumkan"))
    return out
