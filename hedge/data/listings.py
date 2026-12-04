"""Ketersediaan aset di aplikasi Andhika.

Crypto: Tokocrypto, FLOQ, Triv, Pintu. Saham US: Ajaib.
Tiap exchange punya scraper sendiri supaya gampang diganti kalau halamannya berubah.
"""
from __future__ import annotations

import csv
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
CRYPTO_MANUAL = DATA_DIR / "crypto_listings_manual.csv"
US_AVAILABLE = DATA_DIR / "us_available.csv"
EXCHANGES = ("Tokocrypto", "FLOQ", "Triv", "Pintu")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"}


@dataclass
class CryptoListings:
    by_symbol: dict[str, list[str]]
    live: dict[str, bool]
    warnings: list[str] = field(default_factory=list)


def _client() -> httpx.Client:
    return httpx.Client(headers=UA, timeout=25, follow_redirects=True)


TOKO_SYMBOLS = "https://www.tokocrypto.com/open/v1/common/symbols"


def toko_markets(client: httpx.Client | None = None) -> list[dict]:
    """Daftar pasar Tokocrypto (langsung, atau lewat relai kalau IP runner diblokir 451)."""
    from hedge.data import relay

    data = relay.get_json(TOKO_SYMBOLS, client=client)
    return list((data.get("data") or {}).get("list") or [])


def _tokocrypto(client: httpx.Client | None = None) -> set[str]:
    return {str(m["baseAsset"]).upper() for m in toko_markets(client)
            if str(m.get("spotTradingEnable", 1)) == "1" and m.get("baseAsset")}


def _pintu() -> set[str]:
    with _client() as c:
        r = c.get("https://api.pintu.co.id/v2/trade/price-changes")
        r.raise_for_status()
        return {p["pair"].split("/")[0].upper() for p in r.json()["payload"] if p["pair"].endswith("/idr")}


def _triv() -> set[str]:
    with _client() as c:
        html = c.get("https://triv.co.id/").text
    m = re.search(r"gon\.wallet_name\s*=\s*(\{.*?\});", html)
    if not m:
        raise RuntimeError("gon.wallet_name tidak ditemukan di halaman Triv")
    return {k.upper() for k in json.loads(m.group(1))}


def _floq() -> set[str]:
    with _client() as c:
        html = c.get("https://floq.co.id/pasar").text
    found = set(re.findall(r'(?:\\"|")(?:symbol|code|ticker|pair)(?:\\"|")\s*:\s*(?:\\"|")([A-Z0-9]{2,12})IDR', html))
    if not found:
        raise RuntimeError("tidak ada pasangan IDR di halaman FLOQ")
    return found


SCRAPERS: dict[str, Callable[[], set[str]]] = {
    "Tokocrypto": _tokocrypto, "FLOQ": _floq, "Triv": _triv, "Pintu": _pintu,
}


def _read_manual(path: Path) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    if not path.exists():
        return out
    with path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ex, sym = (row.get("exchange") or "").strip(), (row.get("symbol") or "").strip().upper()
            if ex and sym:
                out.setdefault(ex, set()).add(sym)
    return out


def crypto_listings(scrapers: dict[str, Callable[[], set[str]]] | None = None,
                    manual_path: Path = CRYPTO_MANUAL) -> CryptoListings:
    scrapers = scrapers or SCRAPERS
    manual = _read_manual(manual_path)
    live: dict[str, bool] = {}
    warnings: list[str] = []
    per_ex: dict[str, set[str]] = {}
    for ex in EXCHANGES:
        syms: set[str] = set()
        try:
            syms = set(scrapers[ex]())
        except Exception as e:  # noqa: BLE001
            log.warning("Scrape listing %s gagal: %s", ex, e)
        live[ex] = bool(syms)
        if not syms:
            warnings.append(f"Daftar koin {ex} gagal diambil, memakai CSV cadangan")
        per_ex[ex] = syms | manual.get(ex, set())
    by_symbol: dict[str, list[str]] = {}
    for ex in EXCHANGES:
        for s in per_ex[ex]:
            by_symbol.setdefault(s, []).append(ex)
    return CryptoListings(by_symbol=by_symbol, live=live, warnings=warnings)


def _ajaib_us(max_pages: int = 150) -> set[str]:
    out: set[str] = set()
    with _client() as c:
        for page in range(1, max_pages + 1):
            html = c.get("https://ajaib.co.id/saham-amerika/aset", params={"page": page}).text
            found = set(re.findall(r'/saham-amerika/aset/([A-Z][A-Z0-9.]{0,6})["/?]', html))
            if not found or found <= out:
                break
            out |= found
    if not out:
        raise RuntimeError("daftar saham AS Ajaib kosong")
    return out


def norm_us(symbol: str) -> str:
    """Bentuk simbol yfinance: BRK.B / BRK/B → BRK-B."""
    return symbol.strip().upper().replace(".", "-").replace("/", "-")


def us_available(csv_path: Path = US_AVAILABLE) -> set[str]:
    """Saham AS yang bisa dibeli di Ajaib. Set kosong = tidak diketahui (pasar US dilewati)."""
    try:
        return {norm_us(s) for s in _ajaib_us()}
    except Exception as e:  # noqa: BLE001
        log.warning("Scrape Ajaib gagal, memakai %s: %s", csv_path.name, e)
    if not csv_path.exists():
        return set()
    with csv_path.open(newline="", encoding="utf-8") as f:
        return {norm_us(r["symbol"]) for r in csv.DictReader(f) if (r.get("symbol") or "").strip()}
