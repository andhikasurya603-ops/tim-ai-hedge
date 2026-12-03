"""Daftar smart money: dompet yang terbukti untung dari riwayat beli → jual (FIFO) 90 hari.

Diperbarui seminggu sekali (`settings.smart_money_refreshed_week`). Butuh riwayat aktivitas, jadi daftar ini
kosong beberapa minggu pertama setelah pemantauan on-chain berjalan.
"""
from __future__ import annotations

import logging
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
WINDOW_DAYS = 90
MIN_TRADES = 5
MIN_WIN_RATE = 0.6
TOP_N = 30
BUY = {"beli"}
SELL = {"jual", "ke_exchange"}
PROTECTED = {"exchange", "pool", "burn", "tim"}  # label yang tidak pernah ditimpa
WEEK_KEY = "smart_money_refreshed_week"


@dataclass
class WalletScore:
    chain: str
    address: str
    trades: int
    win_rate: float
    realized_return: float


def _price(series, at: datetime) -> float | None:
    if series is None:
        return None
    s = series["close"] if isinstance(series, pd.DataFrame) else series
    s = s[s.index <= pd.Timestamp(at.date())]
    return float(s.iloc[-1]) if len(s) else None


def score_wallets(activities_90d: list, price_history: dict, min_trades: int = MIN_TRADES) -> list[WalletScore]:
    """Pasangan beli → jual FIFO per dompet per koin; harga = close harian hari transaksi.

    Satu penjualan yang menutup ≥ 1 lot = satu pasangan. win_rate = pasangan untung / semua pasangan;
    realized_return = total untung / total modal lot yang terjual. Dompet < `min_trades` pasangan tidak dinilai.
    """
    groups: dict[tuple[str, str, str], list] = defaultdict(list)
    for a in activities_90d:
        if a.direction in BUY | SELL:
            groups[(a.chain, a.address, a.symbol)].append(a)
    stats: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0, 0, 0.0, 0.0])  # pasangan, menang, pnl, modal
    for (chain, address, sym), acts in groups.items():
        lots: deque[list[float]] = deque()  # [jumlah, harga]
        for a in sorted(acts, key=lambda x: x.at):
            px = _price(price_history.get(sym), a.at)
            if px is None:
                continue
            if a.direction in BUY:
                lots.append([a.amount, px])
                continue
            left, cost, qty = a.amount, 0.0, 0.0
            while left > 1e-12 and lots:
                take = min(left, lots[0][0])
                cost += take * lots[0][1]
                qty += take
                lots[0][0] -= take
                left -= take
                if lots[0][0] <= 1e-12:
                    lots.popleft()
            if qty <= 0:
                continue  # jual tanpa beli yang tercatat: bukan pasangan
            pnl = qty * px - cost
            st = stats[(chain, address)]
            st[0] += 1
            st[1] += 1 if pnl > 0 else 0
            st[2] += pnl
            st[3] += cost
    out = []
    for (chain, address), (n, wins, pnl, cost) in stats.items():
        if n >= min_trades and cost > 0:
            out.append(WalletScore(chain, address, int(n), wins / n, pnl / cost))
    return sorted(out, key=lambda w: (-w.realized_return, w.address))


def _scores(now: datetime) -> list[WalletScore]:
    from hedge.data import prices
    from hedge.models import Asset
    from hedge.onchain.anomaly import Activity

    acts = [Activity.from_row(r) for r in db.activity_since(now - timedelta(days=WINDOW_DAYS))]
    hist = {}
    for sym in sorted({a.symbol for a in acts}):
        df = prices.fetch_daily(Asset(sym, "CRYPTO", "MICIN"), days=WINDOW_DAYS + 30)
        if df is not None:
            hist[sym] = df
    return score_wallets(acts, hist)


def refresh_smart_money(now: datetime) -> tuple[int, int] | None:
    """Sekali per minggu (ISO, WIB): 30 dompet teratas (win rate ≥ 0,6, untung > 0) → label smart_money;
    dompet smart money yang tidak lagi memenuhi syarat dicabut labelnya. Return (ditambah, dicabut) atau None."""
    week = now.astimezone(WIB).strftime("%G-W%V")
    if db.get_setting(WEEK_KEY) == week:
        return None
    current = db.wallet_labels()
    top = [w for w in _scores(now) if w.win_rate >= MIN_WIN_RATE and w.realized_return > 0
           and current.get((w.chain, w.address)) not in PROTECTED][:TOP_N]
    keep = {(w.chain, w.address) for w in top}
    added = removed = 0
    for w in top:
        if current.get((w.chain, w.address)) != "smart_money":
            added += 1
        db.upsert_wallet(w.chain, w.address, "smart_money", score=round(w.realized_return, 4),
                         notes=f"{w.trades} pasangan, menang {round(w.win_rate * 100)}%")
    for (chain, address), label in current.items():
        if label == "smart_money" and (chain, address) not in keep:
            removed += 1
            db.upsert_wallet(chain, address, "lainnya", notes=f"label smart money dicabut {week}")
    db.set_setting(WEEK_KEY, week)
    return added, removed
