"""Tes cache 7 hari untuk metrik fundamental (Supabase settings)."""
from datetime import datetime, timedelta, timezone

from hedge.analysis import fundamentals


def test_fundamentals_uses_fresh_cache_and_refreshes_stale(monkeypatch):
    store: dict = {}
    calls: list[str] = []

    class FakeTicker:
        def __init__(self, t):
            calls.append(t)
            self.info = {"returnOnEquity": 0.22, "trailingPE": 14.0, "sector": "Financial Services"}

    import yfinance as yf
    monkeypatch.setattr(yf, "Ticker", FakeTicker)
    monkeypatch.setattr(fundamentals, "_db_get", lambda k: store.get(k))
    monkeypatch.setattr(fundamentals, "_db_set", lambda k, v: store.__setitem__(k, v))

    now = datetime(2026, 12, 6, tzinfo=timezone.utc)
    m1 = fundamentals.metrics("BBCA", "IDX", now=now)
    assert m1["roe"] == 0.22
    assert calls == ["BBCA.JK"]

    # Panggilan ke-2 dalam 7 hari memakai cache (tidak memanggil yfinance lagi)
    m2 = fundamentals.metrics("BBCA", "IDX", now=now + timedelta(days=3))
    assert m2 == m1
    assert calls == ["BBCA.JK"]

    # Lewat 7 hari -> refresh dari yfinance
    m3 = fundamentals.metrics("BBCA", "IDX", now=now + timedelta(days=8))
    assert m3 == m1
    assert calls == ["BBCA.JK", "BBCA.JK"]
