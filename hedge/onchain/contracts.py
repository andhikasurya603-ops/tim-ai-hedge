"""Pemetaan koin → (jaringan, alamat kontrak) dari CoinGecko `platforms`.

Hanya jaringan yang bisa dipantau gratis: EVM lewat Etherscan V2 (cadangan: RPC publik) dan Solana lewat Helius.
Koin native (BTC, ETH, SOL, ...) tidak punya kontrak token dan tidak dipetakan.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from hedge.store import db

log = logging.getLogger(__name__)

# Nama platform CoinGecko → chain ID Etherscan V2. Solana dipantau lewat Helius.
EVM_CHAINS = {"ethereum": 1, "base": 8453, "binance-smart-chain": 56, "arbitrum-one": 42161, "polygon-pos": 137}
SUPPORTED = (*EVM_CHAINS, "solana")


@dataclass
class TokenContract:
    symbol: str
    chain: str
    address: str
    decimals: int | None = None

    @property
    def chain_id(self) -> int | None:
        return EVM_CHAINS.get(self.chain)

    def row(self) -> dict:
        return {"symbol": self.symbol, "chain": self.chain, "address": self.address, "decimals": self.decimals}


def norm_address(chain: str, address: str) -> str:
    """EVM tidak peka huruf besar/kecil → huruf kecil. Alamat Solana (base58) peka huruf → apa adanya."""
    a = (address or "").strip()
    return a if chain == "solana" else a.lower()


def _coin(symbol: str) -> dict | None:
    from hedge.agents.tokenomics import coin_data, coingecko_id

    cid = coingecko_id(symbol)
    return coin_data(cid) if cid else None


def contracts_from_coin(symbol: str, coin: dict) -> list[TokenContract]:
    detail = coin.get("detail_platforms") or {}
    out = []
    for platform, address in (coin.get("platforms") or {}).items():
        if not platform or not address or platform not in SUPPORTED:
            continue
        dec = (detail.get(platform) or {}).get("decimal_place")
        out.append(TokenContract(symbol=symbol, chain=platform, address=norm_address(platform, address),
                                 decimals=int(dec) if dec is not None else None))
    return out


def refresh_contracts(symbols: list[str]) -> list[TokenContract]:
    """Ambil & simpan kontrak koin yang didukung. Koin yang gagal diambil dilewati (dicatat di log)."""
    out: list[TokenContract] = []
    for sym in dict.fromkeys(s.upper() for s in symbols):
        try:
            coin = _coin(sym)
        except Exception as e:  # noqa: BLE001
            log.warning("Kontrak satu koin gagal diambil: %s", type(e).__name__)
            continue
        if coin:
            out += contracts_from_coin(sym, coin)
    if out:
        db.save_contracts([c.row() for c in out])
    return out
