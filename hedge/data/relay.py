"""GET JSON langsung, lalu lewat relai Supabase (`idx-relay`) kalau IP runner GitHub diblokir.

Dipakai untuk Tokocrypto (HTTP 451 dari IP AS), Indodax, dan Binance market data (Binance memblokir IP AS). Daftar host harus sama dengan daftar putih di
`supabase/functions/idx-relay/index.ts`. Relai dibaca dari `IDX_RELAY_URLS` (dipisah koma) dan `IDX_RELAY_SECRET`.
"""
from __future__ import annotations

import logging
import os
from typing import Any

import httpx

log = logging.getLogger(__name__)

RELAY_HOSTS = frozenset({"www.idx.co.id", "idx.co.id", "www.idx.id", "idx.id",
                         "www.tokocrypto.com", "cloudme-toko.2meta.app",
                         "indodax.com", "data-api.binance.vision"})
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/130 Safari/537.36", "Accept": "application/json, text/plain, */*"}


class Blocked(RuntimeError):
    """Jalur langsung dan semua relai gagal."""


def relays() -> list[tuple[str, str]]:
    secret = os.environ.get("IDX_RELAY_SECRET", "")
    urls = [u.strip() for u in os.environ.get("IDX_RELAY_URLS", "").split(",") if u.strip()]
    return [(u, secret) for u in urls] if secret else []


def _json(r: httpx.Response) -> Any:
    if r.status_code != 200:
        return None
    try:
        return r.json()
    except ValueError:
        return None


def get_json(url: str, params: dict | None = None, *, client: httpx.Client | None = None,
             timeout: float = 30) -> Any:
    """JSON dari `url`; kalau gagal (mis. 451/403) coba tiap relai. Raise Blocked kalau semua gagal."""
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    target = httpx.URL(url, params=params) if params else httpx.URL(url)
    errors: list[str] = []
    try:
        try:
            r = client.get(target, headers=UA, timeout=timeout)
            data = _json(r)
            if data is not None:
                return data
            errors.append(f"{target.host}: HTTP {r.status_code}")
        except httpx.HTTPError as e:
            errors.append(f"{target.host}: {type(e).__name__}")
        if target.host not in RELAY_HOSTS:
            raise Blocked("; ".join(errors) + "; host tidak ada di daftar relai")
        for relay_url, secret in relays():
            host = httpx.URL(relay_url).host
            try:
                data = _json(client.get(relay_url, params={"url": str(target)}, headers={"x-relay-secret": secret},
                                        timeout=timeout + 10))
                if data is not None:
                    log.info("%s lewat relai", target.host)
                    return data
                errors.append(f"relai {host}: gagal")
            except httpx.HTTPError as e:
                errors.append(f"relai {host}: {type(e).__name__}")
        raise Blocked("; ".join(errors) or "tidak ada jalur")
    finally:
        if own:
            client.close()


def get_bytes(url: str, *, magic: bytes, client: httpx.Client | None = None, timeout: float = 30,
              max_bytes: int = 10_000_000) -> bytes:
    """Berkas biner (mis. PDF) dari `url`, lalu lewat relai. Isi harus diawali `magic` (halaman blokir HTML ditolak)."""
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    target = httpx.URL(url)
    errors: list[str] = []

    def ok(r: httpx.Response) -> bytes | None:
        return r.content[:max_bytes] if r.status_code == 200 and r.content.startswith(magic) else None

    try:
        try:
            r = client.get(target, headers={"User-Agent": UA["User-Agent"]}, timeout=timeout)
            data = ok(r)
            if data is not None:
                return data
            errors.append(f"{target.host}: HTTP {r.status_code}")
        except httpx.HTTPError as e:
            errors.append(f"{target.host}: {type(e).__name__}")
        if target.host not in RELAY_HOSTS:
            raise Blocked("; ".join(errors) + "; host tidak ada di daftar relai")
        for relay_url, secret in relays():
            host = httpx.URL(relay_url).host
            try:
                data = ok(client.get(relay_url, params={"url": str(target)}, headers={"x-relay-secret": secret},
                                     timeout=timeout + 10))
                if data is not None:
                    log.info("%s lewat relai", target.host)
                    return data
                errors.append(f"relai {host}: gagal")
            except httpx.HTTPError as e:
                errors.append(f"relai {host}: {type(e).__name__}")
        raise Blocked("; ".join(errors) or "tidak ada jalur")
    finally:
        if own:
            client.close()
