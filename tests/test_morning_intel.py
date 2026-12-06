from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from hedge.agents import budget, roles
from hedge.intel import catalysts as cat_mod
from hedge.intel import rotation as rot_mod
from hedge.intel.normalize import IntelItem
from hedge.pipeline import morning
from hedge.store import db
from tests.test_morning import NOW, fake  # noqa: F401  (fixture)


def test_rumor_only_pick_rejected(monkeypatch):
    with pytest.raises(ValidationError):
        roles.CioPick(symbol="S0", conviction=8, thesis="x", reasons=[{"kind": "rumor", "ref": "kabar akuisisi"}])
    with pytest.raises(ValidationError):
        roles.CioPick(symbol="S0", conviction=8, thesis="x", reasons=[])

    def ask(system, user, schema):
        return schema(picks=[
            {"symbol": "S0", "conviction": 9, "thesis": "rumor", "reasons": [{"kind": "rumor", "ref": "akuisisi"}]},
            {"symbol": "S1", "conviction": 8, "thesis": "ok", "reasons": [{"kind": "rumor", "ref": "a"},
                                                                          {"kind": "teknikal", "ref": "breakout"}]},
        ])

    monkeypatch.setattr(roles, "ask_json", ask)
    picks = roles.cio_decide("US", "normal", [{"symbol": "S0"}, {"symbol": "S1"}])
    assert [p.symbol for p in picks] == ["S1"]  # pick rumor-saja dibuang satu per satu, sisanya tetap
    assert [r.kind for r in picks[0].reasons] == ["rumor", "teknikal"]


def test_report_has_catalyst_and_rotation_sections(fake, monkeypatch):  # noqa: F811
    today = date(2026, 12, 3)
    cats = [cat_mod.Catalyst(date=date(2026, 12, 9), market="US", kind="fomc", title="Rapat FOMC"),
            cat_mod.Catalyst(date=date(2026, 12, 20), market="US", kind="fomc", title="Rapat jauh"),
            cat_mod.Catalyst(date=date(2026, 12, 5), market="IDX", symbol="BBCA", kind="dividen",
                             title="Cum date dividen BBCA")]
    seen = {}

    def collect(d, horizon_days=30, **kw):
        seen["today"] = d
        return cats

    monkeypatch.setattr(cat_mod, "collect_catalysts", collect)
    monkeypatch.setattr(db, "upsert_catalysts", lambda rows: seen.setdefault("upserted", rows))
    monkeypatch.setattr(rot_mod, "rotation_snapshot", lambda now=None: rot_mod.RotationView(
        idx=[rot_mod.Row("IDXFINANCE", "Keuangan", 2.0, 4.0, 1.5, 3.0)],
        us=[rot_mod.Row("XLK", "Teknologi", 3.0, 5.0, 2.0, 2.5)],
        crypto=[rot_mod.Row("ai", "AI", 9.0, None, 8.0, None)]))
    item = IntelItem(kind="fakta_resmi", source="bei", source_url="https://idx.co.id/bbca-dividen",
                     title="BBCA umumkan dividen interim", importance="tinggi", assets=[("IDX", "BBCA")])
    monkeypatch.setattr(db, "intel_for", lambda m, s, days=7: [item] if s == "BBCA" else [])

    text = morning.run_morning(NOW)
    assert seen["today"] == today and len(seen["upserted"]) == 3
    assert "Katalis 7 hari ke depan" in text
    assert "Rapat FOMC" in text and "Cum date dividen BBCA" in text
    assert "Rapat jauh" not in text  # lewat 7 hari
    assert "Rotasi" in text and "Keuangan" in text and "Teknologi" in text and "AI" in text
    from hedge.report.format import format_pick

    pick, sizing, _, _ = fake.inserted[0]
    assert any(u == "https://idx.co.id/bbca-dividen" for _, u in pick.links)
    assert 'href="https://idx.co.id/bbca-dividen"' in format_pick(pick, sizing, compact=False)


def test_budget_exhausted_midway_still_sends_report(fake, monkeypatch):  # noqa: F811
    orig = roles.analyze_market

    def analyze(market, stance, cands, macro_notes="", **kw):
        if market == "US":
            raise budget.BudgetExhausted("morning")
        return orig(market, stance, cands, macro_notes, **kw)

    monkeypatch.setattr(roles, "analyze_market", analyze)
    text = morning.run_morning(NOW)
    assert fake.sent and fake.sent[-1] == text
    assert "BBCA" in text  # hasil yang sudah ada tetap dilaporkan
    assert "kuota AI habis" in text.lower() or "kuota ai habis" in text.lower()
    assert [p.asset.symbol for p, *_ in fake.inserted] == ["BBCA"]


