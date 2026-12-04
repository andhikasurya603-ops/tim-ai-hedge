"""Tanda promosi berbayar (boost) DexScreener untuk micin dan listing baru."""
from hedge.data import dexboost
from hedge.report.format import format_listing_micin


def test_boosted_reads_top_and_latest(monkeypatch):
    seen = []

    def get(url, params=None, **k):
        seen.append(url)
        if url.endswith("/top/v1"):
            return [{"chainId": "solana", "tokenAddress": "AbC123"}]
        return [{"chainId": "ethereum", "tokenAddress": "0xDEAD"}, {"chainId": "bsc"}]

    monkeypatch.setattr(dexboost.relay, "get_json", get)
    assert dexboost.boosted() == {("solana", "abc123"), ("ethereum", "0xdead")}
    assert len(seen) == 2


def test_boosted_symbols_maps_coingecko_chain_names():
    contracts = [{"symbol": "PEPE", "chain": "ethereum", "address": "0xDEAD"},
                 {"symbol": "WIF", "chain": "solana", "address": "Wif111"},
                 {"symbol": "CAKE", "chain": "binance-smart-chain", "address": "0xCAKE"},
                 {"symbol": "ARB", "chain": "arbitrum-one", "address": "0xARB"}]
    boosts = {("ethereum", "0xdead"), ("bsc", "0xcake"), ("solana", "other")}
    assert dexboost.boosted_symbols(contracts, boosts) == ["CAKE", "PEPE"]


def test_listing_section_warns_boosted():
    lines = format_listing_micin([], {}, ["PEPE"], boosted=["PEPE"])
    text = "\n".join(lines)
    assert "Micin terpilih: PEPE" in text
    assert "dipromosikan berbayar di DexScreener: PEPE" in text
    assert format_listing_micin([], {}, [], boosted=["PEPE"]) != []


def test_morning_listing_section_uses_boosts(monkeypatch):
    from datetime import datetime, timezone

    from hedge.pipeline import morning
    from hedge.store import db

    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    monkeypatch.setattr(db, "all_listings", lambda: [])
    monkeypatch.setattr(db, "contracts_for", lambda syms: [{"symbol": "PEPE", "chain": "ethereum",
                                                            "address": "0xDEAD"}] if "PEPE" in syms else [])
    monkeypatch.setattr(dexboost, "boosted", lambda: {("ethereum", "0xdead")})
    text = "\n".join(morning._listing_section(now, ["PEPE"]))
    assert "dipromosikan berbayar di DexScreener: PEPE" in text


def test_morning_listing_section_survives_boost_failure(monkeypatch):
    from datetime import datetime, timezone

    from hedge.pipeline import morning
    from hedge.store import db

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(db, "all_listings", lambda: [])
    monkeypatch.setattr(db, "contracts_for", lambda syms: [])
    monkeypatch.setattr(dexboost, "boosted", boom)
    text = "\n".join(morning._listing_section(datetime(2026, 12, 4, tzinfo=timezone.utc), ["PEPE"]))
    assert "Micin terpilih: PEPE" in text
