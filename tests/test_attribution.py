from datetime import datetime, timezone

import pytest

from hedge.agents.roles import Analyzed, FundView, TechView
from hedge.audit import attribution
from hedge.audit.attribution import Opinion, agent_stats, opinions_for, perf_stats, rec_r
from hedge.models import Asset, Levels
from hedge.pipeline import morning
from tests.test_morning import NOW, fake  # noqa: F401  (fixture)

LV = Levels(entry_low=95, entry_high=100, sl=90, tp1=110, tp2=130, rr=3.0, atr=5)


def an(symbol="BBCA", market="IDX", quality=8, fund=None, tok=None, bull="b", bear="r"):
    return Analyzed(asset=Asset(symbol, market, "L1"), style="swing", levels=LV, conviction=8, thesis="t", bull=bull,
                    bear=bear, tech=TechView(symbol=symbol, style="swing", quality=quality, notes=""), fund=fund,
                    tokenomics=tok)


def test_opinions_written_per_rec(fake):  # noqa: F811
    morning.run_morning(NOW)
    assert len(fake.inserted) == 1  # BBCA (NVDA keyakinan 4 dibuang, BTC datanya gagal)
    (rec_id, ops), = fake.opinions
    assert rec_id == "id"
    assert {(o.agent, o.stance) for o in ops} == {("teknikal", "dukung"), ("bull", "dukung"), ("bear", "tolak"),
                                                   ("whale", "dukung")}


def test_opinion_mapping():
    ops = {o.agent: o for o in opinions_for(an(quality=5, fund=FundView(symbol="BBCA", score=3, notes="")),
                                            {"asing_net_5h": -2e9})}
    assert ops["teknikal"].stance == "netral" and ops["teknikal"].score == 5
    assert ops["fundamental"].stance == "tolak"
    assert ops["whale"].stance == "tolak"
    crypto = {o.agent: o for o in opinions_for(an("PEPE", "CRYPTO", quality=4, tok={"score": 8}, bull="-",
                                                  bear="-"), {"smart_money_beli_7h": 2})}
    assert crypto["teknikal"].stance == "tolak" and crypto["tokenomics"].stance == "dukung"
    assert "bull" not in crypto and "bear" not in crypto  # debat dilewati → tidak ada pendapat
    assert crypto["whale"].stance == "dukung"
    us = {o.agent: o for o in opinions_for(an("NVDA", "US"), {"form4_90h": {"bersih_usd": -5e6}})}
    assert us["whale"].stance == "tolak"
    assert "whale" not in {o.agent for o in opinions_for(an(), None)}


def rec(id_, status, *, fill=100.0, market="IDX", tier="L1", style="swing"):
    return {"id": id_, "status": status, "fill_price": fill, "sl": 90.0, "tp1": 110.0, "tp2": 130.0,
            "market": market, "tier": tier, "style": style}


def test_rec_r_uses_half_at_tp1():
    assert rec_r(rec("a", "tp2"), [("tp1", 110.0), ("tp2", 130.0)]) == pytest.approx(0.5 * 1 + 0.5 * 3)
    assert rec_r(rec("b", "trailing"), [("tp1", 110.0), ("trailing", 100.0)]) == pytest.approx(0.5)
    assert rec_r(rec("c", "sl"), [("sl", 90.0)]) == pytest.approx(-1.0)
    assert rec_r(rec("d", "tidak_terisi", fill=None), [("tidak_terisi", 101.0)]) is None


def test_agent_stat_excludes_unfilled():
    recs = [rec("a", "tp2"), rec("b", "sl"), rec("c", "tidak_terisi", fill=None)]
    events = {"a": [("tp1", 110.0), ("tp2", 130.0)], "b": [("sl", 90.0)], "c": [("tidak_terisi", 101.0)]}
    ops = {"a": [Opinion("teknikal", "dukung", 8), Opinion("bear", "tolak")],
           "b": [Opinion("teknikal", "dukung", 7), Opinion("bear", "tolak")],
           "c": [Opinion("teknikal", "dukung", 9), Opinion("bear", "tolak")]}
    stats = {s.agent: s for s in agent_stats(recs, events, ops)}
    t = stats["teknikal"]
    assert t.n == 2 and t.win_rate_when_dukung == pytest.approx(0.5)
    assert t.avg_r_when_dukung == pytest.approx((2.0 - 1.0) / 2)
    assert t.win_rate_when_tolak is None
    assert stats["bear"].win_rate_when_tolak == pytest.approx(0.5) and stats["bear"].avg_r_when_dukung is None


def test_performance_report_groups_market_tier_style():
    recs = [rec("a", "tp2"), rec("b", "sl"), rec("c", "sl", market="US"), rec("d", "tidak_terisi", fill=None)]
    events = {"a": [("tp1", 110.0), ("tp2", 130.0)], "b": [("sl", 90.0)], "c": [("sl", 90.0)]}
    rows = {(p.market, p.tier, p.style): p for p in perf_stats(recs, events)}
    assert rows[("IDX", "L1", "swing")].n == 2 and rows[("IDX", "L1", "swing")].win_rate == pytest.approx(0.5)
    assert rows[("US", "L1", "swing")].avg_r == pytest.approx(-1.0)
    assert sum(p.n for p in rows.values()) == 3


def test_agent_report_reads_db(monkeypatch):
    since = datetime(2026, 11, 27, tzinfo=timezone.utc)
    monkeypatch.setattr(attribution.db, "finished_recs", lambda s: [rec("a", "sl")] if s == since else [])
    monkeypatch.setattr(attribution.db, "rec_events", lambda ids: {"a": [("sl", 90.0)]})
    monkeypatch.setattr(attribution.db, "opinions_for", lambda ids: {"a": [Opinion("whale", "dukung")]})
    (s,) = attribution.agent_report(since)
    assert s.agent == "whale" and s.n == 1 and s.win_rate_when_dukung == 0
