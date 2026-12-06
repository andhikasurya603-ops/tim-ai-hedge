"""Penilaian penting/tidak + alasan + cakupan dampak intel (AI batch, job `intel`); cadangan aturan kata kunci."""
from __future__ import annotations

import json
import logging
import re
from typing import Literal

from pydantic import BaseModel, Field

from hedge.agents import budget
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.agents.roles import load_prompt
from hedge.intel.normalize import IntelItem

log = logging.getLogger(__name__)

BATCH = 20
Level = Literal["rendah", "sedang", "tinggi"]
Dir = Literal["positif", "negatif", "netral"]
Scope = Literal["aset_spesifik", "semua_crypto", "semua_saham_idx", "semua_saham_us", "pasar_global", "tidak_berdampak"]

HIGH = re.compile(r"suspen|penghentian sementara|gagal bayar|default|pailit|bangkrut|bankrupt|akuisisi|acquisition|"
                  r"acquire|merger|takeover|delist|penghapusan pencatatan|hack|exploit|dibobol|pembobolan|"
                  r"breach|stolen|dicuri|pkpu|halted|trading halt", re.I)
NEG = re.compile(r"suspen|gagal bayar|default|pailit|bangkrut|bankrupt|delist|hack|exploit|dibobol|pembobolan|"
                 r"breach|stolen|dicuri|pkpu|halted|anjlok|turun|rugi|loss|lawsuit|gugatan|"
                 r"retas|peretasan|melepas|jual seluruh|jual semua|panic|fear|ketakutan|crash|bearish|"
                 r"dump|outflow|denda|ban\b|larangan|dilarang|tolak|ditolak|tunda|ditunda|melemah|"
                 r"terkoreksi|resesi|recession|tertekan", re.I)
POS = re.compile(r"akuisisi|acquisition|merger|takeover|buyback|dividen|dividend|laba naik|rekor|record high|"
                 r"listing|partnership|kemitraan|approved|disetujui|"
                 r"pembelian|akumulasi|borong|menguat|melonjak|bullish|rally|surge|rebound|inflow|"
                 r"upgrade|mainnet|adopsi|adoption|ekspansi|expansion|terobosan|breakthrough|"
                 r"pangkas suku bunga|rate cut|stimulus", re.I)


FORM4_BIG_USD = 1_000_000  # transaksi orang dalam di pasar (kode P/S) senilai ≥ ini dinilai "tinggi"
RANK = {"rendah": 0, "sedang": 1, "tinggi": 2}
MARKET_SCOPE = {"CRYPTO": ("semua_crypto", "Pasar Crypto (Umum)"),
                "IDX": ("semua_saham_idx", "Saham IDX (Umum)"),
                "US": ("semua_saham_us", "Saham US (Umum)")}


def data_brief(data: dict | None) -> dict | None:
    """Ringkas `data` terstruktur (Form 4, jenis pengumuman BEI, dsb.) untuk AI: kecil dan tanpa nilai None."""
    if not data:
        return None
    out = {k: v for k, v in data.items() if k not in ("transactions", "ai_analysis")
           and v is not None and not isinstance(v, (dict, list))}
    txs = data.get("transactions")
    if isinstance(txs, list):
        out["transactions"] = [{k: t.get(k) for k in ("code", "acquired_disposed", "shares", "price", "value")
                                if t.get(k) is not None} for t in txs[:5]]
    return out or None


def _form4_trade(data: dict | None) -> tuple[float, float]:
    """(nilai beli pasar, nilai jual pasar) dalam US$ dari Form 4."""
    buy = sell = 0.0
    for t in (data or {}).get("transactions") or []:
        v = t.get("value")
        if v is None and t.get("shares") is not None and t.get("price") is not None:
            v = float(t["shares"]) * float(t["price"])
        v = float(v or 0)
        if t.get("code") == "P":
            buy += v
        elif t.get("code") == "S":
            sell += v
    return buy, sell


def _default_scope(it: IntelItem) -> tuple[str, str]:
    if it.assets:
        syms = ", ".join(dict.fromkeys(s for _, s in it.assets[:3]))
        return "aset_spesifik", f"Khusus {syms}"
    if it.source_market in MARKET_SCOPE:
        return MARKET_SCOPE[it.source_market]
    return "tidak_berdampak", "Umum / lintas pasar"


class Assessment(BaseModel):
    hash: str
    summary_id: str
    importance: Level
    direction: Dir
    reason: str = ""
    scope: str | None = None
    impact_label: str = ""
    extra_assets: list[str] = Field(default_factory=list)


class _Out(BaseModel):
    idx: int
    ringkasan: str = ""
    importance: Level = "rendah"
    direction: Dir = "netral"
    alasan: str = ""
    cakupan: Scope | None = None
    dampak_teks: str = ""
    aset_tambahan: list[str] = Field(default_factory=list)


