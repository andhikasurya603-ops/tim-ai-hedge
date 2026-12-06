"""Label alamat: exchange, burn, pool DEX, tim, smart money.

Urutan sumber `label_of` (yang lebih atas menang):
1. `data/exchange_wallets.csv` (alamat publik exchange; kolom chain,address,exchange)
2. `data/dex_contracts.csv` (router/agregator DEX, diperlakukan sebagai pool; kolom chain,address,name)
3. `data/team_wallets.csv` (alamat tim/deployer yang diisi manual; kolom chain,address,symbol,notes)
4. tabel `wallets` (pool yang ditemukan dari DexScreener, smart money, dompet lain)
5. alamat burn standar

Kolom `chain` CSV memakai nama platform CoinGecko; singkatan umum (bsc, arbitrum, polygon, eth) diterima.
"""
from __future__ import annotations

import csv
import logging
from pathlib import Path

import httpx

from hedge.onchain.contracts import norm_address
from hedge.store import db

log = logging.getLogger(__name__)

DATA = Path(__file__).resolve().parents[2] / "data"
EXCHANGE_CSV = DATA / "exchange_wallets.csv"
TEAM_CSV = DATA / "team_wallets.csv"
DEX_CSV = DATA / "dex_contracts.csv"
CHAIN_ALIAS = {"eth": "ethereum", "bsc": "binance-smart-chain", "bnb": "binance-smart-chain",
               "arbitrum": "arbitrum-one", "arb": "arbitrum-one", "polygon": "polygon-pos", "matic": "polygon-pos",
               "sol": "solana"}
EXCLUDED = frozenset({"exchange", "burn", "pool"})
BURN = {
    "evm": {"0x000000000000000000000000000000000000dead", "0x0000000000000000000000000000000000000000",
            "0xdead000000000000000042069420694206942069"},
    "solana": {"1nc1nerator11111111111111111111111111111111", "11111111111111111111111111111111"},
}
# chainId DexScreener → nama platform CoinGecko
DEXSCREENER_CHAIN = {"ethereum": "ethereum", "base": "base", "bsc": "binance-smart-chain",
                     "arbitrum": "arbitrum-one", "polygon": "polygon-pos", "solana": "solana"}
DEXSCREENER_URL = "https://api.dexscreener.com/latest/dex/tokens/{address}"

_cache: dict[tuple[str, str], str] | None = None
_notes: dict[tuple[str, str], str] | None = None


def reset_cache() -> None:
    global _cache, _notes
    _cache = None
    _notes = None


def _csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(line for line in f if not line.startswith("#"))]


def _load() -> dict[tuple[str, str], str]:
    global _cache, _notes
    if _cache is None:
        c: dict[tuple[str, str], str] = {}
        notes: dict[tuple[str, str], str] = {}
        try:
            for (chain, addr), label in db.wallet_labels().items():
                c[(chain, norm_address(chain, addr))] = label
            if hasattr(db, "wallet_notes"):
                for (chain, addr), note in db.wallet_notes().items():
                    if note:
                        notes[(chain, norm_address(chain, addr))] = str(note).strip()
        except Exception as e:  # noqa: BLE001
            log.warning("Label dompet dari DB gagal: %s", type(e).__name__)
        # CSV diisi manual oleh Andhika: selalu menang atas label otomatis di DB
        for path, label, col in ((TEAM_CSV, "tim", "notes"), (DEX_CSV, "pool", "name"), (EXCHANGE_CSV, "exchange", "exchange")):
            for r in _csv(path):
                chain = (r.get("chain") or "").strip().lower()
                chain = CHAIN_ALIAS.get(chain, chain)
                if chain and r.get("address"):
                    key = (chain, norm_address(chain, r["address"].strip()))
                    c[key] = label
                    val = (r.get(col) or "").strip()
                    if val:
                        notes[key] = val
        _cache = c
        _notes = notes
    return _cache


def short_addr(address: str) -> str:
    return f"{address[:6]}…{address[-4:]}" if len(address) > 12 else address


def entity_name(chain: str, address: str) -> str:
    """Nama/label dompet yang mudah dibaca (siapa yang beli/jual) tanpa menebak entitas tak dikenal."""
    lbl = label_of(chain, address)
    a = norm_address(chain, address)
    note = (_notes or {}).get((chain, a))
    sa = short_addr(address)
    if note:
        if lbl == "exchange":
            return note
        return f"{note} ({lbl}, {sa})" if lbl else f"{note} ({sa})"
    if lbl == "smart_money":
        return f"smart money {sa}"
    if lbl == "tim":
        return f"dompet tim {sa}"
    return f"dompet {sa}"


def _is_burn(chain: str, address: str) -> bool:
    return address in BURN["solana" if chain == "solana" else "evm"]


def label_of(chain: str, address: str) -> str | None:
    a = norm_address(chain, address)
    lbl = _load().get((chain, a))
    if lbl:
        return lbl
    return "burn" if _is_burn(chain, a) else None


def is_excluded(chain: str, address: str) -> bool:
    """Alamat exchange, burn, dan pool DEX tidak pernah dihitung sebagai whale/dompet anomali/holder."""
    return label_of(chain, address) in EXCLUDED


def remember(chain: str, address: str, label: str) -> None:
    """Simpan label ke tabel wallets dan cache run ini."""
    a = norm_address(chain, address)
    db.upsert_wallet(chain, a, label)
    _load()[(chain, a)] = label


def discover_pools(chain: str, token_address: str, client: httpx.Client | None = None) -> list[str]:
    """Kontrak pool DEX token ini dari DexScreener (gratis, tanpa key), disimpan sebagai label `pool`."""
    own = client is None
    client = client or httpx.Client(timeout=20)
    try:
        r = client.get(DEXSCREENER_URL.format(address=token_address))
        r.raise_for_status()
        pairs = r.json().get("pairs") or []
    finally:
        if own:
            client.close()
    pools: list[str] = []
    for p in pairs:
        if DEXSCREENER_CHAIN.get(p.get("chainId")) != chain or not p.get("pairAddress"):
            continue
        a = norm_address(chain, p["pairAddress"])
        if a not in pools:
            pools.append(a)
    for a in pools:
        if label_of(chain, a) != "pool":
            remember(chain, a, "pool")
    return pools
