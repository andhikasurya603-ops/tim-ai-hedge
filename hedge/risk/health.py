"""Cek Kesehatan Koin (script, tanpa AI): keamanan kontrak, konsentrasi holder, unlock 30 hari, volume 24 jam.

Batas angka ada di `hedge.config.HEALTH`. Koin native / tanpa kontrak dinilai dari volume dan unlock saja.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from hedge.config import HEALTH
from hedge.rules import Rules, load_rules
from hedge.data import prices
from hedge.models import Asset
from hedge.onchain import labels
from hedge.onchain import contracts
from hedge.onchain.contracts import EVM_CHAINS, norm_address
from hedge.report.format import fmt_idr, fmt_num
from hedge.store import db

log = logging.getLogger(__name__)

GOPLUS_EVM = "https://api.gopluslabs.io/api/v1/token_security/{chain_id}"
GOPLUS_SOLANA = "https://api.gopluslabs.io/api/v1/solana/token_security"
CHAIN_ORDER = ("ethereum", "solana", "base", "binance-smart-chain", "arbitrum-one", "polygon-pos")
RENOUNCED = {"", "0x0000000000000000000000000000000000000000", "0x000000000000000000000000000000000000dead"}
FLAG_TEXT = {
    "is_honeypot": "kontrak terdeteksi honeypot (tidak bisa dijual)",
    "cannot_sell_all": "pemegang tidak bisa menjual seluruh saldo",
    "cannot_buy": "token tidak bisa dibeli",
    "is_mintable": "pemilik kontrak bisa mencetak token baru",
    "can_take_back_ownership": "kepemilikan kontrak bisa diambil kembali",
    "hidden_owner": "ada pemilik kontrak tersembunyi",
    "is_blacklisted": "pemilik kontrak bisa memblokir alamat",
    "transfer_pausable": "transfer bisa dihentikan pemilik kontrak",
}


@dataclass
class Health:
    ok: bool
    reasons: list[str]
    top10_pct: float | None
    unlock_30d_pct: float | None
    volume_24h_idr: float | None
    security_flags: dict[str, bool] = field(default_factory=dict)

    def row(self, symbol: str, now: datetime) -> dict:
        return {"symbol": symbol, **asdict(self), "checked_at": now}


def _pct(x: float) -> str:
    return f"{fmt_num(x * 100, 1)}%"


def _goplus(chain: str, address: str, client: httpx.Client | None = None) -> dict | None:
    """Data keamanan token dari GoPlus (gratis, tanpa key). Bentuk Solana dinormalkan ke nama flag EVM."""
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        if chain == "solana":
            r = client.get(GOPLUS_SOLANA, params={"contract_addresses": address})
        else:
            r = client.get(GOPLUS_EVM.format(chain_id=EVM_CHAINS[chain]), params={"contract_addresses": address})
        r.raise_for_status()
        body = r.json()
    finally:
        if own:
            client.close()
    if str(body.get("code")) != "1":
        raise ValueError(f"GoPlus code {body.get('code')}")
    res = body.get("result") or {}
    data = res.get(address) or res.get(address.lower()) or (next(iter(res.values())) if res else None)
    if not data:
        return None
    if chain != "solana":
        return data

    def st(k: str) -> str:
        v = data.get(k)
        return str(v.get("status", "0")) if isinstance(v, dict) else "0"

    auth = [a for k in ("mintable", "freezable") for a in ((data.get(k) or {}).get("authority") or [])]
    return {"is_mintable": st("mintable"), "transfer_pausable": st("freezable"),
            "is_blacklisted": st("balance_mutable_authority"),
            "owner_address": (auth[0].get("address") if auth and isinstance(auth[0], dict) else "") or "",
            "holders": [{"address": h.get("account"), "percent": h.get("percent")} for h in data.get("holders") or []]}


def _pools(chain: str, address: str) -> list[str]:
    try:
        return labels.discover_pools(chain, address)
    except Exception as e:  # noqa: BLE001
        log.info("Daftar pool DEX gagal: %s", type(e).__name__)
        return []


def _coin_contracts(symbol: str) -> list[dict]:
    """Kontrak dari CoinGecko (platforms), disimpan ke token_contracts bila bisa."""
    coin = contracts._coin(symbol)
    rows = [c.row() for c in contracts.contracts_from_coin(symbol, coin)] if coin else []
    if rows:
        try:
            db.save_contracts(rows)
        except Exception as e:  # noqa: BLE001
            log.info("Simpan kontrak gagal: %s", type(e).__name__)
    return rows


def _contract(symbol: str) -> dict | None:
    try:
        rows = db.contracts_for([symbol])
    except Exception as e:  # noqa: BLE001
        log.info("Baca kontrak gagal: %s", type(e).__name__)
        rows = []
    if not rows:
        try:
            rows = _coin_contracts(symbol)
        except Exception as e:  # noqa: BLE001
            log.info("Kontrak koin gagal diambil: %s", type(e).__name__)
            rows = []
    rank = {c: i for i, c in enumerate(CHAIN_ORDER)}
    rows = [r for r in rows if r.get("chain") in rank]
    return min(rows, key=lambda r: rank[r["chain"]]) if rows else None


def _security(sec: dict) -> tuple[dict[str, bool], list[str]]:
    flags = {k: str(sec.get(k, "0")) == "1" for k in HEALTH["security_block"] if k in sec}
    renounced = str(sec.get("owner_address") or "").lower() in RENOUNCED
    bad = []
    for k, on in flags.items():
        if not on or (renounced and k in HEALTH.get("owner_dependent", [])):
            continue
        bad.append(FLAG_TEXT.get(k, k))
    return flags, bad


def _top10(chain: str, address: str, sec: dict) -> float | None:
    holders = sec.get("holders") or []
    if not holders:
        return None
    excluded = set(_pools(chain, address))
    total = 0.0
    n = 0
    for h in holders:
        a = norm_address(chain, h.get("address") or "")
        if not a or a in excluded or labels.is_excluded(chain, a):
            continue
        total += float(h.get("percent") or 0)
        n += 1
        if n == 10:
            break
    return total


def _unlock(symbol: str, now: datetime) -> tuple[float | None, bool]:
    """(porsi unlock 30 hari, ada unlock yang porsinya tidak diketahui)."""
    today = now.date()
    total, unknown = 0.0, False
    try:
        rows = db.catalysts_between(today, today + timedelta(days=30), keys={("CRYPTO", symbol)})
    except Exception as e:  # noqa: BLE001
        log.info("Baca katalis gagal: %s", type(e).__name__)
        return None, True
    for c in rows:
        if c.get("kind") != "unlock":
            continue
        pct = (c.get("data") or {}).get("pct_circ")
        if pct is None:
            unknown = True
        else:
            total += float(pct) / 100
    return (None if unknown and total == 0 else total), unknown


def _volume_24h(symbol: str) -> float | None:
    df = prices.fetch_hourly(Asset(symbol, "CRYPTO", "MICIN"), hours=48)
    if df is None or df.empty:
        return None
    tail = df.tail(24)
    return float((tail["close"] * tail["volume"]).sum())


def check_health(symbol: str, now: datetime | None = None, rules: Rules | None = None) -> Health:
    H = (rules or load_rules()).health
    now = now or datetime.now(timezone.utc)
    symbol = symbol.upper()
    reasons: list[str] = []
    ok = True
    flags: dict[str, bool] = {}
    top10: float | None = None

    contract = _contract(symbol)
    if contract:
        try:
            sec = _goplus(contract["chain"], contract["address"])
        except Exception as e:  # noqa: BLE001
            log.info("GoPlus gagal: %s", type(e).__name__)
            sec = None
        if sec is None:
            ok = False
            reasons.append("data keamanan kontrak tidak tersedia (GoPlus gagal), jadi tidak bisa dinilai aman")
        else:
            flags, bad = _security(sec)
            if bad:
                ok = False
                reasons += bad
            top10 = _top10(contract["chain"], contract["address"], sec)
            if top10 is not None and top10 > H["top10_max"]:
                ok = False
                reasons.append(f"10 holder teratas memegang {_pct(top10)} suplai (batas {_pct(H['top10_max'])})")

    unlock, unknown = _unlock(symbol, now)
    if unknown:
        reasons.append("unlock 30 hari: porsi suplai tidak diketahui")
    if unlock is not None and unlock > H["unlock_30d_max"]:
        ok = False
        reasons.append(f"unlock 30 hari {_pct(unlock)} suplai beredar (batas {_pct(H['unlock_30d_max'])})")

    vol = _volume_24h(symbol)
    if vol is None:
        ok = False
        reasons.append("volume 24 jam tidak tersedia")
    elif vol < H["volume_24h_min_idr"]:
        ok = False
        reasons.append(f"volume 24 jam {fmt_idr(vol)} (minimal {fmt_idr(H['volume_24h_min_idr'])})")

    return Health(ok=ok, reasons=reasons, top10_pct=top10, unlock_30d_pct=unlock, volume_24h_idr=vol,
                  security_flags=flags)


def health_lines(h: Health | dict[str, Any]) -> list[str]:
    """Baris seksi kesehatan untuk /cek dan pesan kilat."""
    d = asdict(h) if isinstance(h, Health) else h
    head = "✅ Lolos cek kesehatan koin" if d.get("ok") else "⛔ Tidak lolos cek kesehatan koin"
    parts = []
    if d.get("top10_pct") is not None:
        parts.append(f"10 holder teratas {_pct(float(d['top10_pct']))}")
    if d.get("unlock_30d_pct") is not None:
        parts.append(f"unlock 30 hari {_pct(float(d['unlock_30d_pct']))}")
    if d.get("volume_24h_idr") is not None:
        parts.append(f"volume 24 jam {fmt_idr(float(d['volume_24h_idr']))}")
    out = [head + (": " + " · ".join(parts) if parts else "")]
    out += [f"• {r}" for r in d.get("reasons") or []]
    return out
