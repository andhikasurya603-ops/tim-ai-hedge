"""Analis tokenomics & whitepaper. Angka suplai dari CoinGecko (kode), penilaian kualitatif dari AI.

Cache 30 hari di tabel tokenomics_cache.
"""
from __future__ import annotations

import io
import json
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from pydantic import BaseModel, Field

from hedge.agents import budget
from hedge.agents.llm import ask_json
from hedge.agents.roles import load_prompt
from hedge.data import coingecko, defillama

log = logging.getLogger(__name__)

WP_LIMIT = 20_000
WP_MAX_BYTES = 15_000_000
WP_MAX_PAGES = 80
CACHE_DAYS = 30
RETRY_DAYS = 1
SECTION = re.compile(r"tokenomics?|token economics|allocation|alokasi|vesting|distribution|distribusi|emission|"
                     r"emisi|token supply|unlock", re.I)
PAPER_LINK = re.compile(r"white\s*-?paper|lite\s*-?paper", re.I)
TOKENOMICS_LINK = re.compile(r"tokenomic|token[\s_-]*economics|token[\s_-]*(distribution|allocation)", re.I)
DOCS_LINK = re.compile(r"(^|[^a-z])docs?([^a-z]|$)|documentation|dokumentasi|gitbook", re.I)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36"}


class TokenomicsAI(BaseModel):
    utility: str = ""
    supply_notes: str = ""
    distribution: str = ""
    team: str = ""
    audit: str = ""
    red_flags: list[str] = Field(default_factory=list)
    score: int = Field(5, ge=0, le=10)


class TokenomicsView(TokenomicsAI):
    data: dict = Field(default_factory=dict)
    whitepaper_used: bool = False
    whitepaper_url: str = ""
    defillama: dict = Field(default_factory=dict)  # TVL/fee/pendapatan, selalu diambil segar (bukan dari cache AI)


# ---------- data CoinGecko ----------

def coingecko_id(symbol: str) -> str | None:
    from hedge.intel.catalysts import coingecko_listed

    listed, _ = coingecko_listed({symbol.upper()})
    return next(iter(listed), None)


def coin_data(cid: str) -> dict:
    with _client() as c:
        r = c.get(f"{coingecko.BASE}/coins/{cid}", headers=coingecko.headers(),
                  params={"localization": "false", "tickers": "false", "market_data": "true",
                          "community_data": "false", "developer_data": "false"})
        r.raise_for_status()
        return r.json()


def supply_data(coin: dict) -> dict:
    md = coin.get("market_data") or {}
    fdv = (md.get("fully_diluted_valuation") or {}).get("usd")
    mcap = (md.get("market_cap") or {}).get("usd")
    return {"circulating": md.get("circulating_supply"), "total": md.get("total_supply"), "max": md.get("max_supply"),
            "fdv_usd": fdv, "mcap_usd": mcap, "fdv_mcap": (fdv / mcap) if fdv and mcap else None}


# ---------- whitepaper ----------

def _client() -> httpx.Client:
    return httpx.Client(headers=UA, timeout=30, follow_redirects=True)


def _pdf_text(data: bytes) -> str:
    from hedge.intel.ksei import extract_pdf_bytes

    return extract_pdf_bytes(data, max_pages=WP_MAX_PAGES, max_chars=200_000)


def _html_text(html: str) -> str:
    from selectolax.lexbor import LexborHTMLParser

    cleaned = ""
    try:
        from readability import Document

        summary_html = Document(html).summary()
        if summary_html:
            cleaned = LexborHTMLParser(summary_html).text(separator="\n").strip()
    except Exception as e:  # noqa: BLE001
        log.debug("readability gagal, pakai selectolax: %s", type(e).__name__)
    if len(cleaned) >= 200:
        return cleaned
    doc = LexborHTMLParser(html)
    for n in doc.css("script, style, nav, footer"):
        n.decompose()
    return (doc.body.text(separator="\n") if doc.body else doc.text(separator="\n")) or ""


def extract(text: str, limit: int = WP_LIMIT) -> str:
    """Potong ke `limit` karakter; bagian tokenomics/alokasi/vesting didahulukan."""
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= limit:
        return text
    picked: list[str] = []
    used = 0
    last_end = -1
    for m in SECTION.finditer(text):
        if m.start() < last_end:
            continue
        start = max(0, m.start() - 200)
        end = min(len(text), m.start() + 3000)
        chunk = text[start:end]
        if used + len(chunk) > limit // 2:
            break
        picked.append(chunk)
        used += len(chunk)
        last_end = end
    head = text[: max(0, limit - used - 20)]
    out = "\n…\n".join(picked + [head]) if picked else head
    return out[:limit]


def _anchors(html: str, base: str) -> list[tuple[str, str]]:
    """[(teks tautan, URL absolut http/https)] dari halaman HTML."""
    from urllib.parse import urljoin, urlparse

    from selectolax.lexbor import LexborHTMLParser

    out = []
    for a in LexborHTMLParser(html).css("a[href]"):
        href = (a.attributes.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "javascript:")):
            continue
        u = urljoin(base, href)
        if urlparse(u).scheme in ("http", "https"):
            out.append(((a.text() or "").strip(), u))
    return out


def _pick(anchors: list[tuple[str, str]], pattern: re.Pattern, exclude: str = "") -> str | None:
    from urllib.parse import urlparse

    for text, u in anchors:
        if u.rstrip("/") == exclude.rstrip("/"):
            continue
        p = urlparse(u)
        if pattern.search(text) or pattern.search(p.netloc + p.path):
            return u
    return None


