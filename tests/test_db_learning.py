"""Tes DB Fase 4 terhadap Supabase lokal. Dilewati kalau SUPABASE_URL tidak ada."""
import os
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("SUPABASE_URL"), reason="SUPABASE_URL tidak di-set")

NOW = datetime.now(timezone.utc)


@pytest.fixture
def conn():
    import psycopg

    from tests.test_db import DB_URL

    with psycopg.connect(DB_URL, autocommit=True) as c:
        c.execute("truncate events, positions, recommendations, intel_items, source_reputation restart identity cascade")
        yield c
        c.execute("truncate events, positions, recommendations, intel_items, source_reputation restart identity cascade")


def _rec(conn, status, fill=100.0):
    return conn.execute(
        "insert into recommendations (market,symbol,tier,style,quote_ccy,entry_low,entry_high,sl,tp1,tp2,rr,atr,"
        "trail_mult,conviction,risk_pct,status,status_at,expires_at,fill_price) values "
        "('IDX','BBCA','L1','swing','IDR',95,100,90,110,130,3,5,1.5,8,0.02,%s,now(),now()+interval '5 days',%s) "
        "returning id", (status, fill)).fetchone()[0]


def test_attribution_roundtrip(conn):
    from hedge.audit import attribution
    from hedge.audit.attribution import Opinion
    from hedge.store import db

    a, b = str(_rec(conn, "tp2")), str(_rec(conn, "aktif"))
    conn.execute("insert into events (rec_id, kind, price, at) values (%s,'tp1',110,now()-interval '1 hour'),"
                 "(%s,'tp2',130,now())", (a, a))
    db.insert_opinions(a, [Opinion("teknikal", "dukung", 8, "x"), Opinion("bear", "tolak")])
    db.insert_opinions(a, [Opinion("teknikal", "dukung", 9, "y")])  # upsert, tidak dobel
    recs = db.finished_recs(NOW - timedelta(days=1))
    assert [r["id"] for r in recs] == [a]
    assert db.rec_events([a]) == {a: [("tp1", 110.0), ("tp2", 130.0)]}
    stats = {s.agent: s for s in attribution.agent_report(NOW - timedelta(days=1))}
    assert stats["teknikal"].n == 1 and stats["teknikal"].avg_r_when_dukung == pytest.approx(2.0)
    assert b not in db.opinions_for([a, b]) or db.opinions_for([a, b])[b] == []


def test_discipline_queries(conn):
    from hedge.store import db

    r = str(_rec(conn, "sl"))
    p = conn.execute("insert into positions (source, rec_id, symbol, market, qty, qty_open, entry_price) "
                     "values ('user', %s, 'BBCA', 'IDX', 100, 100, 101) returning id", (r,)).fetchone()[0]
    conn.execute("insert into events (position_id, rec_id, kind, price) values (%s, %s, 'sl', 90)", (p, r))
    rows = db.user_positions_since(NOW - timedelta(days=7))
    assert [x["id"] for x in rows] == [str(p)]
    assert db.position_events([str(p)])[str(p)][0][0] == "sl"
    assert db.recs_by_ids([r])[r]["entry_high"] == 100


def test_reputation_queries(conn):
    from hedge.store import db

    def item(kind, direction, h, days):
        i = conn.execute("insert into intel_items (kind, source, source_url, hash, title, published_at, direction) "
                         "values (%s, 'kanal_x', 'https://x', %s, 't', now() - %s * interval '1 day', %s) returning id",
                         (kind, h, days, direction)).fetchone()[0]
        conn.execute("insert into intel_assets (intel_id, market, symbol) values (%s, 'IDX', 'BBCA')", (i,))
        return str(i)

    rid = item("rumor", "positif", "h1", 5)
    item("fakta_resmi", "positif", "h2", 2)
    (r,) = db.rumors_unscored(NOW - timedelta(days=30))
    assert r["id"] == rid and r["assets"] == [("IDX", "BBCA")]
    assert len(db.official_for("IDX", "BBCA", NOW - timedelta(days=5), NOW)) == 1
    db.add_reputation("kanal_x", 1, 0)
    db.add_reputation("kanal_x", 0, 2)
    assert conn.execute("select hits, misses from source_reputation where source='kanal_x'").fetchone() == (1, 2)
    db.mark_rumor_scored(rid, "hit")
    assert db.rumors_unscored(NOW - timedelta(days=30)) == []
