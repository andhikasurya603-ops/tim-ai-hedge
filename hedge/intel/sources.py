"""Muat data/sources.yaml."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

SOURCES_PATH = Path(__file__).resolve().parents[2] / "data" / "sources.yaml"


class Source(BaseModel):
    id: str
    type: Literal["rss", "reddit", "telegram_public", "cryptopanic"]
    url: str | None = None
    name: str | None = None
    market: Literal["IDX", "US", "CRYPTO"] | None = None
    default_kind: Literal["berita", "rumor", "fakta_resmi"] = "berita"
    prior: float = Field(0.5, ge=0, le=1)


def load_sources(path: Path = SOURCES_PATH) -> list[Source]:
    return list(_load(str(path)))


@lru_cache(maxsize=4)
def _load(path: str) -> tuple[Source, ...]:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    srcs = tuple(Source(**s) for s in raw.get("sources") or [])
    ids = [s.id for s in srcs]
    if len(ids) != len(set(ids)):
        raise ValueError("id sumber di sources.yaml harus unik")
    return srcs


def priors(path: Path = SOURCES_PATH) -> dict[str, float]:
    return {s.id: s.prior for s in load_sources(path)}