def find_whitepaper_url(coin: dict) -> str | None:
    """Link whitepaper CoinGecko; kalau kosong, cari di beranda resmi: whitepaper/litepaper → tokenomics → docs."""
    links = coin.get("links") or {}
    wp = (links.get("whitepaper") or "").strip()
    if wp:
        return wp
    homes = [h.strip() for h in links.get("homepage") or [] if h and h.strip()]
    if not homes:
        return None
    try:
        with _client() as c:
            r = c.get(homes[0])
            if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
                return None
            html = r.text[:WP_MAX_BYTES]
    except Exception as e:  # noqa: BLE001 - beranda mati/diblokir: lanjut tanpa whitepaper
        log.info("Beranda proyek gagal: %s", type(e).__name__)
        return None
    anchors = _anchors(html, homes[0])
    for pattern in (PAPER_LINK, TOKENOMICS_LINK, DOCS_LINK):
        found = _pick(anchors, pattern, exclude=homes[0])
        if found:
            return found
    return None


GITHUB_BLOB = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/blob/(.+)$")


def raw_url(url: str) -> str:
    """Link GitHub 'blob' (halaman HTML) → berkas mentah raw.githubusercontent.com."""
    m = GITHUB_BLOB.match(url)
    return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else url


def whitepaper_text(url: str | None) -> tuple[str, bool]:
    if not url:
        return "", False
    url = raw_url(url)
    try:
        with _client() as c:
            r = c.get(url)
            if r.status_code != 200:
                log.info("Whitepaper HTTP %s", r.status_code)
                return "", False
            data = r.content[:WP_MAX_BYTES]
            ctype = r.headers.get("content-type", "")
            if "pdf" in ctype or url.lower().split("?")[0].endswith(".pdf") or data[:5] == b"%PDF-":
                text = _pdf_text(data)
            else:
                html = data.decode(r.encoding or "utf-8", errors="replace")
                text = _html_text(html)
                # halaman docs: bagian tokenomics sering di sub-halaman sendiri
                sub = _pick(_anchors(html, url), TOKENOMICS_LINK, exclude=url)
                if sub:
                    try:
                        s = c.get(sub)
                        if s.status_code == 200 and "pdf" not in s.headers.get("content-type", ""):
                            text = _html_text(s.text[:WP_MAX_BYTES]) + "\n\n" + text
                    except httpx.HTTPError as e:
                        log.info("Sub-halaman tokenomics gagal: %s", type(e).__name__)
    except Exception as e:  # noqa: BLE001 - PDF rusak/hasil scan/link mati: lanjut tanpa whitepaper
        log.info("Whitepaper gagal: %s", type(e).__name__)
        return "", False
    text = extract(text)
    return (text, True) if len(text.strip()) >= 50 else ("", False)


# ---------- cache ----------

def cache_get(symbol: str) -> tuple[dict, datetime] | None:
    from hedge.store import db

    rows = db.client().table("tokenomics_cache").select("*").eq("symbol", symbol).execute().data
    if not rows:
        return None
    return rows[0]["view"], datetime.fromisoformat(rows[0]["at"])


def cache_put(symbol: str, view: TokenomicsView) -> None:
    from hedge.store import db

    db.client().table("tokenomics_cache").upsert({"symbol": symbol, "view": view.model_dump(mode="json"),
                                                  "at": datetime.now(timezone.utc).isoformat()}).execute()


def _llama(cid: str | None) -> dict:
    try:
        return defillama.fundamentals(cid) or {}
    except Exception as e:  # noqa: BLE001 - DefiLlama gagal: analisis tetap jalan tanpa TVL
        log.info("DefiLlama gagal: %s", type(e).__name__)
        return {}


# ---------- analis ----------

def tokenomics_view(symbol: str, *, job: str, now: datetime | None = None) -> TokenomicsView:
    """Raise budget.BudgetExhausted / LLMUnavailable kalau AI tidak tersedia (pemanggil memutuskan)."""
    now = now or datetime.now(timezone.utc)
    symbol = symbol.upper()
    try:
        cached = cache_get(symbol)
    except Exception as e:  # noqa: BLE001
        log.info("Cache tokenomics gagal: %s", type(e).__name__)
        cached = None
    # whitepaper gagal dibaca: coba lagi besoknya, jangan tunggu 30 hari
    fresh = timedelta(days=CACHE_DAYS if cached and cached[0].get("whitepaper_used") else RETRY_DAYS)
    if cached and now - cached[1] < fresh:
        view = TokenomicsView(**cached[0])
        view.defillama = _llama(coingecko_id(symbol))
        return view

    cid = coingecko_id(symbol)
    llama = _llama(cid)
    coin = coin_data(cid) if cid else {}
    data = supply_data(coin) if coin else {}
    wp_url = find_whitepaper_url(coin) if coin else None
    wp, wp_ok = whitepaper_text(wp_url)
    payload = {"simbol": symbol, "nama": coin.get("name"), "deskripsi": ((coin.get("description") or {}).get("en") or "")[:2000],
               "data_suplai": data, "whitepaper": wp if wp_ok else "tidak tersedia"}
    if llama:
        payload["data_defillama"] = llama
    with budget.job(job):
        ai = ask_json(load_prompt("tokenomics"), json.dumps(payload, ensure_ascii=False, default=str), TokenomicsAI)
    view = TokenomicsView(**ai.model_dump(), data=data, whitepaper_used=wp_ok, defillama=llama,
                          whitepaper_url=wp_url or "")
    try:
        cache_put(symbol, view)
    except Exception as e:  # noqa: BLE001
        log.info("Simpan cache tokenomics gagal: %s", type(e).__name__)
    return view
