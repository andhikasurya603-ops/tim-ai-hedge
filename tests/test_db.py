"""Tes DB terhadap Supabase lokal (`supabase start`). Dilewati kalau SUPABASE_URL tidak ada."""
import os
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("SUPABASE_URL"), reason="SUPABASE_URL tidak di-set")

DB_URL = os.environ.get("SUPABASE_DB_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres")


@pytest.fixture
def db():
    import psycopg

    from hedge.store import db as store

    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("truncate events, positions, recommendations, runs, equity_snapshots, assets restart identity cascade")
        conn.execute("update settings set value = '10000000' where key in ('capital', 'sim_capital')")
    yield store


def make_pick(symbol="BBCA", market="IDX", tier="L1"):
    from hedge.models import Asset, Levels, Pick

    a = Asset(symbol=symbol, market=market, tier=tier, name="x", venues=["aplikasi sekuritas"])
    lv = Levels(entry_low=9400, entry_high=9500, sl=9000, tp1=9900, tp2=10700, rr=3.0, atr=200)
    return Pick(asset=a, style="swing", levels=lv, conviction=8, risk_pct=0.02, thesis="t", bull="b", bear="r",
                sources=["Yahoo Finance"])


def make_sizing():
    from hedge.models import Sizing

    return Sizing(risk_pct=0.02, units=200, lots=2, value=1_900_000, flag=None)


def test_insert_and_open_symbols(db):
    exp = datetime.now(timezone.utc) + timedelta(days=14)
    rid = db.insert_recommendation(make_pick(), make_sizing(), fx_at_entry=1.0, expires_at=exp,
                                   price_source="Yahoo Finance")
    assert isinstance(rid, str) and len(rid) == 36
    assert db.open_keys() == {("IDX", "BBCA")}


def test_status_check_constraint(db):
    import psycopg

    exp = datetime.now(timezone.utc) + timedelta(days=14)
    rid = db.insert_recommendation(make_pick(), make_sizing(), fx_at_entry=1.0, expires_at=exp, price_source="x")
    with psycopg.connect(DB_URL, autocommit=True) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("update recommendations set status = 'ngawur' where id = %s", (rid,))


def test_sim_equity_start_is_10jt(db):
    assert db.sim_equity() == pytest.approx(10_000_000)
    assert db.get_setting("capital") == 10_000_000


def test_settings_roundtrip_and_runs(db):
    db.set_setting("capital", 25_000_000)
    assert db.get_setting("capital") == 25_000_000
    rid = db.run_start("morning")
    db.run_finish(rid, ok=True)
    db.snapshot_equity(datetime.now(timezone.utc).date())
    assert db.micin_exposure("sim") == 0


def test_rls_blocks_anon(db):
    import psycopg

    exp = datetime.now(timezone.utc) + timedelta(days=14)
    db.insert_recommendation(make_pick(), make_sizing(), fx_at_entry=1.0, expires_at=exp, price_source="x")
    with psycopg.connect(DB_URL) as conn:
        with conn.transaction():
            conn.execute("set local role anon")
            for table in ("settings", "recommendations", "positions", "assets", "runs", "events", "equity_snapshots"):
                assert conn.execute(f"select count(*) from {table}").fetchone()[0] == 0
