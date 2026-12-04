"""TVL, fee, dan pendapatan dari DefiLlama (gratis, tanpa kunci) sebagai fundamental crypto.

Koin dicocokkan lewat id CoinGecko. Protokol induk (mis. Aave) menjumlahkan semua versinya (V2, V3, ...) dan
fee diambil dari induk. Koin jaringan (Solana, Sui, ...) memakai TVL dan fee jaringan. Daftar protokol disimpan
ringkas di data/cache sekali sehari (folder ini tidak di-commit dan tidak diunggah sebagai artifact).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from hedge.data import relay

log = logging.getLogger(__name__)

CACHE = Path(__file__).resolve().parents[2] / "data" / "cache"
LITE_URL = "https://api.llama.fi/lite/protocols2"
CHAINS_URL = "https://api.llama.fi/v2/chains"
FEES_PROTOCOL = "https://api.llama.fi/summary/fees/{name}"
FEES_CHAIN = "https://api.llama.fi/overview/fees/{name}"
KEEP = ("name", "geckoId", "parentProtocol", "tvl", "tvlPrevWeek", "category", "excludeTvlFromParent",
        "deprecated")


def _today_path(name: str) -> Path:
    return CACHE / f"{name}_{datetime.now(timezone.utc).date().isoformat()}.json"


def _write_cache(name: str, data) -> None:
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        for old in CACHE.glob(f"{name}_*.json"):
            old.unlink(missing_ok=True)
        _today_path(name).write_text(json.dumps(data), encoding="utf-8")
    except OSError as e:
        log.info("Cache DefiLlama gagal ditulis: %s", type(e).__name__)


def _read_cache(name: str):
    try:
        return json.loads(_today_path(name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _lite() -> dict:
    """{"protocols": [...ringkas], "parents": [{id, gecko_id}]}, disimpan sekali sehari."""
    got = _read_cache("llama_lite")
    if got is not None:
        return got
    j = relay.get_json(LITE_URL, timeout=90)
    slim = {"protocols": [{k: p.get(k) for k in KEEP} for p in j.get("protocols") or []
                          if p.get("geckoId") or p.get("parentProtocol")],
            "parents": [{"id": p.get("id"), "gecko_id": p.get("gecko_id")} for p in j.get("parentProtocols") or []
                        if p.get("gecko_id")]}
    _write_cache("llama_lite", slim)
    return slim


def _protocols() -> list[dict]:
    return _lite()["protocols"]


def _parents() -> list[dict]:
    return _lite()["parents"]


def _chains() -> list[dict]:
    got = _read_cache("llama_chains")
    if got is None:
        got = [{k: c.get(k) for k in ("name", "gecko_id", "tvl")} for c in relay.get_json(CHAINS_URL, timeout=60)
               if c.get("gecko_id")]
        _write_cache("llama_chains", got)
    return got


def _fees(kind: str, name: str, data_type: str) -> dict:
    url = (FEES_CHAIN if kind == "chain" else FEES_PROTOCOL).format(name=name)
    return relay.get_json(url, {"dataType": data_type, "excludeTotalDataChart": "true",
                                "excludeTotalDataChartBreakdown": "true"}, timeout=30)


def _add_fees(out: dict, kind: str, name: str) -> None:
    try:
        f = _fees(kind, name, "dailyFees")
        out["fee_24j_usd"], out["fee_30h_usd"] = f.get("total24h"), f.get("total30d")
        r = _fees(kind, name, "dailyRevenue")
        out["pendapatan_30h_usd"] = r.get("total30d")
    except Exception as e:  # noqa: BLE001 - banyak protokol tidak punya data fee
        log.info("Fee DefiLlama tidak tersedia: %s", type(e).__name__)
    for k in [k for k, v in out.items() if v is None]:
        del out[k]


def _slug(name: str) -> str:
    return "-".join(str(name).lower().split())


def fundamentals(cid: str | None) -> dict | None:
    """{jenis, tvl_usd, tvl_chg_7h_pct?, fee_24j_usd?, fee_30h_usd?, pendapatan_30h_usd?, kategori?} atau None."""
    if not cid:
        return None
    parent_ids = {p["id"] for p in _parents() if p.get("gecko_id") == cid}
    rows = [p for p in _protocols()
            if (p.get("parentProtocol") in parent_ids and not p.get("excludeTvlFromParent"))
            or (p.get("geckoId") == cid and p.get("parentProtocol") not in parent_ids)]
    rows = [p for p in rows if (p.get("tvl") or 0) > 0]
    if rows:
        tvl = sum(float(p["tvl"]) for p in rows)
        prev = sum(float(p.get("tvlPrevWeek") or 0) for p in rows)
        out = {"jenis": "protokol", "kategori": max(rows, key=lambda p: p["tvl"]).get("category"), "tvl_usd": tvl,
               "tvl_chg_7h_pct": (tvl / prev - 1) * 100 if prev > 0 and all(p.get("tvlPrevWeek") for p in rows)
               else None}
        slug = next(iter(parent_ids)).split("#", 1)[1] if parent_ids else _slug(max(rows, key=lambda p: p["tvl"])["name"])
        _add_fees(out, "protocol", slug)
        return out
    chain = next((c for c in _chains() if c.get("gecko_id") == cid), None)
    if chain:
        out = {"jenis": "jaringan", "tvl_usd": float(chain.get("tvl") or 0)}
        _add_fees(out, "chain", str(chain["name"]).lower())
        return out
    return None


def lines(d: dict | None) -> list[str]:
    from hedge.report.format import fmt_big, fmt_signed_pct

    if not d or d.get("tvl_usd") is None:
        return []
    tvl = f"TVL {fmt_big(d['tvl_usd'], prefix='US$')}"
    if d.get("tvl_chg_7h_pct") is not None:
        tvl += f" ({fmt_signed_pct(d['tvl_chg_7h_pct'], 1)} dalam 7 hari)"
    out = [f"• {tvl} · sumber: DefiLlama"]
    if d.get("fee_30h_usd") is not None:
        line = f"• Fee 30 hari {fmt_big(d['fee_30h_usd'], prefix='US$')}"
        if d.get("pendapatan_30h_usd") is not None:
            line += f" · pendapatan protokol {fmt_big(d['pendapatan_30h_usd'], prefix='US$')}"
        out.append(line)
    return out
