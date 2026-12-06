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
# Kata umum bahasa Inggris/Indonesia yang sering muncul di berita dan kebetulan sama dengan nama/ticker emiten.
COMMON_NAME_WORDS = {
    "news", "bill", "meta", "link", "near", "open", "play", "work", "time", "love", "mind", "save", "grow", "hope",
    "core", "edge", "peak", "next", "more", "main", "base", "star", "high", "safe", "pure", "bold", "fair", "wise",
    "just", "view", "wave", "spot", "path", "step", "blue", "free", "real", "true", "life", "best", "good", "fast",
    "plus", "gold", "cash", "bank", "fun", "key", "win", "one", "hot", "sun", "rose", "cake", "sand", "mana", "mask",
    "people", "meme", "ether", "cosmos", "tron", "stellar", "optimism", "polygon",
}
# Nama populer crypto & saham US (karena tabel assets crypto kadang hanya menyimpan kode simbol di kolom `name`).
MARKET_ALIASES: dict[str, dict[str, tuple[str, ...]]] = {
    "CRYPTO": {
        "BTC": ("bitcoin",), "ETH": ("ethereum",), "SOL": ("solana",), "BNB": ("binance coin",),
        "XRP": ("ripple",), "ADA": ("cardano",), "DOGE": ("dogecoin",), "AVAX": ("avalanche",),
        "LINK": ("chainlink",), "DOT": ("polkadot",), "NEAR": ("near protocol",), "SUI": ("sui network",),
        "TON": ("toncoin",), "ARB": ("arbitrum",), "OP": ("optimism",), "ATOM": ("cosmos",),
        "MATIC": ("polygon",), "POL": ("polygon",), "APT": ("aptos",), "LTC": ("litecoin",),
        "BCH": ("bitcoin cash",), "SHIB": ("shiba inu",), "PEPE": ("pepe coin",), "UNI": ("uniswap",),
        "AAVE": ("aave",), "INJ": ("injective",), "TIA": ("celestia",), "SEI": ("sei network",),
        "RENDER": ("render token",), "FET": ("fetch ai",), "TRX": ("tron",), "XLM": ("stellar",),
    },
    "US": {
        "META": ("meta platforms",), "GOOGL": ("alphabet", "google"), "GOOG": ("alphabet", "google"),
        "AMZN": ("amazon",), "AAPL": ("apple",), "MSFT": ("microsoft",), "NVDA": ("nvidia",), "TSLA": ("tesla",),
    },
}
CRYPTO_HINT_RE = re.compile(r"\b(crypto|kripto|bitcoin|btc|ethereum|eth|token|coin|koin|blockchain|defi|web3|altcoin)\b", re.I)
AMBIGUOUS_PLAIN_TOKENS = {
    "NEWS", "BILL", "META", "LINK", "NEAR", "OPEN", "PLAY", "WORK", "TIME", "LOVE", "MIND", "SAVE", "GROW", "HOPE",
    "CORE", "EDGE", "PEAK", "NEXT", "MORE", "MAIN", "BASE", "STAR", "HIGH", "SAFE", "PURE", "BOLD", "FAIR", "WISE",
    "VIEW", "WAVE", "SPOT", "PATH", "STEP", "BLUE", "FREE", "REAL", "TRUE", "LIFE", "BEST", "GOOD", "FAST", "PLUS",
    "GOLD", "CASH", "BANK", "PEPE", "MEME", "PEOPLE", "MASK", "SAND", "MANA", "CAKE", "ROSE",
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
    if len(n) < 4 or n in COMMON_NAME_WORDS or n not in text_lower:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", text_lower) is not None


def _match_market(text: str, symbols: dict[str, str], market: str | None = None) -> list[str]:
    letters = [c for c in text if c.isalpha()]
    shouting = bool(letters) and sum(c.isupper() for c in letters) / len(letters) > 0.6
    dollar = {m.group(2) for m in TOKEN.finditer(text) if m.group(1)}
    paren = set(PAREN.findall(text))
    plain = set() if shouting else {m.group(2) for m in TOKEN.finditer(text) if not m.group(1)}
    low = re.sub(r"[^a-z0-9 ]+", " ", text.lower())
    low = re.sub(r"\s+", " ", low)
    aliases = MARKET_ALIASES.get(market or "", {})
    out: list[str] = []
    for sym, name in symbols.items():
        s = sym.upper()
        named = bool(name) and _name_in(low, name)
        if not named and s in aliases:
            named = any(re.search(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", low) is not None for a in aliases[s])
        if not named and market == "US" and s == "META" and not CRYPTO_HINT_RE.search(text):
            named = re.search(r"\bMeta\b", text) is not None
        if s in dollar or s in paren:
            out.append(sym)
        elif s in STOP_TOKENS or len(s) <= 3:
            if named:  # simbol pendek/umum: wajib ada nama lengkap (atau $SIMBOL / (SIMBOL) di atas)
                out.append(sym)
        elif s in plain and s not in AMBIGUOUS_PLAIN_TOKENS:
            out.append(sym)
        elif named:
            out.append(sym)
    return out


def match_symbols(item: IntelItem, universe_by_market: dict[str, dict[str, str]]) -> list[tuple[str, str]]:
    """Cocokkan item ke aset (market, symbol). Pasar sumber didahulukan; pasar lain hanya kalau tidak ada yang cocok.

    Simbol harus token utuh huruf besar atau `$SIMBOL`, atau nama lengkapnya muncul.
    Simbol ≤ 3 huruf atau kata umum wajib disertai nama atau `$SIMBOL`.
    """
    text = f"{item.title}\n{item.summary or ''}"
    first = [item.source_market] if item.source_market in universe_by_market else []
    rest = [m for m in MARKET_ORDER if m in universe_by_market and m not in first]
    if first:
        found = [(first[0], s) for s in _match_market(text, universe_by_market[first[0]], first[0])]
        if found:
            return found
    out: list[tuple[str, str]] = []
    for m in rest:
        if m == "CRYPTO" and item.source_market in ("IDX", "US") and not CRYPTO_HINT_RE.search(text):
            # Hindari artikel saham IDX/US menyasar ke nama koin crypto kecuali ada konteks crypto
            cand = _match_market(text, universe_by_market[m], m)
            cand = [s for s in cand if s.upper() in ("BTC", "ETH", "SOL") or f"${s.upper()}" in text or f"({s.upper()})" in text]
            out += [(m, s) for s in cand]
        else:
            out += [(m, s) for s in _match_market(text, universe_by_market[m], m)]
    return out


# ---------- klaster cerita ----------

STORY_WINDOW = timedelta(hours=48)
SIMILAR = 0.74
BODY_SIMILAR = 0.78


def _norm_title(t: str) -> str:
    t = re.sub(r"\s+[-–—|]\s+[^-–—|]{2,60}$", "", t or "")
    t = t.lower().replace("/", " per ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _norm_body(s: str | None) -> str:
    if not s:
        return ""
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()[:280]


def _when(i: IntelItem) -> datetime:
    return i.published_at or i.fetched_at


def _seq_similar(a: str, b: str, ratio: float) -> bool:
    try:
        from rapidfuzz import fuzz

        if fuzz.ratio(a, b) >= ratio * 100.0:
            return True
        return len(a) >= 12 and len(b) >= 12 and fuzz.token_sort_ratio(a, b) >= max(82.0, ratio * 100.0)
    except ImportError:
        from difflib import SequenceMatcher

        sm = SequenceMatcher(None, a, b, autojunk=False)
        return sm.real_quick_ratio() >= ratio and sm.quick_ratio() >= ratio and sm.ratio() >= ratio


def _similar(ta: str, tb: str, wa: set[str] | None = None, wb: set[str] | None = None,
             ba: str = "", bb: str = "") -> bool:
    if ta and tb:
        if ta == tb:
            return True
        if wa is not None and wb is not None and wa and wb:
            inter = len(wa & wb)
            if len(wa) >= 3 and len(wb) >= 3 and inter >= 3 and inter / min(len(wa), len(wb)) >= 0.72:
                return True
            if inter * 2 >= min(len(wa), len(wb)) and _seq_similar(ta, tb, SIMILAR):
                return True
        elif _seq_similar(ta, tb, SIMILAR):
            return True
    if len(ba) >= 25 and len(bb) >= 25:
        bwa, bwb = set(ba.split()), set(bb.split())
        if len(bwa & bwb) * 2 >= min(len(bwa), len(bwb)) and _seq_similar(ba, bb, BODY_SIMILAR):
            return True
    return False


def dedup_items(items: list[IntelItem]) -> list[IntelItem]:
    """Buang berita/item yang judul atau isinya hampir sama agar tidak tampil 2× di laporan/konteks."""
    kept: list[tuple[IntelItem, str, set[str], str]] = []
    seen_hash: set[str] = set()
    out: list[IntelItem] = []
    for it in items:
        if it.hash in seen_hash:
            continue
        t = _norm_title(it.title)
        w = set(t.split())
        b = _norm_body(it.summary)
        a_set = set(map(tuple, it.assets))
        dup = False
        for k_it, kt, kw, kb in kept:
            k_set = set(map(tuple, k_it.assets))
            if a_set and k_set and not (a_set & k_set):
                continue  # aset berbeda tidak dianggap duplikat walau judul generik (mis. laporan BEI)
            if it.story_id and k_it.story_id and it.story_id == k_it.story_id:
                dup = True
                break
            if _similar(kt, t, kw, w, kb, b):
                dup = True
                break
        if dup:
            continue
        seen_hash.add(it.hash)
        kept.append((it, t, w, b))
        out.append(it)
    return out


def _linkable(a: IntelItem, b: IntelItem) -> bool:
    """Dua item boleh langsung disatukan: beda sumber, tidak menyangkut aset yang berbeda, ≤ 48 jam."""
    if a.source == b.source:  # sumber sama tidak pernah dihitung dua kali (judul generik BEI/SEC mirip semua)
        return False
    if a.assets and b.assets and not set(map(tuple, a.assets)) & set(map(tuple, b.assets)):
        return False
    return abs(_when(a) - _when(b)) <= STORY_WINDOW


class _Union:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        p = self.parent
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def join(self, a: int, b: int) -> None:
        self.parent[self.find(b)] = self.find(a)

    def groups(self) -> list[list[int]]:
        out: dict[int, list[int]] = {}
        for k in range(len(self.parent)):
            out.setdefault(self.find(k), []).append(k)
        return list(out.values())


def _clusters(items: list[IntelItem], fixed: int = 0) -> list[list[int]]:
    """Klaster judul mirip. `fixed` item pertama sudah punya cerita: tidak dibandingkan satu sama lain,
    hanya disatukan menurut story_id-nya; item sesudahnya dibandingkan dengan semua item."""
    n = len(items)
    u = _Union(n)
    first_of: dict[str, int] = {}
    for k in range(fixed):
        sid = items[k].story_id
        if sid:
            u.join(first_of.setdefault(sid, k), k)
    titles = [_norm_title(i.title) for i in items]
    words = [set(t.split()) for t in titles]
    bodies = [_norm_body(i.summary) for i in items]
    for b in range(fixed, n):
        for a in range(b):
            if (u.find(a) != u.find(b) and _linkable(items[a], items[b])
                    and _similar(titles[a], titles[b], words[a], words[b], bodies[a], bodies[b])):
                u.join(a, b)
    return u.groups()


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

    Item lama tidak dibandingkan ulang satu sama lain (sudah punya cerita), jadi biayanya
    baru × (lama + baru), bukan (lama + baru)². Mengembalikan item lama yang berubah (untuk diperbarui di DB).
    """
    import uuid

    allx = list(recent) + list(new)
    nr = len(recent)
    changed: list[IntelItem] = []
    for g in _clusters(allx, fixed=nr):
        if all(k < nr for k in g) and len({allx[k].story_id for k in g}) == 1:
            continue  # cerita lama yang tidak tersentuh item baru
        members = sorted(g, key=lambda k: _when(allx[k]))
        sid = next((allx[k].story_id for k in members if allx[k].story_id), None) or str(uuid.uuid4())
        count = len({allx[k].source for k in g})
        for k in g:
            m = allx[k]
            old = (m.story_id, m.independent_sources)
            m.story_id, m.independent_sources = sid, count
            if k < nr and (m.story_id, m.independent_sources) != old:
                changed.append(m)
    return changed
