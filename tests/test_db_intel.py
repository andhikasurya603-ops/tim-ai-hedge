"""Tes DB Fase 2 terhadap Supabase lokal. Dilewati kalau SUPABASE_URL tidak ada."""
import os
from datetime import datetime, timezone

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("SUPABASE_URL"), reason="SUPABASE_URL tidak di-set")
DB_URL = os.environ.get("SUPABASE_DB_URL", "postgresql://postgres:postgres@127.0.0.1:54322/postgres")


@pytest.fixture
def conn():
    import psycopg

    with psycopg.connect(DB_URL, autocommit=True) as c:
        c.execute("truncate intel_assets, intel_items, theses, thesis_history, catalysts restart identity cascade")
        c.execute("""update settings set value = '{"morning":34,"morning_cio":6,"cek":60,"intel":80,"evening":10}'
                     where key = 'ai_budget'""")
        c.execute("update settings set value = '{}' where key = 'ai_used'")
        yield c


def take(conn, job, at, n=1):
    return conn.execute("select take_budget(%s, %s, %s)", (job, n, at)).fetchone()[0]


def test_budget_blocks_after_limit(conn):
    at = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)
    assert all(take(conn, "evening", at) for _ in range(10))
    assert take(conn, "evening", at) is False
    assert take(conn, "cek", at) is True


def test_budget_resets_on_new_jakarta_day(conn):
    before = datetime(2026, 12, 3, 16, 59, tzinfo=timezone.utc)  # 23.59 WIB
    after = datetime(2026, 12, 3, 17, 1, tzinfo=timezone.utc)  # 00.01 WIB
    assert take(conn, "evening", before, 10) is True
    assert take(conn, "evening", before) is False
    assert take(conn, "evening", after) is True


def test_budget_take_via_python(conn):
    from hedge.agents import budget

    assert budget.take("intel") is True


def item(url, title="Judul", assets=(("IDX", "BBCA"),)):
    from hedge.intel.normalize import IntelItem, make_hash

    return IntelItem(kind="fakta_resmi", source="bei", source_market="IDX", source_url=url, hash=make_hash(url),
                     title=title, summary="", published_at=datetime.now(timezone.utc), assets=list(assets))


def test_upsert_intel_dedupes_by_hash(conn):
    from hedge.store import db

    new = db.upsert_intel([item("https://idx.co.id/a?utm_source=x"), item("https://idx.co.id/b")])
    assert len(new) == 2
    again = db.upsert_intel([item("https://IDX.co.id/a"), item("https://idx.co.id/c")])
    assert [i.source_url for i in again] == ["https://idx.co.id/c"]
    got = db.intel_for("IDX", "BBCA")
    assert len(got) == 3


def test_save_thesis_increments_version_and_history(conn):
    from hedge.store import db

    assert db.get_thesis("IDX", "BBCA") is None
    db.save_thesis("IDX", "BBCA", {"story": "a"}, [], "awal", ["x"])
    db.save_thesis("IDX", "BBCA", {"story": "b"}, [{"kind": "lainnya"}], "intel baru", ["y"])
    t = db.get_thesis("IDX", "BBCA")
    assert t["version"] == 2 and t["body"]["story"] == "b"
    assert conn.execute("select count(*) from thesis_history where symbol='BBCA'").fetchone()[0] == 2


def test_catalysts_upsert_and_between(conn):
    from datetime import date

    from hedge.store import db

    rows = [{"date": "2026-12-10", "market": "US", "symbol": None, "kind": "fomc", "title": "FOMC", "source_url": "x"},
            {"date": "2026-12-20", "market": "IDX", "symbol": "BBCA", "kind": "dividen", "title": "Cum date",
             "source_url": "y"}]
    db.upsert_catalysts(rows)
    db.upsert_catalysts(rows)
    assert len(db.catalysts_between(date(2026, 12, 1), date(2026, 12, 31))) == 2
    assert len(db.catalysts_between(date(2026, 12, 1), date(2026, 12, 31), keys={("IDX", "BBCA")})) == 1


def test_add_tokens_per_provider(conn):
    from hedge.agents import budget

    budget.add_tokens("gemini", 120)
    budget.add_tokens("gemini", 30)
    budget.add_tokens("groq", 5)
    used = conn.execute("select value from settings where key='ai_used'").fetchone()[0]
    assert used["tokens"] == {"gemini": 150, "groq": 5}


def test_seed_reputation_and_recent_intel(conn):
    from hedge.store import db

    conn.execute("truncate source_reputation")
    db.seed_reputation({"cnbcid": 0.75, "r_wsb": 0.2})
    conn.execute("update source_reputation set hits = 3 where source = 'cnbcid'")
    db.seed_reputation({"cnbcid": 0.1, "baru": 0.5})  # tidak menimpa yang ada
    reps = db.source_reputation()
    assert reps["cnbcid"] == {"prior": 0.75, "hits": 3, "misses": 0} and "baru" in reps

    a = item("https://idx.co.id/r1")
    db.upsert_intel([a])
    got = db.recent_intel(48)
    assert [g.hash for g in got] == [a.hash] and got[0].id
    got[0].story_id = "22222222-2222-2222-2222-222222222222"
    got[0].independent_sources = 3
    db.update_stories(got)
    row = conn.execute("select story_id::text, independent_sources from intel_items").fetchone()
    assert row == ("22222222-2222-2222-2222-222222222222", 3)


def test_thesis_trigger_dedup(conn):
    from hedge.store import db

    db.save_thesis("CRYPTO", "APT", {"story": "x"}, [], "awal", [])
    assert db.thesis_triggered("CRYPTO", "APT", 1, "gugur:unlock_besar") is False
    db.log_thesis_trigger("CRYPTO", "APT", 1, {"story": "x"}, "gugur:unlock_besar", "unlock 5%")
    assert db.thesis_triggered("CRYPTO", "APT", 1, "gugur:unlock_besar") is True
    assert db.thesis_triggered("CRYPTO", "APT", 2, "gugur:unlock_besar") is False
