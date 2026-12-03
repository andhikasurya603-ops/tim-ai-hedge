"""Kolektor berita & rumor: RSS, Reddit (OAuth gratis), kanal Telegram publik (t.me/s/), CryptoPanic.

Sumber yang butuh akun dilewati dengan peringatan kalau env-nya kosong. Satu sumber gagal tidak menghentikan yang lain.
"""
from __future__ import annotations

import calendar
import logging
import os
from datetime import datetime, timezone

import feedparser
import httpx
from selectolax.lexbor import LexborHTMLParser

from hedge.intel.normalize import IntelItem
from hedge.intel.sources import Source, load_sources

log = logging.getLogger(__name__)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/130.0 Safari/537.36"}
REDDIT_UA = "linux:tim-ai-hedge:v1 (personal research bot)"
TIMEOUT = 20


def _text(html: str) -> str:
    if not html:
        return ""
    if "<" not in html:
        return html.strip()
    return " ".join(LexborHTMLParser(f"<div>{html}</div>").text(separator=" ").split())


def _kind(src: Source) -> str:
    return src.default_kind


def _rss(client: httpx.Client, src: Source, since: datetime) -> list[IntelItem]:
    r = client.get(src.url, headers=UA, timeout=TIMEOUT, follow_redirects=True)
    r.raise_for_status()
    feed = feedparser.parse(r.content)
    out = []
    for e in feed.entries:
        tp = e.get("published_parsed") or e.get("updated_parsed")
        published = datetime.fromtimestamp(calendar.timegm(tp), tz=timezone.utc) if tp else None
        if published and published < since:
            continue
        link = e.get("link") or e.get("id")
        title = _text(e.get("title", ""))
        if not link or not title:
            continue
        out.append(IntelItem(kind=_kind(src), source=src.id, source_market=src.market, source_url=link.strip(),
                             title=title[:500], summary=_text(e.get("summary", ""))[:2000], published_at=published))
    return out