def test_stored_catalysts_merged_into_report(fake, monkeypatch):  # noqa: F811
    stored = [{"date": "2026-12-08", "market": "IDX", "symbol": None, "kind": "lainnya",
               "title": "Rilis inflasi BI tersimpan", "source_url": None, "data": None},
              {"date": "2026-12-05", "market": "US", "symbol": None, "kind": "fomc", "title": "Rapat FOMC",
               "source_url": None, "data": None}]
    monkeypatch.setattr(cat_mod, "collect_catalysts", lambda d, horizon_days=30, **kw: [
        cat_mod.Catalyst(date=date(2026, 12, 5), market="US", kind="fomc", title="Rapat FOMC")])
    monkeypatch.setattr(db, "catalysts_between", lambda d1, d2, keys=None: stored)
    text = morning.run_morning(NOW)
    assert "Rilis inflasi BI tersimpan" in text
    assert text.count("Rapat FOMC") == 1  # katalis yang sama tidak dobel


def test_whale_view_reaches_agents_context(fake, monkeypatch):  # noqa: F811
    seen = {}

    def analyze(market, stance, cands, macro_notes="", *, context=None, notes=None):
        seen[market] = context
        return []

    monkeypatch.setattr(roles, "analyze_market", analyze)
    morning.run_morning(NOW)
    assert seen["IDX"]["whale"] == {"BBCA": {"asing_net_5h": 5e9}}
    assert seen["US"]["whale"] == {"NVDA": {"asing_net_5h": 5e9}}
    assert ("IDX", "BBCA", True) in fake.whale_calls
    fake.whale_calls.clear()
    morning.run_morning(NOW, dry_run=True)
    assert fake.whale_calls and all(save is False for _, _, save in fake.whale_calls)


def test_analyze_market_passes_whale_to_technical(monkeypatch):
    import pandas as pd

    from hedge.models import Asset
    from tests.test_morning import make_df

    got = {}

    def tech(market, items, context=None):
        got["items"] = items
        return [roles.TechView(symbol=i["symbol"], style="swing", quality=1, notes="") for i in items]

    monkeypatch.setattr(roles, "technical_views", tech)
    a = Asset(symbol="BBCA", market="IDX", tier="L1", venues=[])
    roles.analyze_market("IDX", "normal", [(a, make_df([100.0] * 80))], context={"whale": {"BBCA": {"x": 1}}})
    assert got["items"][0]["whale"] == {"x": 1}


def test_report_has_listing_micin_and_whale_sections(fake, monkeypatch):  # noqa: F811
    from hedge.whale import stocks

    recent = NOW.isoformat()
    monkeypatch.setattr(db, "all_listings", lambda: [
        {"exchange": "Tokocrypto", "symbol": "NEWC", "status": "aktif", "live_at": recent, "seeded": False},
        {"exchange": "Pintu", "symbol": "NEWC", "status": "diumumkan", "announced_at": recent, "seeded": False},
        {"exchange": "Triv", "symbol": "OLDC", "status": "aktif", "live_at": "2026-11-01T00:00:00+00:00",
         "seeded": False},
        {"exchange": "FLOQ", "symbol": "SEED", "status": "aktif", "live_at": recent, "seeded": True}])
    monkeypatch.setattr(db, "get_health", lambda s: {"ok": False, "reasons": ["likuiditas tipis"]} if s == "NEWC" else None)
    monkeypatch.setattr(db, "recent_intel", lambda hours=48: [
        IntelItem(kind="onchain", source="onchain", source_url=f"https://etherscan.io/{i}", title=f"KOIN{i}: akumulasi",
                  published_at=NOW, data={"kekuatan": i}) for i in range(7)])
    monkeypatch.setattr(stocks, "top_foreign", lambda now, n=3, save=True: ("2026-12-03", [("BBCA", 4.5e11)],
                                                                            [("TLKM", -1.2e11)]))
    text = morning.run_morning(NOW)
    assert "Listing &amp; Micin" in text and "NEWC" in text and "Tokocrypto, Pintu" in text
    assert "likuiditas tipis" in text and "OLDC" not in text and "SEED" not in text
    assert "🐋 Whale" in text and "KOIN6: akumulasi" in text and "KOIN1" not in text  # 5 terkuat saja
    assert "BBCA +Rp450 M" in text
