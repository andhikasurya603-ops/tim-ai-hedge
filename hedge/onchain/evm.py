"""Transfer token ERC-20: Etherscan API V2 (satu key, banyak jaringan) dengan cadangan RPC publik gratis.

Free tier Etherscan tidak mencakup semua jaringan (mis. BSC/Base). Untuk jaringan itu dipakai `eth_getLogs`
di RPC publik; kalau RPC juga gagal, kontrak ditandai "tidak terpantau" oleh pemanggil.
"""
from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta, timezone

import httpx

from hedge.onchain.contracts import EVM_CHAINS
from hedge.onchain.quota import QuotaExhausted, Transfer, UnsupportedChain, check, take

log = logging.getLogger(__name__)

API = "https://api.etherscan.io/v2/api"
PAGE_SIZE = 1000
MAX_PAGES = 10  # Etherscan: page × offset ≤ 10.000; sisanya dilanjutkan run berikutnya
MIN_INTERVAL = 1 / 3  # throttle 3 permintaan/detik (free tier 5/detik)
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
CHAIN_NAME = {v: k for k, v in EVM_CHAINS.items()}
# RPC publik gratis tanpa key (cadangan untuk jaringan di luar free tier Etherscan)
PUBLIC_RPC: dict[str, list[str]] = {  # gratis, tanpa key; dicoba berurutan (dicek 4 Des 2026)
    "binance-smart-chain": ["https://bsc-rpc.publicnode.com"],
    "base": ["https://base-rpc.publicnode.com"],
    "ethereum": ["https://ethereum-rpc.publicnode.com"],
    # publicnode Arbitrum kini meminta token untuk eth_getLogs ("Archive requests require a personal token");
    # RPC resmi Arbitrum gratis dan melayani getLogs 2.000 blok.
    "arbitrum-one": ["https://arb1.arbitrum.io/rpc", "https://arbitrum-one-rpc.publicnode.com"],
    "polygon-pos": ["https://polygon-bor-rpc.publicnode.com"],
}
RPC_CHUNK = 2000  # blok per eth_getLogs (batas umum RPC publik)
RPC_MAX_CHUNKS = 20
RPC_MIN_CHUNK = 50  # rentang terkecil saat RPC menolak karena hasil terlalu banyak
_SPLIT_HINTS = ("exceeds max results", "too many", "range", "limit exceeded")
UNSUPPORTED_HINTS = ("not supported for this chain", "upgrade your api plan", "missing or unsupported chainid")
DAILY_LIMIT_HINTS = ("max daily rate limit", "daily limit")
RATE_HINTS = ("max calls per sec", "rate limit reached")

_last = 0.0


def _sleep(s: float) -> None:
    time.sleep(s)


def _throttle() -> None:
    global _last
    wait = MIN_INTERVAL - (time.monotonic() - _last)
    if wait > 0:
        _sleep(wait)
    _last = time.monotonic()


def _key() -> str:
    k = os.environ.get("ETHERSCAN_API_KEY", "")
    if not k:
        raise RuntimeError("ETHERSCAN_API_KEY belum diisi")
    return k


def _call(client: httpx.Client, params: dict) -> list | dict | str:
    """Satu panggilan Etherscan V2 (dengan kuota & throttle). Return `result`."""
    for attempt in range(3):
        take("etherscan")
        _throttle()
        r = client.get(API, params={**params, "apikey": _key()}, timeout=30)
        r.raise_for_status()
        body = r.json()
        res = body.get("result")
        if str(body.get("status")) == "1" or (isinstance(res, list) and not res):
            return res if res is not None else []
        text = f"{body.get('message', '')} {res if isinstance(res, str) else ''}".lower()
        if "no transactions found" in text or "no records found" in text:
            return []
        if any(h in text for h in UNSUPPORTED_HINTS):
            raise UnsupportedChain(str(res)[:200])
        if any(h in text for h in DAILY_LIMIT_HINTS):
            raise QuotaExhausted("etherscan")
        if any(h in text for h in RATE_HINTS) and attempt < 2:
            _sleep(1.0)
            continue
        if params.get("module") == "proxy" and "result" in body:
            return res
        raise RuntimeError(f"Etherscan: {str(res)[:200]}")
    raise RuntimeError("Etherscan: batas per detik terus tercapai")


def _transfer(chain: str, t: dict) -> Transfer:
    dec = int(t.get("tokenDecimal") or 18)
    return Transfer(chain=chain, tx_hash=t["hash"], from_addr=(t.get("from") or "").lower(),
                    to_addr=(t.get("to") or "").lower(), amount=int(t["value"]) / 10**dec,
                    at=datetime.fromtimestamp(int(t["timeStamp"]), tz=timezone.utc))


def evm_transfers(chain_id: int, contract: str, since_block: int, *, client: httpx.Client | None = None,
                  allow_near: bool = False) -> tuple[list[Transfer], int]:
    """Transfer token sejak `since_block` (inklusif). Return (transfer, blok awal untuk run berikutnya)."""
    check("etherscan", allow_near=allow_near)
    chain = CHAIN_NAME.get(chain_id, str(chain_id))
    own = client is None
    client = client or httpx.Client()
    out: list[Transfer] = []
    seen: set[tuple[str, str]] = set()
    last = since_block - 1
    try:
        for page in range(1, MAX_PAGES + 1):
            rows = _call(client, {"chainid": chain_id, "module": "account", "action": "tokentx",
                                  "contractaddress": contract, "startblock": since_block, "endblock": 99_999_999,
                                  "page": page, "offset": PAGE_SIZE, "sort": "asc"})
            for t in rows or []:
                k = (t["hash"], str(t.get("logIndex", "")))
                if k in seen:
                    continue
                seen.add(k)
                out.append(_transfer(chain, t))
                last = max(last, int(t["blockNumber"]))
            if not rows or len(rows) < PAGE_SIZE:
                break
    finally:
        if own:
            client.close()
    return out, (last + 1 if out else since_block)