def _reddit_token(client: httpx.Client) -> str | None:
    cid, sec = os.environ.get("REDDIT_CLIENT_ID"), os.environ.get("REDDIT_CLIENT_SECRET")
    if not cid or not sec:
        return None
    r = client.post("https://www.reddit.com/api/v1/access_token", data={"grant_type": "client_credentials"},
                    auth=(cid, sec), headers={"User-Agent": REDDIT_UA}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["access_token"]


def _reddit(client: httpx.Client, src: Source, since: datetime, token: str) -> list[IntelItem]:
    r = client.get(f"https://oauth.reddit.com/r/{src.name}/new", params={"limit": 50},
                   headers={"Authorization": f"Bearer {token}", "User-Agent": REDDIT_UA}, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for ch in r.json().get("data", {}).get("children", []):
        d = ch.get("data") or {}
        published = datetime.fromtimestamp(float(d.get("created_utc") or 0), tz=timezone.utc)
        if published < since or not d.get("title"):
            continue
        url = "https://www.reddit.com" + (d.get("permalink") or "").rstrip("/")
        out.append(IntelItem(kind=_kind(src), source=src.id, source_market=src.market, source_url=url,
                             title=d["title"][:500], summary=(d.get("selftext") or "")[:2000], published_at=published,
                             data={"score": d.get("score")}))
    return out


def _telegram(client: httpx.Client, src: Source, since: datetime) -> list[IntelItem]:
    r = client.get(f"https://t.me/s/{src.name}", headers=UA, timeout=TIMEOUT, follow_redirects=True)
    r.raise_for_status()
    doc = LexborHTMLParser(r.text)
    out = []
    for w in doc.css("div.tgme_widget_message"):
        post = w.attributes.get("data-post")
        body = w.css_first(".tgme_widget_message_text")
        tnode = w.css_first("time[datetime]")
        if not post or body is None:
            continue
        text = " ".join(body.text(separator=" ").split())
        published = datetime.fromisoformat(tnode.attributes["datetime"]) if tnode else None
        if published and published < since:
            continue
        first = text.split(". ")[0] if len(text) > 200 else text
        out.append(IntelItem(kind=_kind(src), source=src.id, source_market=src.market,
                             source_url=f"https://t.me/{post}", title=first[:200], summary=text[:2000],
                             published_at=published))
    return out


def _cryptopanic(client: httpx.Client, src: Source, since: datetime, token: str) -> list[IntelItem]:
    r = client.get("https://cryptopanic.com/api/developer/v2/posts/",
                   params={"auth_token": token, "public": "true", "kind": "news"}, headers=UA, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for p in r.json().get("results") or []:
        published = datetime.fromisoformat(p["published_at"].replace("Z", "+00:00")) if p.get("published_at") else None
        if published and published < since:
            continue
        url = p.get("original_url") or p.get("url") or f"https://cryptopanic.com/news/{p.get('id')}/{p.get('slug', '')}"
        codes = [c.get("code") for c in (p.get("currencies") or p.get("instruments") or []) if c.get("code")]
        out.append(IntelItem(kind=_kind(src), source=src.id, source_market=src.market, source_url=url,
                             title=(p.get("title") or "")[:500], summary=_text(p.get("description") or "")[:2000],
                             published_at=published, data={"currencies": codes} if codes else None))
    return out


FAIL_ALERT_AFTER = 6  # gagal 6 kali berturut-turut (± 3 jam) → peringatan Telegram (maks 1×/6 jam per sumber)


def _track_failures(ok: set[str], failed: dict[str, str]) -> None:
    """Hitung kegagalan beruntun per sumber di settings.news_fail_streak; sumber yang mati dilaporkan."""
    from hedge.intel import official

    old = official._get_map("news_fail_streak")
    streak = {k: v for k, v in old.items() if k not in ok}
    for sid, err in failed.items():
        streak[sid] = int(streak.get(sid, 0)) + 1
        if streak[sid] >= FAIL_ALERT_AFTER:
            official.report_failure(sid, f"gagal {streak[sid]} kali berturut-turut ({err})")
    if streak != old:
        try:
            official.STATE.set("news_fail_streak", streak)
        except Exception as e:  # noqa: BLE001
            log.warning("Simpan hitungan gagal sumber berita gagal: %s", type(e).__name__)


def fetch_news(since: datetime, client: httpx.Client | None = None, sources: list[Source] | None = None,
               warnings: list[str] | None = None) -> list[IntelItem]:
    sources = load_sources() if sources is None else sources
    warnings = warnings if warnings is not None else []
    own = client is None
    client = client or httpx.Client()
    items: list[IntelItem] = []
    reddit_token: str | None | bool = False  # False = belum dicoba
    ok: set[str] = set()
    failed: dict[str, str] = {}
    try:
        for src in sources:
            try:
                if src.type == "rss":
                    items += _rss(client, src, since)
                elif src.type == "telegram_public":
                    items += _telegram(client, src, since)
                elif src.type == "reddit":
                    if reddit_token is False:
                        reddit_token = _reddit_token(client)
                        if reddit_token is None:
                            warnings.append("Sumber Reddit dilewati: REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET belum di-set")
                    if reddit_token:
                        items += _reddit(client, src, since, reddit_token)
                elif src.type == "cryptopanic":
                    token = os.environ.get("CRYPTOPANIC_TOKEN")
                    if token:
                        items += _cryptopanic(client, src, since, token)
                ok.add(src.id)
            except Exception as e:  # noqa: BLE001 - satu sumber gagal tidak menghentikan yang lain
                if src.type == "reddit" and reddit_token is False:
                    reddit_token = None
                warnings.append(f"Sumber {src.id} gagal: {type(e).__name__}")
                failed[src.id] = type(e).__name__
                log.warning("Sumber %s gagal: %s", src.id, e)
        _track_failures(ok, failed)
        return items
    finally:
        if own:
            client.close()
