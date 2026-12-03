"""Tes DB Fase 3 terhadap Supabase lokal. Dilewati kalau SUPABASE_URL tidak ada."""
import os
from datetime import datetime, timezone

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("SUPABASE_URL"), reason="SUPABASE_URL tidak di-set")
DB_URL = os.environ.get("SUPABASE_DB_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres")
T0 = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DB_URL, autocommit=True) as c:
        c.execute("truncate wallet_activity, listings, coin_health, wallets, token_contracts, onchain_cursors "
                  "restart identity cascade")
        c.execute("""update settings set value = '{"etherscan": 10, "helius": 100}' where key = 'onchain_budget'""")
        c.execute("update settings set value = '{}' where key = 'onchain_used'")
        yield c


def test_activity_unique_tx(conn):
    from hedge.store import db

    row = {"chain": "ethereum", "address": "0xabc", "symbol": "PEPE", "direction": "beli", "amount": 1000.0,
           "value_idr": 5_000_000.0, "tx_hash": "0xt1", "at": T0}
    assert db.insert_activity([row, dict(row)]) == 1
    assert db.insert_activity([row]) == 0  # transaksi yang sama tidak disimpan dua kali
    got = db.activity("PEPE", datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert len(got) == 1 and got[0]["direction"] == "beli" and got[0]["address"] == "0xabc"


def test_listing_status_transitions_stored(conn):
    from hedge.store import db

    db.upsert_listings([{"exchange": "Tokocrypto", "symbol": "NEWC", "status": "diumumkan", "announced_at": T0,
                         "source_url": "https://x/a", "seeded": False}])
    assert db.listing_status("Tokocrypto", "NEWC")["status"] == "diumumkan"
    db.upsert_listings([{"exchange": "Tokocrypto", "symbol": "NEWC", "status": "aktif", "live_at": T0}])
    st = db.listing_status("Tokocrypto", "NEWC")
    assert st["status"] == "aktif" and st["source_url"] == "https://x/a" and st["missing_runs"] == 0
    db.upsert_listings([{"exchange": "Tokocrypto", "symbol": "NEWC", "status": "delist", "delisted_at": T0,
                         "missing_runs": 2}])
    st = db.listing_status("Tokocrypto", "NEWC")
    assert st["status"] == "delist" and st["missing_runs"] == 2
    assert db.listing_status("Pintu", "NEWC") is None


def test_health_roundtrip(conn):
    from hedge.store import db

    db.save_health({"symbol": "PEPE", "top10_pct": 0.42, "unlock_30d_pct": None, "volume_24h_idr": 8e9,
                    "security_flags": {"is_honeypot": False}, "ok": True, "reasons": ["unlock tidak diketahui"],
                    "checked_at": T0})
    h = db.get_health("PEPE")
    assert h["ok"] is True and h["top10_pct"] == pytest.approx(0.42) and h["unlock_30d_pct"] is None
    assert h["reasons"] == ["unlock tidak diketahui"] and h["security_flags"] == {"is_honeypot": False}
    assert db.get_health("NOPE") is None


def test_wallet_upsert_keeps_first_seen(conn):
    from hedge.store import db

    db.upsert_wallet("ethereum", "0xabc", "anomali", score=0.3, first_seen=T0)
    db.upsert_wallet("ethereum", "0xabc", "smart_money", score=0.8)
    row = conn.execute("select label, score, first_seen from wallets where address = '0xabc'").fetchone()
    assert row[0] == "smart_money" and float(row[1]) == pytest.approx(0.8) and row[2] == T0


def test_take_onchain_daily_and_monthly(conn):
    def take(p, n, at):
        return conn.execute("select take_onchain(%s, %s, %s)", (p, n, at)).fetchone()[0]

    assert take("etherscan", 10, T0) is True
    assert take("etherscan", 1, T0) is False  # kuota harian Etherscan habis
    assert take("etherscan", 1, datetime(2026, 12, 3, 17, 1, tzinfo=timezone.utc)) is True  # hari WIB baru
    assert take("helius", 60, T0) is True
    assert take("helius", 60, datetime(2026, 12, 20, tzinfo=timezone.utc)) is False  # bulan yang sama
    assert take("helius", 60, datetime(2027, 1, 2, tzinfo=timezone.utc)) is True  # bulan baru
    used = conn.execute("select value from settings where key = 'onchain_used'").fetchone()[0]
    assert used["helius"] == 60 and used["month"] == "2027-01"


def test_market_alert_seeded(conn):
    v = conn.execute("select value from settings where key = 'market_alert'").fetchone()[0]
    assert v["btc_drop_1h"] == -0.05 and v["cooldown_h"] == 6 and v["arb"]["temp_pct"] == 0.07