class _Batch(BaseModel):
    items: list[_Out] = Field(default_factory=list)


def keyword_assess(it: IntelItem) -> Assessment:
    text = f"{it.title} {it.summary or ''}"
    level: Level = "tinggi" if HIGH.search(text) else "rendah"
    scope, impact_label = _default_scope(it)
    d_raw = it.data or {}
    if d_raw.get("jenis") == "kepemilikan" and d_raw.get("perubahan_lembar"):
        delta = float(d_raw["perubahan_lembar"])
        pct_diff = abs((d_raw.get("setelah_pct") or 0) - (d_raw.get("sebelum_pct") or 0))
        imp: Level = "tinggi" if (pct_diff >= 1.0 or d_raw.get("direksi_komisaris") or d_raw.get("pengendali")) else "sedang"
        d_dir: Dir = "positif" if delta > 0 else "negatif"
        reason = "Akumulasi kepemilikan pemegang saham besar/pengendali." if delta > 0 else "Distribusi kepemilikan pemegang saham besar/pengendali."
        return Assessment(hash=it.hash, summary_id=it.title[:300], importance=imp, direction=d_dir,
                          reason=reason, scope=scope, impact_label=impact_label)
    buy, sell = _form4_trade(d_raw)
    if max(buy, sell) >= FORM4_BIG_USD:
        d_dir = "positif" if buy >= sell else "negatif"
        reason = "Pembelian orang dalam (Form 4) bernilai besar." if buy >= sell else "Penjualan orang dalam (Form 4) bernilai besar."
        return Assessment(hash=it.hash, summary_id=it.title[:300], importance="tinggi", direction=d_dir,
                          reason=reason, scope=scope, impact_label=impact_label)
    if max(buy, sell) > 0:
        d_dir = "positif" if buy >= sell else "negatif"
        reason = "Pembelian orang dalam (Form 4)." if buy >= sell else "Penjualan orang dalam (Form 4)."
        return Assessment(hash=it.hash, summary_id=it.title[:300], importance=level, direction=d_dir,
                          reason=reason, scope=scope, impact_label=impact_label)
    m_neg = NEG.search(text)
    m_pos = POS.search(text)
    if m_neg and not m_pos:
        d: Dir = "negatif"
        reason = f"Terdeteksi sinyal risiko/tekanan jual ({m_neg.group(0).lower()})."
    elif m_pos and not m_neg:
        d = "positif"
        reason = f"Terdeteksi sinyal katalis/sentimen positif ({m_pos.group(0).lower()})."
    elif m_neg:
        d = "negatif"
        reason = f"Terdapat risiko negatif ({m_neg.group(0).lower()}) yang perlu diwaspadai."
    else:
        d = "netral"
        reason = "Belum ada sinyal katalis atau risiko harga yang dominan."
    return Assessment(hash=it.hash, summary_id=it.title[:300], importance=level, direction=d,
                      reason=reason, scope=scope, impact_label=impact_label)


def assess(items: list[IntelItem]) -> list[Assessment]:
    """Satu panggilan AI per ≤ 20 item (job `intel`). Kuota habis / AI mati → aturan kata kunci."""
    out: list[Assessment] = []
    ai_ok = True
    for start in range(0, len(items), BATCH):
        chunk = items[start:start + BATCH]
        got: dict[int, _Out] = {}
        if ai_ok:
            payload = {"item": [{"idx": i, "label": x.kind, "sumber": x.source, "pasar_sumber": x.source_market,
                                 "aset_terdeteksi": [f"{m}:{s}" for m, s in x.assets], "judul": x.title,
                                 "isi": (x.summary or "")[:600], "data": data_brief(x.data)}
                                for i, x in enumerate(chunk)]}
            try:
                with budget.job("intel"):
                    res = ask_json(load_prompt("importance"), json.dumps(payload, ensure_ascii=False), _Batch)
                got = {o.idx: o for o in res.items}
            except (budget.BudgetExhausted, LLMUnavailable) as e:
                log.warning("Penilaian AI tidak tersedia (%s), memakai aturan kata kunci", type(e).__name__)
                ai_ok = False
        for i, x in enumerate(chunk):
            o = got.get(i)
            kw = keyword_assess(x)
            if o is None:
                out.append(kw)
            else:
                def_scope, def_label = _default_scope(x)
                out.append(Assessment(
                    hash=x.hash,
                    summary_id=(o.ringkasan or x.title)[:300],
                    importance=max(kw.importance, o.importance, key=RANK.__getitem__),
                    direction=o.direction,
                    reason=(o.alasan or o.ringkasan or kw.reason)[:400],
                    scope=o.cakupan or def_scope,
                    impact_label=(o.dampak_teks or def_label)[:120],
                    extra_assets=[s.strip().upper() for s in (o.aset_tambahan or []) if s.strip()][:5],
                ))
    return out
