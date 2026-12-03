"""Item intel ternormalisasi dan hash URL."""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import BaseModel, Field

Kind = Literal["fakta_resmi", "berita", "rumor", "onchain"]
Importance = Literal["rendah", "sedang", "tinggi"]
Direction = Literal["positif", "negatif", "netral"]

TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_", "ref", "ref_src", "igshid", "_ga", "cmpid", "ocid")


def normalize_url(url: str) -> str:
    """Host huruf kecil, tanpa fragmen, tanpa parameter pelacak, tanpa '/' di ujung path."""
    s = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True)
             if not k.lower().startswith(TRACKING_PREFIXES)]
    path = s.path.rstrip("/") or "/"
    return urlunsplit(((s.scheme or "https").lower(), s.netloc.lower().removeprefix("www."), path,
                       urlencode(sorted(query)), ""))


def make_hash(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode()).hexdigest()


class IntelItem(BaseModel):
    kind: Kind
    source: str
    source_market: Literal["IDX", "US", "CRYPTO"] | None = None
    source_url: str
    hash: str = ""
    title: str
    summary: str = ""
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    assets: list[tuple[str, str]] = Field(default_factory=list)  # (market, symbol)
    credibility: float | None = None
    independent_sources: int = 1
    importance: Importance | None = None
    direction: Direction | None = None
    data: dict[str, Any] | None = None
    story_id: str | None = None
    alerted: bool = False
    id: str | None = None

    def model_post_init(self, _ctx: Any) -> None:
        if not self.hash:
            self.hash = make_hash(self.source_url)
