import numpy as np
import pandas as pd
import pytest

from hedge import rules


@pytest.fixture(autouse=True)
def _no_indodax_network(monkeypatch):
    """Tes tidak memanggil Indodax sungguhan: daftar pasangan IDR kosong kecuali tes menggantinya."""
    from hedge.data import prices

    monkeypatch.setattr(prices, "_indodax_bases", lambda: frozenset(), raising=False)
    monkeypatch.setattr(prices, "fetch_idx_benchmark", lambda days=400: None, raising=False)


@pytest.fixture(autouse=True)
def _no_symbol_news(monkeypatch):
    """Tes tidak memanggil Google News sungguhan kecuali tes menggantinya."""
    from hedge.intel import symbol_news

    monkeypatch.setattr(symbol_news, "fetch", lambda asset, since, client=None: [])


@pytest.fixture(autouse=True)
def _no_defillama(monkeypatch):
    """Tes tidak mengunduh daftar protokol DefiLlama kecuali tes menggantinya."""
    from hedge.data import defillama

    monkeypatch.setattr(defillama, "fundamentals", lambda cid: None)


@pytest.fixture(autouse=True)
def _no_yahoo_holders(monkeypatch):
    """Tes tidak memanggil Yahoo untuk pemegang institusi kecuali tes menggantinya."""
    from hedge.whale import stocks

    monkeypatch.setattr(stocks, "_institutions", lambda sym: None)


@pytest.fixture(autouse=True)
def _no_gate_derivatives(monkeypatch):
    """Tes tidak memanggil Gate sungguhan untuk data derivatif kecuali tes menggantinya."""
    from hedge.data import derivatives

    monkeypatch.setattr(derivatives, "snapshot", lambda base: None)


@pytest.fixture(autouse=True)
def _no_forexfactory(monkeypatch):
    """Tes tidak mengunduh kalender ForexFactory sungguhan kecuali tes menggantinya."""
    from hedge.intel import calendar_alert

    monkeypatch.setattr(calendar_alert, "_ff_json", lambda: [])


@pytest.fixture(autouse=True)
def _no_etf_flows(monkeypatch):
    """Tes tidak membuka halaman Farside sungguhan kecuali tes menggantinya."""
    from hedge.data import etf_flows

    monkeypatch.setattr(etf_flows, "snapshot", lambda base, now=None: None)


@pytest.fixture(autouse=True)
def _no_ksei_pdf(monkeypatch):
    """Tes tidak mengunduh PDF laporan kepemilikan dari BEI kecuali tes menggantinya."""
    from hedge.intel import ksei

    def offline(url):
        raise RuntimeError("tes: tanpa jaringan")

    monkeypatch.setattr(ksei, "_pdf_text", offline)


@pytest.fixture(autouse=True)
def _default_rules(monkeypatch):
    """Tes tidak membaca tabel `rules`: versi terbaru = versi 1 (default config.py), kecuali tes menggantinya."""
    monkeypatch.setattr(rules, "_fetch", lambda version: None)
    rules.clear_cache()
    yield
    rules.clear_cache()


def make_df(closes, highs=None, lows=None, opens=None, volumes=None, start="2026-01-01"):
    closes = list(map(float, closes))
    n = len(closes)
    highs = list(map(float, highs)) if highs is not None else [c + 1 for c in closes]
    lows = list(map(float, lows)) if lows is not None else [c - 1 for c in closes]
    opens = list(map(float, opens)) if opens is not None else closes
    volumes = list(map(float, volumes)) if volumes is not None else [1000.0] * n
    idx = pd.date_range(start, periods=n, freq="D")
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}, index=idx)


@pytest.fixture
def mkdf():
    return make_df
