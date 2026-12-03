"""Pergerakan token SPL lewat Helius (free tier, 1 juta kredit/bulan).

Tidak memakai `getSignaturesForAddress(mint)` (mahal dan tidak menangkap transfer antar akun). Yang dipantau
adalah akun token terbesar (`getTokenLargestAccounts`, maks 20) dan perubahan saldonya antar run. Kursor = snapshot
saldo (JSON). Transfer hasil selisih saldo ditandai `via="saldo"`; lawan transaksinya tidak diketahui ("").
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone

import httpx

from hedge.onchain.quota import Transfer, check, take

log = logging.getLogger(__name__)

RPC = "https://mainnet.helius-rpc.com/?api-key={key}"
# Kredit Helius per metode (RPC standar 1 kredit; metode historis/berat lebih mahal).
CREDITS = {"getTokenLargestAccounts": 1, "getMultipleAccounts": 1, "getSignaturesForAddress": 10,
           "getTransaction": 10, "getProgramAccounts": 10}
MIN_DELTA = 1e-9


def _key() -> str:
    k = os.environ.get("HELIUS_API_KEY", "")
    if not k:
        raise RuntimeError("HELIUS_API_KEY belum diisi")
    return k


def _rpc(client: httpx.Client, method: str, params: list):
    take("helius", CREDITS.get(method, 1))
    r = client.post(RPC.format(key=_key()), json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                    timeout=30)
    r.raise_for_status()
    body = r.json()
    if body.get("error"):
        raise RuntimeError(f"Helius {method}: {str(body['error'])[:200]}")
    return body["result"]


def snapshot(mint: str, client: httpx.Client) -> dict[str, dict]:
    """{akun_token: {owner, amount}} untuk akun token terbesar sebuah mint."""
    largest = _rpc(client, "getTokenLargestAccounts", [mint, {"commitment": "confirmed"}])["value"]
    accounts = [a["address"] for a in largest]
    if not accounts:
        return {}
    infos = _rpc(client, "getMultipleAccounts", [accounts, {"encoding": "jsonParsed", "commitment": "confirmed"}])
    out = {}
    for acc, info in zip(accounts, infos["value"]):
        parsed = (((info or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
        amt = (parsed.get("tokenAmount") or {}).get("uiAmount")
        if parsed.get("owner") and amt is not None:
            out[acc] = {"owner": parsed["owner"], "amount": float(amt)}
    return out


_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_P = 2**255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P


def is_on_curve(address: str) -> bool:
    """True kalau alamat Solana adalah titik ed25519 (dompet biasa). PDA (otoritas pool AMM, vault program)
    berada di luar kurva dan tidak pernah dianggap pembeli/penjual."""
    n = 0
    for ch in address:
        i = _B58.find(ch)
        if i < 0:
            return False
        n = n * 58 + i
    pad = len(address) - len(address.lstrip("1"))
    try:
        raw = b"\0" * pad + (n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b"")
    except OverflowError:
        return False
    if len(raw) != 32:
        return False
    y = int.from_bytes(raw, "little") & ((1 << 255) - 1)
    if y >= _P:
        return False
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    return x2 == 0 or pow(x2, (_P - 1) // 2, _P) == 1


def solana_transfers(mint: str, before_sig: str | None, *, client: httpx.Client | None = None,
                     now: datetime | None = None, allow_near: bool = False) -> tuple[list[Transfer], str | None]:
    """Selisih saldo akun token terbesar sejak snapshot sebelumnya (`before_sig` = kursor JSON).

    Run pertama hanya menyimpan snapshot. Return (transfer, kursor baru)."""
    check("helius", allow_near=allow_near)
    now = now or datetime.now(timezone.utc)
    own = client is None
    client = client or httpx.Client()
    try:
        cur = snapshot(mint, client)
    finally:
        if own:
            client.close()
    try:
        prev = json.loads(before_sig) if before_sig else None
    except ValueError:
        prev = None
    out: list[Transfer] = []
    if prev is not None:
        stamp = int(now.timestamp())
        for acc in sorted(set(cur) | set(prev)):
            new = cur.get(acc, {}).get("amount")
            old = (prev.get(acc) or {}).get("amount")
            owner = (cur.get(acc) or prev.get(acc) or {}).get("owner", "")
            if new is None or old is None:  # akun masuk/keluar daftar 20 terbesar: saldo lain tidak diketahui
                continue
            if not is_on_curve(owner):  # vault pool/program (PDA): saldo naik = orang menjual ke pool
                continue
            d = new - old
            if abs(d) <= MIN_DELTA:
                continue
            tx = f"saldo:{acc}:{stamp}"
            out.append(Transfer(chain="solana", tx_hash=tx, from_addr="" if d > 0 else owner,
                                to_addr=owner if d > 0 else "", amount=abs(d), at=now, via="saldo"))
    return out, json.dumps(cur, sort_keys=True)
