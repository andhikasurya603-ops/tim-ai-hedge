"""Item intel ternormalisasi dan hash URL."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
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


# ---------- pencocokan simbol ----------

STOP_TOKENS = {
    "USD", "IDR", "CEO", "CFO", "COO", "CTO", "ETF", "ETFS", "IPO", "GDP", "CPI", "PPI", "FED", "FOMC", "SEC", "OJK",
    "BEI", "IDX", "IHSG", "LQ45", "AI", "NEWS", "JUST", "USA", "UK", "EU", "PT", "TBK", "RUPS", "RUPST", "RUPSLB",
    "BI", "BUY", "SELL", "HOLD", "ATH", "NFT", "DEFI", "API", "Q1", "Q2", "Q3", "Q4", "YOY", "QOQ", "EPS", "PER",
    "PBV", "ROE", "AS", "RI", "NEW", "TOP", "WIB", "UTC", "EST", "PDF",
}
NAME_SUFFIX = re.compile(
    r"\b(tbk|pt|persero|inc|incorporated|corp|corporation|co|company|ltd|limited|plc|holdings?|group|sa|nv|ag|"
    r"class [a-z]|common stock|ordinary shares|ads|adr)\b\.?", re.I)
TOKEN = re.compile(r"(?<![A-Za-z0-9$])(\$?)([A-Z][A-Z0-9]{0,9})(?![A-Za-z0-9])")
PAREN = re.compile(r"\(\s*\$?([A-Z][A-Z0-9]{0,9})\s*\)")
MARKET_ORDER = ("IDX", "US", "CRYPTO")


def _norm_name(name: str) -> str:
    n = NAME_SUFFIX.sub(" ", name.lower())
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def _name_in(text_lower: str, name: str) -> bool:
    n = _norm_name(name)
    if len(n) < 4 or n not in text_lower:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", text_lower) is not None


def _match_market(text: str, symbols: dict[str, str]) -> list[str]:
    letters = [c for c in text if c.isalpha()]
    shouting = bool(letters) and sum(c.isupper() for c in letters) / len(letters) > 0.6
    dollar = {m.group(2) for m in TOKEN.finditer(text) if m.group(1)}
    paren = set(PAREN.findall(text))
    plain = set() if shouting else {m.group(2) for m in TOKEN.finditer(text) if not m.group(1)}
    low = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    low = re.sub(r"\s+", " ", low)
    out: list[str] = []
    for sym, name in symbols.items():
        s = sym.upper()
        named = bool(name) and _name_in(low, name)
        if s in dollar:
            out.append(sym)
        elif s in STOP_TOKENS or len(s) <= 3:
            if named:  # simbol pendek/umum: wajib ada nama lengkap (atau $SIMBOL di atas)
                out.append(sym)
        elif s in paren or s in plain:
            out.append(sym)
        elif named:
            out.append(sym)
    return out


def match_symbols(item: IntelItem, universe_by_market: dict[str, dict[str, str]]) -> list[tuple[str, str]]:
    """Cocokkan item ke aset (market, symbol). Pasar sumber didahulukan; pasar lain hanya kalau tidak ada yang cocok.

    Simbol harus token utuh huruf besar atau `$SIMBOL`, atau nama lengkapnya muncul.
    Simbol ≤ 3 huruf wajib disertai nama atau `$SIMBOL`.
    """
    text = f"{item.title}\n{item.summary or ''}"
    first = [item.source_market] if item.source_market in universe_by_market else []
    rest = [m for m in MARKET_ORDER if m in universe_by_market and m not in first]
    if first:
        found = [(first[0], s) for s in _match_market(text, universe_by_market[first[0]])]
        if found:
            return found
    out: list[tuple[str, str]] = []
    for m in rest:
        out += [(m, s) for s in _match_market(text, universe_by_market[m])]
    return out


# ---------- klaster cerita ----------

STORY_WINDOW = timedelta(hours=48)
SIMILAR = 0.8


def _norm_title(t: str) -> str:
    t = t.lower().replace("/", " per ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _when(i: IntelItem) -> datetime:
    return i.published_at or i.fetched_at


def _clusters(items: list[IntelItem]) -> list[list[int]]:
    from difflib import SequenceMatcher

    n = len(items)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    titles = [_norm_title(i.title) for i in items]
    order = sorted(range(n), key=lambda k: _when(items[k]))
    for a_pos, a in enumerate(order):
        for b in order[a_pos + 1:]:
            if _when(items[b]) - _when(items[a]) > STORY_WINDOW:
                break
            if find(a) == find(b):
                continue
            sm = SequenceMatcher(None, titles[a], titles[b], autojunk=False)
            if sm.real_quick_ratio() >= SIMILAR and sm.quick_ratio() >= SIMILAR and sm.ratio() >= SIMILAR:
                parent[find(b)] = find(a)
    groups: dict[int, list[int]] = {}
    for k in range(n):
        groups.setdefault(find(k), []).append(k)
    return list(groups.values())


def group_independent(items: list[IntelItem]) -> dict[str, int]:
    """hash → jumlah sumber berbeda yang judulnya mirip (≥ 0,8) dalam 48 jam."""
    out: dict[str, int] = {}
    for g in _clusters(items):
        n = len({items[k].source for k in g})
        for k in g:
            out[items[k].hash] = n
    return out


def assign_stories(new: list[IntelItem], recent: list[IntelItem]) -> list[IntelItem]:
    """Isi story_id & independent_sources item baru, membandingkan juga dengan item DB 48 jam terakhir.

    Mengembalikan item lama yang jumlah sumbernya berubah (untuk diperbarui di DB).
    """
    import uuid

    allx = list(recent) + list(new)
    changed: list[IntelItem] = []
    for g in _clusters(allx):
        members = [allx[k] for k in g]
        sid = next((m.story_id for m in sorted(members, key=_when) if m.story_id), None) or str(uuid.uuid4())
        count = len({m.source for m in members})
        for m in members:
            old = (m.story_id, m.independent_sources)
            m.story_id, m.independent_sources = sid, count
            if m in recent and (m.story_id, m.independent_sources) != old:
                changed.append(m)
    return changed
