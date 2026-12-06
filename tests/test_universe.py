from pathlib import Path

from hedge.data import listings, universe
from hedge.data.listings import CryptoListings
from hedge.data.universe import classify_tier
from hedge.models import Asset


def test_classify_idx():
    assert classify_tier("IDX", 60e12, "BBCA") == "L1"
    assert classify_tier("IDX", 10e12, "XXXX") == "L2"
    assert classify_tier("IDX", 1e12, "XXXX") == "L3"
    assert classify_tier("IDX", None, "XXXX") == "L3"


def test_classify_us():
    assert classify_tier("US", 50e9, "AAPL") == "L1"
    assert classify_tier("US", 3e9, "X") == "L2"
    assert classify_tier("US", 500e6, "X") == "L3"


def test_classify_crypto():
    assert classify_tier("CRYPTO", 1e12, "BTC") == "MAJOR"
    assert classify_tier("CRYPTO", 1e9, "LINK") == "ALT"
    assert classify_tier("CRYPTO", 50e6, "PEPE2") == "MICIN"
    assert classify_tier("CRYPTO", None, "NEWCOIN") == "MICIN"


def fake_screener():
    return [
        {"symbol": "AAPL", "name": "Apple", "price": 200.0, "mcap": 3e12},
        {"symbol": "PENNY", "name": "Penny Corp", "price": 0.5, "mcap": 400e6},
        {"symbol": "TINY", "name": "Tiny", "price": 5.0, "mcap": 100e6},
        {"symbol": "BRK/B", "name": "Berkshire B", "price": 450.0, "mcap": 900e9},
        {"symbol": "NOTAJAIB", "name": "X", "price": 50.0, "mcap": 5e9},
    ]


def test_us_penny_excluded(monkeypatch):
    monkeypatch.setattr(universe, "_nasdaq_screener", fake_screener)
    assets = universe.us_universe(available={"AAPL", "PENNY", "TINY", "BRK.B"})
    syms = {a.symbol for a in assets}
    assert syms == {"AAPL", "BRK-B"}
    assert all(a.market == "US" and a.quote_ccy == "USD" for a in assets)
    assert next(a for a in assets if a.symbol == "AAPL").tier == "L1"


def test_us_skipped_when_availability_unknown(monkeypatch):
    monkeypatch.setattr(universe, "_nasdaq_screener", fake_screener)
    warnings: list[str] = []
    assert universe.us_universe(available=set(), warnings=warnings) == []
    assert any("US" in w for w in warnings)


def test_us_available_falls_back_to_csv(monkeypatch, tmp_path):
    def boom():
        raise RuntimeError("diblokir")

    csv = tmp_path / "us.csv"
    csv.write_text("symbol\nAAPL\nMSFT\n")
    monkeypatch.setattr(listings, "_ajaib_us", boom)
    assert listings.us_available(csv_path=csv) == {"AAPL", "MSFT"}
    empty = tmp_path / "empty.csv"
    empty.write_text("symbol\n")
    assert listings.us_available(csv_path=empty) == set()


def test_crypto_only_listed_coins(monkeypatch):
    cl = CryptoListings(by_symbol={"BTC": ["Tokocrypto", "Pintu"], "PEPE": ["Pintu"], "USDT": ["Pintu"]},
                        live={"Tokocrypto": True, "FLOQ": True, "Triv": True, "Pintu": True})
    monkeypatch.setattr(universe, "_coingecko_mcaps", lambda: {"BTC": 1.2e12, "PEPE": 3e9, "NOTLISTED": 5e9})
    assets = universe.crypto_universe(cl)
    syms = {a.symbol: a for a in assets}
    assert set(syms) == {"BTC", "PEPE"}  # USDT stablecoin dibuang, NOTLISTED tidak listing
    assert syms["BTC"].tier == "MAJOR" and syms["BTC"].venues == ["Tokocrypto", "Pintu"]
    assert syms["PEPE"].tier == "ALT"


def test_crypto_universe_uses_cached_mcaps_when_coingecko_fails(monkeypatch):
    store: dict = {}
    cl = CryptoListings(by_symbol={"BTC": ["Tokocrypto"], "LINK": ["Tokocrypto"]},
                        live={"Tokocrypto": True, "FLOQ": True, "Triv": True, "Pintu": True})
    monkeypatch.setattr(universe, "_db_get", lambda k: store.get(k))
    monkeypatch.setattr(universe, "_db_set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(universe, "_coingecko_mcaps", lambda: {"BTC": 1.2e12, "LINK": 10e9})
    first = {a.symbol: a.tier for a in universe.crypto_universe(cl)}
    assert first == {"BTC": "MAJOR", "LINK": "ALT"}

    # CoinGecko gagal -> pakai cache sehingga LINK tetap ALT, tidak jatuh ke MICIN
    monkeypatch.setattr(universe, "_coingecko_mcaps", lambda: (_ for _ in ()).throw(RuntimeError("429")))
    warnings: list[str] = []
    second = {a.symbol: a.tier for a in universe.crypto_universe(cl, warnings=warnings)}
    assert second == {"BTC": "MAJOR", "LINK": "ALT"}
    assert any("cache" in w.lower() for w in warnings)


def test_listing_scrape_failure_uses_manual_csv_and_warns(tmp_path):
    csv = tmp_path / "manual.csv"
    csv.write_text("exchange,symbol\nTriv,BTC\nTriv,DOGE\nPintu,ETH\n")

    def boom():
        raise RuntimeError("halaman berubah")

    scrapers = {"Tokocrypto": lambda: {"BTC", "ETH"}, "FLOQ": lambda: set(), "Triv": boom, "Pintu": lambda: {"BTC"}}
    cl = listings.crypto_listings(scrapers=scrapers, manual_path=csv)
    assert cl.live == {"Tokocrypto": True, "FLOQ": False, "Triv": False, "Pintu": True}
    assert cl.by_symbol["DOGE"] == ["Triv"]
    assert cl.by_symbol["BTC"] == ["Tokocrypto", "Triv", "Pintu"]
    assert "Pintu" in cl.by_symbol["ETH"]
    assert any("Triv" in w for w in cl.warnings)
    assert any("FLOQ" in w for w in cl.warnings)


def test_idx_universe_fallback_order(monkeypatch, tmp_path):
    def boom():
        raise RuntimeError("cloudflare")

    monkeypatch.setattr(universe, "_bei_list", boom)
    monkeypatch.setattr(universe, "_yf_idx_screen", boom)
    cached = [Asset(symbol="BBCA", market="IDX", tier="L1", mcap=700e12)]
    assert universe.idx_universe(cache_loader=lambda: cached) == cached

    csv = tmp_path / "idx.csv"
    csv.write_text("symbol,name,mcap\nBBCA,Bank Central Asia,700000000000000\nZZZZ,Kecil,\n")
    out = universe.idx_universe(cache_loader=lambda: [], manual_path=csv)
    assert [(a.symbol, a.tier) for a in out] == [("BBCA", "L1"), ("ZZZZ", "L3")]


def test_manual_data_files_exist():
    root = Path(__file__).resolve().parents[1] / "data"
    assert (root / "idx_manual.csv").exists()
    assert (root / "us_available.csv").exists()
    assert (root / "crypto_listings_manual.csv").exists()
    assert (root / "coingecko_override.csv").exists()
