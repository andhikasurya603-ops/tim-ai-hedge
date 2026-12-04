"""Sumber harga crypto: Indodax (IDR) → Tokocrypto (IDR) → global (Binance → Gate → KuCoin → OKX) × kurs."""
import time

import httpx
import pandas as pd
import pytest

from hedge.data import prices
from hedge.models import Asset
from tests.conftest import make_df

NOW = int(time.time())


def coin(sym):
    return Asset(symbol=sym, market="CRYPTO", tier="ALT")


def _idx_rows(n, close=1_000_000.0, vol=500.0, step=86400):
    start = NOW - n * step
    return [{"Time": start + i * step, "Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
             "Volume": str(vol)} for i in range(1, n + 1)]


def test_indodax_first_for_idr_pairs(monkeypatch):
    calls = []
    monkeypatch.setattr(prices, "_indodax_bases", lambda: frozenset({"BTC"}))
    monkeypatch.setattr(prices, "_indodax_ohlcv", lambda b, tf, n: (calls.append(("indodax", b, tf)), make_df([9e8] * 70))[1])
    monkeypatch.setattr(prices, "_toko_idr_bases", lambda: frozenset({"BTC"}))
    monkeypatch.setattr(prices, "_toko_ohlcv", lambda *a: pytest.fail("Tokocrypto tidak perlu dipanggil"))
    df = prices.fetch_daily(coin("BTC"))
    assert df["close"].iloc[-1] == 9e8
    assert prices.price_source(coin("BTC")) == "Indodax (IDR)"
    assert calls == [("indodax", "BTC", "1d")]


def test_indodax_parse_and_freshness(monkeypatch):
    def fake_get(url, params=None, **k):
        assert params["symbol"] == "BTCIDR" and params["tf"] == "1D"
        return _idx_rows(100)

    monkeypatch.setattr(prices.relay, "get_json", fake_get)
    df = prices._indodax_ohlcv("BTC", "1d", 100)
    assert list(df.columns) == ["open", "high", "low", "close", "volume"] and len(df) == 100
    assert df["close"].iloc[-1] == 1_000_000.0 and df["volume"].iloc[-1] == 500.0

    monkeypatch.setattr(prices.relay, "get_json", lambda url, params=None, **k: [
        {**r, "Time": r["Time"] - 30 * 86400} for r in _idx_rows(100)])
    assert prices._indodax_ohlcv("BTC", "1d", 100) is None  # basi > 3 hari


def test_indodax_thin_market_skipped(monkeypatch):
    # nilai transaksi harian 1.000.000 × 10 = Rp10 juta < Rp100 juta
    monkeypatch.setattr(prices.relay, "get_json", lambda url, params=None, **k: _idx_rows(100, vol=10))
    assert prices._indodax_ohlcv("ABC", "1d", 100) is None


def test_indodax_hourly_uses_tf_60(monkeypatch):
    seen = {}
    monkeypatch.setattr(prices.relay, "get_json",
                        lambda url, params=None, **k: seen.update(params) or _idx_rows(48, vol=50, step=3600))
    df = prices._indodax_ohlcv("ETH", "1h", 48)
    assert seen["tf"] == "60" and df is not None and len(df) == 48


def test_indodax_bases_from_pairs(monkeypatch):
    pairs = [{"base_currency": "idr", "traded_currency": "btc", "is_market_suspended": 0},
             {"base_currency": "idr", "traded_currency": "old", "is_market_suspended": 1},
             {"base_currency": "usdt", "traded_currency": "eth", "is_market_suspended": 0}]
    monkeypatch.setattr(prices.relay, "get_json", lambda url, params=None, **k: pairs)
    assert prices._load_indodax_bases() == frozenset({"BTC"})


def test_binance_first_in_global(monkeypatch):
    order = []
    monkeypatch.setattr(prices, "_binance_ohlcv", lambda b, tf, n: (order.append("binance"), make_df([2.0] * 70))[1])
    monkeypatch.setattr(prices, "_exchange", lambda eid: order.append(eid))
    df = prices._global_ohlcv("SOL", "1d", 70)
    assert df["close"].iloc[-1] == 2.0 and order == ["binance"]


def test_binance_missing_symbol_falls_to_gate(monkeypatch):
    monkeypatch.setattr(prices, "_binance_symbols", lambda: frozenset({"BTCUSDT"}))
    monkeypatch.setattr(prices.relay, "get_json", lambda *a, **k: pytest.fail("tidak boleh memanggil Binance"))
    assert prices._binance_ohlcv("NOPE", "1d", 70) is None


def test_binance_paginates_long_history(monkeypatch):
    monkeypatch.setattr(prices, "_binance_symbols", lambda: frozenset({"BTCUSDT"}))
    day = 86_400_000
    start = (NOW * 1000 // day - 1500) * day
    calls = []

    def fake(url, params=None, **k):
        calls.append(params)
        s = params["startTime"]
        rows = [[s + i * day, "1", "2", "0.5", "1.5", "10"] for i in range(1000) if s + i * day < NOW * 1000]
        return rows

    monkeypatch.setattr(prices.relay, "get_json", fake)
    monkeypatch.setattr(prices, "_now_ms", lambda: start + 1200 * day)
    df = prices._binance_ohlcv("BTC", "1d", 1200)
    assert len(df) == 1200 and len(calls) == 2 and calls[0]["symbol"] == "BTCUSDT"


def test_relay_allows_new_hosts():
    from hedge.data import relay

    assert {"indodax.com", "data-api.binance.vision"} <= relay.RELAY_HOSTS


def test_price_source_guess_prefers_indodax(monkeypatch):
    prices._last_source.clear()
    monkeypatch.setattr(prices, "_indodax_bases", lambda: frozenset({"ETH"}))
    monkeypatch.setattr(prices, "_toko_idr_bases", lambda: frozenset())
    assert prices.price_source(coin("ETH")) == "Indodax (IDR)"
    assert "Binance" in prices.price_source(coin("PEPE"))
