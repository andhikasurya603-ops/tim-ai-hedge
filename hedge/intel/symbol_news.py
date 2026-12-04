"""Berita per kode aset dari Google News RSS (gratis, tanpa kunci).

Feed umum di data/sources.yaml jarang menyebut kode emiten kecil. Untuk aset yang sedang dianalisis
(shortlist rapat pagi dan /cek), kode ini mencari berita 7 hari terakhir per aset lalu menggabungkannya ke
intel dari database. Hasilnya tidak disimpan; cukup sebagai bahan analisis saat itu.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from urllib.parse import urlencode

import httpx

from hedge.intel import news
from hedge.intel.normalize import IntelItem
from hedge.intel.sources import Source
from hedge.models import Asset

log = logging.getLogger(__name__)

SOURCE_ID = "gnews_emiten"
MAX_ASSETS = 40  # batas permintaan Google News per job
LOCALE = {
    "IDX": {"hl": "id", "gl": "ID", "ceid": "ID:id"},
    "US": {"hl": "en-US", "gl": "US", "ceid": "US:en"},
    "CRYPTO": {"hl": "en-US", "gl": "US", "ceid": "US:en"},
}
WORD = {"IDX": "saham", "US": "stock", "CRYPTO": "crypto"}


def query_url(asset: Asset) -> str:
    term = asset.symbol
    if asset.market == "CRYPTO" and asset.name:
        term = asset.name
    elif asset.market == "US" and len(asset.symbol) <= 2 and asset.name:
        term = asset.name  # ticker 1–2 huruf terlalu ambigu
    params = {"q": f'"{term}" {WORD[asset.market]} when:7d', **LOCALE[asset.market]}
    return "https://news.google.com/rss/search?" + urlencode(params)


def fetch(asset: Asset, since: datetime, client: httpx.Client | None = None) -> list[IntelItem]:
    src = Source(id=SOURCE_ID, type="rss", url=query_url(asset), market=asset.market, default_kind="berita",
                 prior=0.6)
    own = client is None
    client = client or httpx.Client()
    try:
        items = news._rss(client, src, since)
    finally:
        if own:
            client.close()
    for it in items:
        it.assets = [asset.key]
    return items


def _title_key(title: str) -> str:
    """Judul tanpa " - Nama Media" di ujung (gaya Google News), huruf kecil."""
    return re.sub(r"\s+-\s+[^-]{2,60}$", "", title).strip().lower()


def merge(stored: list, extra: list[IntelItem]) -> list:
    out = list(stored)
    seen_hash = {getattr(i, "hash", None) for i in stored}
    seen_title = {_title_key(i.title) for i in stored}
    for it in extra:
        k = _title_key(it.title)
        if it.hash in seen_hash or k in seen_title:
            continue
        seen_hash.add(it.hash)
        seen_title.add(k)
        out.append(it)
    return out


def enrich(intel_by: dict, assets: list[Asset], since: datetime) -> None:
    """Tambahkan berita per aset ke `intel_by[asset.key]` (paling banyak MAX_ASSETS aset). Tidak pernah raise."""
    with httpx.Client() as client:
        for a in assets[:MAX_ASSETS]:
            try:
                extra = fetch(a, since, client=client)
            except Exception as e:  # noqa: BLE001 - satu aset gagal tidak menghentikan yang lain
                log.info("Berita per aset gagal: %s", type(e).__name__)
                continue
            intel_by[a.key] = merge(intel_by.get(a.key) or [], extra)
