"""Tes sinkronisasi Python -> Supabase untuk Web Pendamping (`check_history`, `screener_snapshot`, `serialize_candidates`)."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd

from hedge.analysis import screener
from hedge.analysis.screener import ScreenCandidate
from hedge.models import Asset, Levels


def test_serialize_candidates_json_safe():
    asset = Asset(
        symbol="BBCA",
        market="IDX",
        tier="AMAN",
        name="Bank Central Asia",
        venues=("IDX",),
        quote_ccy="IDR",
    )
    cand = ScreenCandidate(
        asset=asset,
        strategy="PULLBACK",
        style="SWING",
        score=0.81234,
        levels=Levels(
            entry_low=9400.0,
            entry_high=9600.0,
            sl=9050.0,
            tp1=10250.0,
            tp2=11100.0,
            rr=2.45,
            atr=185.0,
        ),
        metrics={"close": 9525.0, "rsi14": 46.2, "vol_ratio": 1.35, "win_prob": 0.64},
        fund={"piotroski": 8, "altman_z": 4.1},
    )
    out = screener.serialize_candidates([cand])
    assert len(out) == 1
    row = out[0]
    assert row["symbol"] == "BBCA"
    assert row["market"] == "IDX"
    assert row["tier"] == "AMAN"
    assert row["score"] == 0.8123
    assert row["venues"] == ["IDX"]
    assert row["levels"]["sl"] == 9050.0
    assert row["levels"]["rr"] == 2.45
    assert row["metrics"]["win_prob"] == 0.64
    assert row["fund"] == {"piotroski": 8, "altman_z": 4.1}


def test_db_check_history_helpers(monkeypatch):
    from hedge.store import db

    fake_table = MagicMock()
    fake_table.insert.return_value.execute.return_value = MagicMock(data=[{"id": "1"}])
    fake_table.select.return_value.order.return_value.limit.return_value.execute.return_value = MagicMock(
        data=[{"id": "1", "symbol": "NVDA", "market": "US", "stance": "BELI"}]
    )
    fake_client = MagicMock()
    fake_client.table.return_value = fake_table
    monkeypatch.setattr(db, "client", lambda: fake_client)

    db.insert_check_history({"symbol": "NVDA", "market": "US", "stance": "BELI"})
    fake_client.table.assert_called_with("check_history")
    fake_table.insert.assert_called_once()

    rows = db.recent_check_history(limit=10)
    assert len(rows) == 1
    assert rows[0]["symbol"] == "NVDA"
    fake_table.select.return_value.order.return_value.limit.assert_called_with(10)


def test_tasks_screen_persists_screener_snapshot(monkeypatch):
    from hedge.pipeline import tasks

    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    stored: dict[str, object] = {
        "screener_snapshot": {
            "updated_at": "2026-12-05T08:00:00+07:00",
            "source": "morning",
            "candidates": [
                {"symbol": "NVDA", "market": "US", "strategy": "TREND", "score": 0.9},
                {"symbol": "TLKM", "market": "IDX", "strategy": "PULLBACK", "score": 0.7},
            ],
            "rotation": {"IDX": []},
        }
    }

    cand = ScreenCandidate(
        asset=Asset("BBCA", "IDX", "AMAN", "Bank Central Asia", ("IDX",), "IDR"),
        strategy="pullback",
        style="swing",
        score=0.88,
        levels=Levels(9400.0, 9600.0, 9000.0, 10200.0, 11000.0, 2.5, 180.0),
        metrics={"close": 9500.0, "rsi14": 44.0, "vol_ratio": 1.4, "cmf20": 0.12},
        fund={"piotroski": 8},
    )

    stored["screener_snapshot"]["candidates"] = [
        {"symbol": "NVDA", "market": "US", "strategy": "trend", "score": 0.9},
        {"symbol": "TLKM", "market": "IDX", "strategy": "pullback", "score": 0.7},
    ]

    with (
        patch.object(tasks.db, "get_setting", side_effect=lambda k: stored.get(k)),
        patch.object(tasks.db, "set_setting", side_effect=lambda k, v: stored.__setitem__(k, v)),
        patch.object(tasks.db, "intel_for", return_value=[]),
        patch.object(tasks.db, "catalysts_between", return_value=[]),
        patch.object(tasks.db, "get_thesis", return_value=None),
        patch.object(tasks.stocks, "whale_view", return_value=None),
        patch.object(tasks.macro, "cached_macro_view", return_value=(None, MagicMock(stance="NORMAL"))),
        patch.object(tasks.roles, "curate_screener", return_value=MagicMock(picks=[], notes="OK")),
        patch.object(tasks, "_screen_candidates", return_value=([cand], None)),
    ):
        html = tasks._screen("pullback", "IDX")

    assert "BBCA" in html
    snap = stored["screener_snapshot"]
    assert isinstance(snap, dict)
    assert snap["source"] == "screen:IDX:pullback"
    assert snap["rotation"] == {"IDX": []}
    syms = [(c["symbol"], c["strategy"]) for c in snap["candidates"]]
    assert ("BBCA", "pullback") in syms
    assert ("NVDA", "trend") in syms
    # Strategy pullback di IDX diganti hasil terbaru, jadi TLKM pullback sebelumnya tidak duplikat
    assert ("TLKM", "pullback") not in syms
