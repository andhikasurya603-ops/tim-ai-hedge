import logging

import pandas as pd
import pytest

from hedge.data import prices
from hedge.models import Asset
from tests.conftest import make_df


def us(sym):
    return Asset(symbol=sym, market="US", tier="L1")


def coin(sym):
    return Asset(symbol=sym, market="CRYPTO", tier="ALT")


def test_empty_frame_returns_none(monkeypatch):
    monkeypatch.setattr(prices, "_yf_history", lambda ticker, days, interval="1d": pd.DataFrame())
    assert prices.fetch_daily(us("AAPL")) is None


def test_short_history_returns_none(monkeypatch):
    monkeypatch.setattr(prices, "_yf_history", lambda ticker, days, interval="1d": make_df([10.0] * 59))
    assert prices.fetch_daily(us("AAPL")) is None


def test_network_error_returns_none(monkeypatch, caplog):
    def boom(*a, **k):
        raise ConnectionError("timeout")

    monkeypatch.setattr(prices, "_yf_history", boom)
    with caplog.at_level(logging.WARNING):
        assert prices.fetch_daily(us("AAPL")) is None
    assert "gagal" in caplog.text and "AAPL" not in caplog.text  # repo publik: log tanpa kode aset


def test_columns_normalized(monkeypatch):
    raw = make_df([10.0] * 70).rename(columns=str.capitalize)
    raw["Dividends"] = 0.0
    monkeypatch.setattr(prices, "_yf_history", lambda ticker, days, interval="1d": raw)
    df = prices.fetch_daily(us("AAPL"))
    assert list(df.columns) == ["open", "high", "low", "close", "volume"]


def test_idx_uses_jk_suffix(monkeypatch):
    seen = []

    def fake(ticker, days, interval="1d"):
        seen.append(ticker)
        return make_df([10.0] * 70)

    monkeypatch.setattr(prices, "_yf_history", fake)
    prices.fetch_daily(Asset(symbol="BBCA", market="IDX", tier="L1"))
    assert seen == ["BBCA.JK"]


def test_fetch_many_collects_failures(monkeypatch):
    def fake_batch(tickers, days):
        return {t: make_df([10.0] * 70) for t in tickers if t != "XXXX"}

    monkeypatch.setattr(prices, "_yf_batch", fake_batch)
    frames, failed = prices.fetch_many([us("AAPL"), us("MSFT"), us("XXXX")])
    assert set(frames) == {("US", "AAPL"), ("US", "MSFT")}
    assert failed == [("US", "XXXX")]


def test_crypto_prefers_tokocrypto_then_global(monkeypatch):
    calls = []
    monkeypatch.setattr(prices, "_toko_idr_bases", lambda: {"BTC"})
    monkeypatch.setattr(prices, "_toko_ohlcv", lambda base, tf, n: (calls.append(("toko", base)), make_df([1e9] * 70))[1])

    def fake_global(base, tf, n):
        calls.append(("global", base))
        return make_df([2.0] * 70)

    monkeypatch.setattr(prices, "_global_ohlcv", fake_global)
    fx = pd.Series([16000.0] * 400, index=pd.date_range("2025-12-01", periods=400, freq="D"))
    monkeypatch.setattr(prices, "_usd_idr_series", lambda days: fx)

    btc = prices.fetch_daily(coin("BTC"))
    assert btc["close"].iloc[-1] == 1e9
    assert prices.price_source(coin("BTC")) == "Tokocrypto"

    pepe = prices.fetch_daily(coin("PEPE"))
    assert pepe["close"].iloc[-1] == pytest.approx(2.0 * 16000)
    assert "global" in prices.price_source(coin("PEPE")).lower()
    assert calls == [("toko", "BTC"), ("global", "PEPE")]


def test_crypto_stale_tokocrypto_falls_back_to_global(monkeypatch):
    monkeypatch.setattr(prices, "_toko_idr_bases", lambda: {"BTC"})
    monkeypatch.setattr(prices, "_toko_ohlcv", lambda base, tf, n: None)
    monkeypatch.setattr(prices, "_global_ohlcv", lambda base, tf, n: make_df([3.0] * 70))
    monkeypatch.setattr(prices, "_usd_idr_series", lambda days: pd.Series(dtype=float))
    monkeypatch.setattr(prices, "_usd_idr_last", lambda: 16000.0)
    df = prices.fetch_daily(coin("BTC"))
    assert df["close"].iloc[-1] == pytest.approx(48000.0)


def test_crypto_days_capped_800(monkeypatch):
    seen = []
    monkeypatch.setattr(prices, "_toko_idr_bases", lambda: set())
    monkeypatch.setattr(prices, "_global_ohlcv", lambda base, tf, n: (seen.append(n), make_df([3.0] * 70))[1])
    monkeypatch.setattr(prices, "_usd_idr_series", lambda days: pd.Series(dtype=float))
    monkeypatch.setattr(prices, "_usd_idr_last", lambda: 16000.0)
    prices.fetch_daily(coin("ETH"), days=2000)
    assert seen == [800]  # backtest butuh ≥ 365 candle; batas 365 membuat koin tepat di batas gugur


def test_fetch_hourly_short_returns_none(monkeypatch):
    monkeypatch.setattr(prices, "_yf_history", lambda ticker, days, interval="1d": make_df([10.0] * 5))
    assert prices.fetch_hourly(us("AAPL")) is None


def test_crypto_tokocrypto_error_falls_back_to_global(monkeypatch):
    monkeypatch.setattr(prices, "_toko_idr_bases", lambda: {"GRAM"})

    def boom(base, tf, n):
        raise RuntimeError("400 Bad Request")

    monkeypatch.setattr(prices, "_toko_ohlcv", boom)
    monkeypatch.setattr(prices, "_global_ohlcv", lambda base, tf, n: make_df([1.0] * 70))
    monkeypatch.setattr(prices, "_to_idr", lambda df, n, daily: df * 16000)
    df = prices.fetch_daily(Asset("GRAM", "CRYPTO", "MICIN"))
    assert df is not None and len(df) == 70


def test_fetch_many_crypto_parallel_collects_results_and_failures(monkeypatch):
    monkeypatch.setattr(prices, "_indodax_bases", lambda: frozenset())
    monkeypatch.setattr(prices, "_toko_idr_bases", lambda: frozenset())
    monkeypatch.setattr(prices, "_binance_symbols", lambda: frozenset())
    monkeypatch.setattr(prices, "_usd_idr_series", lambda days: pd.Series(dtype=float))
    monkeypatch.setattr(prices, "fetch_daily", lambda a, days=400: None if a.symbol == "BAD" else make_df([10.0] * 70))
    frames, failed = prices.fetch_many([coin("SOL"), coin("ETH"), coin("BAD")], days=120)
    assert set(frames) == {("CRYPTO", "SOL"), ("CRYPTO", "ETH")}
    assert failed == [("CRYPTO", "BAD")]
