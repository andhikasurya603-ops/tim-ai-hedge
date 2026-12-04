"""Derivatif crypto per koin dari Gate: funding, open interest, likuidasi, rasio long/short."""
import pytest

from hedge.data import derivatives
from hedge.data.derivatives import Derivs
from hedge.data.derivatives import snapshot as real_snapshot  # conftest mengganti derivatives.snapshot

STATS = [{"time": 1_796_000_000 + i * 86400, "open_interest_usd": 100e6 + i * 5e6, "long_liq_usd": 1e6 * i,
          "short_liq_usd": 2e5 * i, "lsr_account": 2.5} for i in range(8)]


@pytest.fixture
def gate(monkeypatch):
    seen = []

    def get(url, params=None, **k):
        seen.append((url, params))
        if "NOPE" in url or (params or {}).get("contract") == "NOPE_USDT":
            raise RuntimeError("HTTP 400 CONTRACT_NOT_FOUND")
        if url.endswith("/contracts/SOL_USDT"):
            return {"funding_rate": "0.0002", "funding_interval": 14400}
        if url.endswith("/contract_stats"):
            return STATS
        raise AssertionError(url)

    monkeypatch.setattr(derivatives.relay, "get_json", get)
    return seen


def test_snapshot_parses_gate(gate):
    d = real_snapshot("sol")
    assert d.funding_pct == 0.04  # 0,02% per 4 jam = 0,04% per 8 jam
    assert d.oi_usd == 135e6
    assert round(d.oi_chg_7d_pct, 1) == 35.0  # 135 vs 100 juta
    assert d.long_liq_usd == 6e6 and d.short_liq_usd == 1.2e6  # hari penuh terakhir (indeks -2)
    assert d.long_short_ratio == 2.5


def test_snapshot_none_without_contract(gate):
    assert real_snapshot("NOPE") is None


def test_lines_and_ai_dict():
    d = Derivs(funding_pct=0.05, oi_usd=135e6, oi_chg_7d_pct=35.0, long_liq_usd=6e6, short_liq_usd=1.2e6,
               long_short_ratio=2.5)
    text = "\n".join(derivatives.lines(d))
    assert "Funding (Gate): +0,05% per 8 jam — terlalu panas" in text
    assert "Open interest: US$135 jt, +35% dalam 7 hari" in text
    assert "Likuidasi kemarin: long US$6 jt · short US$1,2 jt" in text
    assert "Rasio akun long:short 2,5" in text
    assert derivatives.as_dict(d)["funding_pct_per_8jam"] == 0.05


def test_crypto_whale_view_includes_derivatives(monkeypatch):
    from datetime import datetime, timezone

    from hedge.whale import stocks

    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(stocks.db, "activity", lambda sym, since: [])
    monkeypatch.setattr(stocks.derivatives, "snapshot", lambda base: Derivs(0.01, 50e6, -5.0, 0, 0, 1.1))
    v = stocks.crypto_whale_view("SOL", now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert v.data["derivatif"]["open_interest_usd"] == 50e6
    assert any("Open interest" in line for line in v.lines)


def test_crypto_whale_view_survives_derivatives_failure(monkeypatch):
    from datetime import datetime, timezone

    from hedge.whale import stocks

    def boom(base):
        raise RuntimeError("x")

    monkeypatch.setattr(stocks.db, "intel_for", lambda m, s, days=7: [])
    monkeypatch.setattr(stocks.db, "activity", lambda sym, since: [])
    monkeypatch.setattr(stocks.derivatives, "snapshot", boom)
    v = stocks.crypto_whale_view("SOL", now=datetime(2026, 12, 4, tzinfo=timezone.utc))
    assert "derivatif" not in v.data
    assert any("Derivatif: data Gate gagal" in line for line in v.lines)