def initial_block(chain_id: int, now: datetime, *, client: httpx.Client | None = None) -> int:
    """Kursor awal = blok ±24 jam lalu (tidak pernah memindai seluruh riwayat)."""
    own = client is None
    client = client or httpx.Client()
    try:
        res = _call(client, {"chainid": chain_id, "module": "block", "action": "getblocknobytime",
                             "timestamp": int((now - timedelta(hours=24)).timestamp()), "closest": "before"})
        return int(res)
    finally:
        if own:
            client.close()


# ---------- cadangan: RPC publik ----------

def _rpc(client: httpx.Client, url: str, method: str, params: list):
    r = client.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, timeout=30)
    r.raise_for_status()
    body = r.json()
    if body.get("error"):
        raise RuntimeError(f"RPC {method}: {str(body['error'])[:200]}")
    return body["result"]


def _block_ts(client: httpx.Client, url: str, n: int) -> int:
    return int(_rpc(client, url, "eth_getBlockByNumber", [hex(n), False])["timestamp"], 16)


def _urls(chain: str) -> list[str]:
    v = PUBLIC_RPC[chain]
    return [v] if isinstance(v, str) else list(v)


def _first_ok(chain: str, fn):
    """Jalankan `fn(url)` di tiap RPC publik jaringan itu sampai ada yang berhasil."""
    last: Exception | None = None
    for url in _urls(chain):
        try:
            return fn(url)
        except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as e:
            last = e
            log.info("RPC publik gagal, coba cadangan: %s", type(e).__name__)
    assert last is not None
    raise last


def rpc_latest_block(chain: str, *, client: httpx.Client | None = None) -> int:
    own = client is None
    client = client or httpx.Client()
    try:
        return _first_ok(chain, lambda url: int(_rpc(client, url, "eth_blockNumber", []), 16))
    finally:
        if own:
            client.close()


def rpc_initial_block(chain: str, now: datetime, *, client: httpx.Client | None = None) -> int:
    """Perkiraan blok ±24 jam lalu dari rata-rata waktu blok 10.000 blok terakhir."""
    own = client is None
    client = client or httpx.Client()

    def at(url: str) -> int:
        latest = int(_rpc(client, url, "eth_blockNumber", []), 16)
        t1, t0 = _block_ts(client, url, latest), _block_ts(client, url, max(latest - 10_000, 0))
        per_block = max((t1 - t0) / 10_000, 0.05)
        return max(latest - int((t1 - (now - timedelta(hours=24)).timestamp()) / per_block), 0)

    try:
        return _first_ok(chain, at)
    finally:
        if own:
            client.close()


def _logs(client: httpx.Client, url: str, contract: str, a: int, b: int) -> list:
    """eth_getLogs untuk blok a..b; rentang dibelah dua bila RPC menolak karena hasil terlalu banyak."""
    try:
        return _rpc(client, url, "eth_getLogs", [{"address": contract, "topics": [TRANSFER_TOPIC],
                                                  "fromBlock": hex(a), "toBlock": hex(b)}])
    except RuntimeError as e:
        if b - a + 1 > RPC_MIN_CHUNK and any(h in str(e).lower() for h in _SPLIT_HINTS):
            mid = (a + b) // 2
            return _logs(client, url, contract, a, mid) + _logs(client, url, contract, mid + 1, b)
        raise


def rpc_transfers(chain: str, contract: str, since_block: int, *, decimals: int | None,
                  client: httpx.Client | None = None) -> tuple[list[Transfer], int]:
    """Event Transfer lewat `eth_getLogs` di RPC publik (tanpa kuota Etherscan). Waktu tiap log diperkirakan
    dengan interpolasi linear antara waktu blok awal dan blok terbaru. RPC cadangan dicoba bila yang pertama gagal."""
    if chain not in PUBLIC_RPC:
        raise UnsupportedChain(f"tidak ada RPC publik untuk {chain}")
    own = client is None
    client = client or httpx.Client()
    dec = decimals if decimals is not None else 18

    def fetch(url: str):
        latest = int(_rpc(client, url, "eth_blockNumber", []), 16)
        end = min(latest, since_block + RPC_CHUNK * RPC_MAX_CHUNKS - 1)
        if end < since_block:
            return None
        t0, t1 = _block_ts(client, url, since_block), _block_ts(client, url, end)
        logs = []
        start = since_block
        while start <= end:
            stop = min(start + RPC_CHUNK - 1, end)
            logs += _logs(client, url, contract, start, stop)
            start = stop + 1
        return end, t0, t1, logs

    try:
        got = _first_ok(chain, fetch)
    finally:
        if own:
            client.close()
    if got is None:
        return [], since_block
    end, t0, t1, logs = got
    span = max(end - since_block, 1)
    out = []
    for lg in logs:
        topics = lg.get("topics") or []
        if len(topics) < 3:  # Transfer ERC-721/format lain dilewati
            continue
        n = int(lg["blockNumber"], 16)
        ts = t0 + (t1 - t0) * (n - since_block) / span
        out.append(Transfer(chain=chain, tx_hash=lg["transactionHash"], from_addr="0x" + topics[1][-40:].lower(),
                            to_addr="0x" + topics[2][-40:].lower(), amount=int(lg.get("data") or "0x0", 16) / 10**dec,
                            at=datetime.fromtimestamp(round(ts), tz=timezone.utc)))
    return out, end + 1
