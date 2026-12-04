"""Alamat dan header CoinGecko. Kunci Demo gratis (opsional) dibaca dari COINGECKO_API_KEY."""
from __future__ import annotations

import os

BASE = "https://api.coingecko.com/api/v3"


def headers() -> dict[str, str]:
    """Header kunci Demo kalau ada; tanpa kunci tetap jalan dengan batas publik."""
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    return {"x-cg-demo-api-key": key} if key else {}
