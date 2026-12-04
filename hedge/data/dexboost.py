"""Token yang sedang dipromosikan berbayar (boost) di DexScreener.

Boost dibeli pemilik token, jadi itu sinyal hype, bukan kualitas. Dipakai sebagai peringatan untuk micin
dan listing baru. Gratis, tanpa kunci (batas 60 permintaan/menit).
"""
from __future__ import annotations

from hedge.data import relay

BOOST_URLS = ("https://api.dexscreener.com/token-boosts/top/v1",
              "https://api.dexscreener.com/token-boosts/latest/v1")
# nama chain CoinGecko (token_contracts.chain) -> chainId DexScreener
CHAIN_ID = {
    "ethereum": "ethereum",
    "solana": "solana",
    "base": "base",
    "binance-smart-chain": "bsc",
    "arbitrum-one": "arbitrum",
    "polygon-pos": "polygon",
}


def boosted() -> set[tuple[str, str]]:
    """{(chainId, alamat huruf kecil)} dari daftar boost teratas dan terbaru."""
    out: set[tuple[str, str]] = set()
    for url in BOOST_URLS:
        for row in relay.get_json(url) or []:
            chain, addr = row.get("chainId"), row.get("tokenAddress")
            if chain and addr:
                out.add((str(chain), str(addr).lower()))
    return out


def boosted_symbols(contracts: list[dict], boosts: set[tuple[str, str]]) -> list[str]:
    """Simbol yang salah satu kontraknya sedang di-boost, urut abjad."""
    hit = {c["symbol"] for c in contracts
           if (CHAIN_ID.get(c.get("chain") or ""), str(c.get("address") or "").lower()) in boosts}
    return sorted(hit)
