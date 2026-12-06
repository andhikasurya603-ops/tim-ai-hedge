"""Tes distribusi on-chain, smart money menjual, dan pelaku akumulasi/distribusi saham (KSEI/Form 4)."""
from datetime import datetime, timedelta, timezone

from hedge.intel import importance
from hedge.intel.normalize import IntelItem
from hedge.onchain import anomaly, labels
from hedge.onchain.anomaly import Activity
from hedge.pipeline import intel, onchain

NOW = datetime(2026, 12, 6, 6, 0, tzinfo=timezone.utc)


def test_anomaly_detects_repeated_distribution_with_actor_name():
    acts = [
        Activity("ethereum", "0x111111111111111111111111111111111111aaaa", "PEPE",
                 "jual" if i < 2 else "ke_exchange", 100.0, f"tx{i}", NOW - timedelta(hours=i + 1))
        for i in range(3)
    ]
    sigs = anomaly.detect(
        "PEPE", acts, volume_24h=1000.0, circulating=100_000.0, now=NOW,
        labels=lambda c, a: None,
        who=lambda c, a: "whale 0x1111…aaaa",
    )
    dist = [s for s in sigs if s.kind == "distribusi_berulang"]
    assert len(dist) == 1
    assert "whale 0x1111…aaaa" in dist[0].summary and "menjual/distribusi 3 kali" in dist[0].summary


def test_smart_items_handles_buy_and_sell_with_who(monkeypatch):
    from hedge.data import listings

    monkeypatch.setattr(listings, "crypto_listings", lambda: listings.CryptoListings(
        by_symbol={"SOL": ["Tokocrypto", "Pintu"]}, live={}, warnings=[]))
    monkeypatch.setattr(labels, "entity_name", lambda c, a: f"smart money {a[:6]}…{a[-4:]}")
    moves = [
        ("SOL", "solana", ["So11111111111111111111111111111111111111112"], 50.0, "beli"),
        ("SOL", "solana", ["So22222222222222222222222222222222222222223"], 80.0, "jual"),
    ]
    out = onchain._smart_items(moves, NOW, [])
    assert len(out) == 2
    assert "membeli (akumulasi)" in out[0][0] and "smart money So1111…1112" in out[0][0]
    assert "menjual/distribusi" in out[1][0] and "smart money So2222…2223" in out[1][0]
    assert out[1][1].direction == "negatif" and out[1][1].importance == "tinggi"


def test_stock_ownership_flow_note_shows_who_bought_and_sold():
    ksei_sell = IntelItem(
        kind="fakta_resmi", source="bei", source_market="IDX", source_url="https://idx.id/1",
        title="BBCA: Laporan Kepemilikan", published_at=NOW, assets=[("IDX", "BBCA")],
        data={"jenis": "kepemilikan", "pemilik": "Budi Santoso", "jabatan": "Direktur",
              "sebelum_pct": 5.5, "setelah_pct": 4.2, "perubahan_lembar": -1_000_000},
    )
    a_sell = importance.keyword_assess(ksei_sell)
    assert a_sell.direction == "negatif" and a_sell.importance == "tinggi"
    msg_ksei = intel.format_alert(ksei_sell, ["BBCA"], "", True)
    assert "Distribusi KSEI" in msg_ksei and "Budi Santoso (Direktur)" in msg_ksei and "jual 1.000.000 lbr" in msg_ksei

    f4_buy = IntelItem(
        kind="fakta_resmi", source="sec", source_market="US", source_url="https://sec.gov/4",
        title="NVDA: Form 4", published_at=NOW, assets=[("US", "NVDA")],
        data={"form": "4", "owner": "Jensen Huang", "owner_title": "CEO",
              "transactions": [{"code": "P", "value": 1_250_000}]},
    )
    a_buy = importance.keyword_assess(f4_buy)
    assert a_buy.direction == "positif" and a_buy.importance == "tinggi"
    msg_f4 = intel.format_alert(f4_buy, ["NVDA"], "", True)
    assert "Akumulasi orang dalam (Form 4)" in msg_f4 and "Jensen Huang (CEO)" in msg_f4
