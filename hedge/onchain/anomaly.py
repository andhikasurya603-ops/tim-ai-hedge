"""Detektor on-chain berbasis aturan (tanpa AI). Angka ambang dari `Rules.anomaly` (default `hedge.config.ANOMALY`).

Alamat exchange, pool DEX, dan burn tidak pernah dihitung sebagai pembeli, whale, atau dompet anomali.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from hedge.onchain.quota import Transfer
from hedge.report.format import fmt_big, fmt_num
from hedge.rules import Rules, load_rules

Direction = Literal["beli", "jual", "ke_exchange", "dari_exchange", "transfer"]
SignalKind = Literal["akumulasi_berulang", "distribusi_berulang", "dompet_baru_serempak",
                     "dompet_tim_bergerak", "whale_ke_exchange"]
LabelFn = Callable[[str, str], "str | None"]
WhoFn = Callable[[str, str], str]
EXCLUDED = frozenset({"exchange", "pool", "burn"})


@dataclass
class Activity:
    chain: str
    address: str
    symbol: str
    direction: Direction
    amount: float
    tx_hash: str
    at: datetime
    value_idr: float | None = None

    def row(self) -> dict:
        return {"chain": self.chain, "address": self.address, "symbol": self.symbol, "direction": self.direction,
                "amount": self.amount, "value_idr": self.value_idr, "tx_hash": self.tx_hash, "at": self.at}

    @classmethod
    def from_row(cls, r: dict) -> "Activity":
        at = r["at"] if isinstance(r["at"], datetime) else datetime.fromisoformat(str(r["at"]).replace("Z", "+00:00"))
        return cls(chain=r["chain"], address=r["address"], symbol=r["symbol"], direction=r["direction"],
                   amount=float(r["amount"]), tx_hash=r["tx_hash"], at=at, value_idr=r.get("value_idr"))


@dataclass
class Signal:
    kind: SignalKind
    addresses: list[str]
    summary: str
    strength: float
    chain: str = ""
    value_idr: float = 0.0


def classify(transfers: list[Transfer], labels: LabelFn, symbol: str = "") -> list[Activity]:
    """Arah transaksi dari label pengirim/penerima: pool → alamat = beli; alamat → pool = jual;
    alamat → exchange = ke_exchange; exchange → alamat = dari_exchange; alamat → alamat = transfer (pengirim).
    Mint/burn dan perpindahan antar alamat yang dikecualikan diabaikan. Saldo Solana: naik = beli, turun = transfer."""
    out: list[Activity] = []
    for t in transfers:
        lf = labels(t.chain, t.from_addr) if t.from_addr else None
        lt = labels(t.chain, t.to_addr) if t.to_addr else None
        if lf == "burn" or lt == "burn":
            continue
        who: str | None = None
        d: Direction | None = None
        if lf == "pool" and lt not in EXCLUDED and t.to_addr:
            who, d = t.to_addr, "beli"
        elif lt == "pool" and lf not in EXCLUDED and t.from_addr:
            who, d = t.from_addr, "jual"
        elif lt == "exchange" and lf not in EXCLUDED and t.from_addr:
            who, d = t.from_addr, "ke_exchange"
        elif lf == "exchange" and lt not in EXCLUDED and t.to_addr:
            who, d = t.to_addr, "dari_exchange"
        elif lf not in EXCLUDED and lt not in EXCLUDED:
            if not t.from_addr and t.to_addr:
                who, d = t.to_addr, "beli"
            elif t.from_addr:
                who, d = t.from_addr, "transfer"
        if who and d:
            out.append(Activity(chain=t.chain, address=who, symbol=symbol, direction=d, amount=t.amount,
                                tx_hash=t.tx_hash, at=t.at))
    return out


def _amt(x: float, symbol: str) -> str:
    return f"{fmt_num(x, 0 if x >= 100 else 4)} {symbol}"


def _default_who(chain: str, address: str) -> str:
    sa = f"{address[:6]}…{address[-4:]}" if len(address) > 12 else address
    return f"dompet {sa}"


def detect(symbol: str, activities: list[Activity], volume_24h: float | None, circulating: float | None, *,
           now: datetime, labels: LabelFn,
           wallet_age: Callable[[str, str], "timedelta | None"] | None = None,
           rules: Rules | None = None,
           who: WhoFn | None = None,
           price_idr: float | None = None,
           min_value_idr: float | None = None,
           min_share_of_volume: float | None = None) -> list[Signal]:
    """`volume_24h` dan `circulating` dalam unit token. `wallet_age(chain, alamat)` → umur dompet (None = tidak tahu)."""
    A = (rules or load_rules()).anomaly
    min_share = min_share_of_volume if min_share_of_volume is not None else A["repeat_min_share_of_volume"]
    actor = who or _default_who
    acts = [a for a in activities if labels(a.chain, a.address) not in EXCLUDED]
    out: list[Signal] = []

    def _val_txt(total_amt: float) -> tuple[float, str]:
        if price_idr and price_idr > 0:
            v = total_amt * price_idr
            return v, f" · ±{fmt_big(v)}"
        return 0.0, ""

    # akumulasi berulang & distribusi berulang (simetris)
    since = now - timedelta(hours=A["repeat_window_h"])
    buys: dict[tuple[str, str], list[Activity]] = defaultdict(list)
    sells: dict[tuple[str, str], list[Activity]] = defaultdict(list)
    for a in acts:
        if a.at < since:
            continue
        if a.direction == "beli":
            buys[(a.chain, a.address)].append(a)
        elif a.direction in ("jual", "ke_exchange"):
            sells[(a.chain, a.address)].append(a)
    if volume_24h:
        for (chain, address), lst in sorted(buys.items()):
            total = sum(a.amount for a in lst)
            share = total / volume_24h
            val_idr, vtxt = _val_txt(total)
            if min_value_idr is not None and price_idr is not None and val_idr < min_value_idr:
                continue
            if len(lst) >= A["repeat_buys"] and share >= min_share:
                out.append(Signal("akumulasi_berulang", [address],
                                  f"{actor(chain, address)} membeli {len(lst)} kali dalam {A['repeat_window_h']} jam, "
                                  f"total {_amt(total, symbol)}{vtxt} ({fmt_num(share * 100, 1)}% volume 24 jam)",
                                  share, chain, val_idr))
        for (chain, address), lst in sorted(sells.items()):
            total = sum(a.amount for a in lst)
            share = total / volume_24h
            val_idr, vtxt = _val_txt(total)
            if min_value_idr is not None and price_idr is not None and val_idr < min_value_idr:
                continue
            if len(lst) >= A["repeat_buys"] and share >= min_share:
                out.append(Signal("distribusi_berulang", [address],
                                  f"{actor(chain, address)} menjual/distribusi {len(lst)} kali dalam "
                                  f"{A['repeat_window_h']} jam, total {_amt(total, symbol)}{vtxt} "
                                  f"({fmt_num(share * 100, 1)}% volume 24 jam)",
                                  share, chain, val_idr))

    # dompet baru membeli serempak
    fresh_since = now - timedelta(hours=A["fresh_window_h"])
    recent = sorted({(a.chain, a.address) for a in acts if a.direction == "beli" and a.at >= fresh_since})
    if wallet_age and len(recent) >= A["fresh_wallets"]:
        young = []
        for chain, address in recent:
            age = wallet_age(chain, address)
            if age is not None and age < timedelta(days=A["fresh_age_days"]):
                young.append((chain, address))
        if len(young) >= A["fresh_wallets"]:
            names = ", ".join(actor(c, a) for c, a in young[:3])
            more = f" (+{len(young) - 3} lainnya)" if len(young) > 3 else ""
            out.append(Signal("dompet_baru_serempak", [a for _, a in young],
                              f"{len(young)} dompet berumur < {A['fresh_age_days']} hari membeli dalam "
                              f"{A['fresh_window_h']} jam ({names}{more})", len(young) / A["fresh_wallets"], young[0][0]))

    # dompet tim bergerak
    team: dict[tuple[str, str], float] = defaultdict(float)
    for a in acts:
        if a.direction in ("transfer", "jual", "ke_exchange") and labels(a.chain, a.address) == "tim":
            team[(a.chain, a.address)] += a.amount
    for (chain, address), total in sorted(team.items()):
        out.append(Signal("dompet_tim_bergerak", [address],
                          f"{actor(chain, address)} mengirim {_amt(total, symbol)}", 1.0, chain))

    # whale ke exchange
    if circulating:
        inflow: dict[tuple[str, str], float] = defaultdict(float)
        for a in acts:
            if a.direction == "ke_exchange":
                inflow[(a.chain, a.address)] += a.amount
        limit = A["exchange_inflow_min_share"] * circulating
        for (chain, address), total in sorted(inflow.items()):
            val_idr, vtxt = _val_txt(total)
            if min_value_idr is not None and price_idr is not None and val_idr < min_value_idr:
                continue
            if total >= limit:
                out.append(Signal("whale_ke_exchange", [address],
                                  f"{actor(chain, address)} mengirim {_amt(total, symbol)}{vtxt} ke exchange "
                                  f"({fmt_num(total / circulating * 100, 2)}% suplai beredar)", total / limit, chain, val_idr))
    return out
