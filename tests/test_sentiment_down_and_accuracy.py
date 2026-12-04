"""Tes TDD Batch 5: Backlog #8 (alert sentimen turun) dan #9 (rapor akurasi alert sentimen 1/3/5 hari)."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from hedge.audit import sentiment_accuracy
from hedge.intel import sentiment_alert
from hedge.intel.normalize import IntelItem
from hedge.models import Asset

NOW = datetime(2026, 12, 4, 4, 0, tzinfo=timezone.utc)  # 11.00 WIB


def _item(sym, kind, imp, direction, url, *, cred=None, market="IDX"):
    return IntelItem(kind=kind, source="bei", source_market=market, source_url=url,
                     title=f"Kabar {sym} {url}", published_at=NOW - timedelta(hours=2),
                     assets=[(market, sym)], importance=imp, direction=direction, credibility=cred)


def test_negative_sentiment_alerts_only_for_tracked_assets():
    by_key = {("IDX", "BBCA"): Asset("BBCA", "IDX", "L1", name="Bank Central Asia"),
              ("IDX", "TLKM"): Asset("TLKM", "IDX", "L1", name="Telkom")}
    items = [
        _item("BBCA", "fakta_resmi", "tinggi", "negatif", "https://idx.co.id/1"),
        _item("TLKM", "fakta_resmi", "tinggi", "negatif", "https://idx.co.id/2"),
    ]
    tracked = {("IDX", "BBCA")}
    cands = sentiment_alert.candidates_down(items, by_key, tracked, now=NOW)
    assert [c.key for c in cands] == [("IDX", "BBCA")]
    assert cands[0].score == pytest.approx(3.0)


def test_negative_sentiment_rumor_alone_never_triggers():
    by_key = {("IDX", "BBCA"): Asset("BBCA", "IDX", "L1")}
    items = [
        _item("BBCA", "rumor", "tinggi", "negatif", "https://t.me/1", cred=0.9),
        _item("BBCA", "rumor", "tinggi", "negatif", "https://t.me/2", cred=0.9),
    ]
    assert sentiment_alert.candidates_down(items, by_key, {("IDX", "BBCA")}, now=NOW) == []


def test_run_down_sends_and_records_history():
    by_key = {("IDX", "BBCA"): Asset("BBCA", "IDX", "L1", name="BCA")}
    items = [_item("BBCA", "fakta_resmi", "tinggi", "negatif", "https://idx.co.id/bad")]
    state, sent, recorded = {}, [], []
    df = pd.DataFrame({"close": [10000, 9900, 9800, 9700, 9600, 9500, 9400], "volume": [1e6] * 7})
    out = sentiment_alert.run_down(
        NOW, items, by_key, {("IDX", "BBCA")},
        get=lambda k: state.get(k), set_=lambda k, v: state.__setitem__(k, v),
        send=lambda t, **kw: sent.append(t), fetch=lambda a, days=60: df,
        record=lambda **kw: recorded.append(kw),
    )
    assert len(out) == 1 and "Sentimen turun: BBCA" in out[0]
    assert len(recorded) == 1 and recorded[0]["direction"] == "turun" and recorded[0]["price_at_alert"] == 9400.0
    # Cooldown 3 hari mencegah pengulangan
    out2 = sentiment_alert.run_down(
        NOW + timedelta(hours=1), items, by_key, {("IDX", "BBCA")},
        get=lambda k: state.get(k), set_=lambda k, v: state.__setitem__(k, v),
        send=lambda t, **kw: sent.append(t), fetch=lambda a, days=60: df,
        record=lambda **kw: recorded.append(kw),
    )
    assert out2 == []


def test_sentiment_accuracy_evaluates_1_3_5d_vs_benchmark():
    dates = pd.bdate_range("2026-11-20", periods=15)
    # Alert pada 2026-11-24 (index 2): aset naik +2% (1h), +5% (3h), +10% (5h); indeks datar 0%
    asset_closes = [100.0, 100.0, 100.0, 102.0, 103.0, 105.0, 108.0, 110.0] + [110.0] * 7
    bench_closes = [1000.0] * 15
    df_a = pd.DataFrame({"close": asset_closes}, index=dates)
    df_b = pd.DataFrame({"close": bench_closes}, index=dates)

    class FakeDb:
        def __init__(self):
            self.rows = [{
                "id": "a1", "alerted_at": "2026-11-24T04:00:00+00:00",
                "market": "IDX", "symbol": "BBCA", "direction": "naik",
                "score": 3.5, "price_at_alert": 100.0, "evaluated": False,
            }]
            self.updated = []

        def unevaluated_sentiment_alerts(self, before):
            return [r for r in self.rows if not r["evaluated"]]

        def update_sentiment_alert_eval(self, aid, patch):
            self.updated.append((aid, patch))
            for r in self.rows:
                if r["id"] == aid:
                    r.update(patch)

        def recent_evaluated_sentiment_alerts(self, since):
            return [r for r in self.rows if r["evaluated"]]

    fdb = FakeDb()

    def fetch(asset, days=60):
        return df_b if asset.symbol in ("^JKSE", "SPY", "BTC") else df_a

    rep = sentiment_accuracy.evaluate(datetime(2026, 12, 6, tzinfo=timezone.utc), fetch=fetch, db_mod=fdb)
    assert len(fdb.updated) == 1
    patch = fdb.updated[0][1]
    assert patch["ret_1d"] == pytest.approx(0.02)
    assert patch["ret_3d"] == pytest.approx(0.05)
    assert patch["ret_5d"] == pytest.approx(0.10)
    assert rep.up_n == 1 and rep.up_win_5d == pytest.approx(1.0)
    lines = sentiment_accuracy.format_report(rep)
    assert any("Akurasi alert sentimen" in l for l in lines)
    assert any("+10%" in l for l in lines)
