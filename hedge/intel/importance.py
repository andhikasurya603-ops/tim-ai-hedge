"""Penilaian penting/tidak + ringkasan item intel (AI batch, job `intel`); cadangan aturan kata kunci."""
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

HIGH = re.compile(r"suspen|penghentian sementara|gagal bayar|default|pailit|bangkrut|bankrupt|akuisisi|acquisition|"
                  r"acquire|merger|takeover|delist|penghapusan pencatatan|hack|exploit|dibobol|pembobolan|"
                  r"breach|stolen|dicuri|pkpu|halted|trading halt", re.I)
NEG = re.compile(r"suspen|gagal bayar|default|pailit|bangkrut|bankrupt|delist|hack|exploit|dibobol|pembobolan|"
                 r"breach|stolen|dicuri|pkpu|halted|anjlok|turun|rugi|loss|lawsuit|gugatan", re.I)
POS = re.compile(r"akuisisi|acquisition|merger|takeover|buyback|dividen|dividend|laba naik|rekor|record high|"
                 r"listing|partnership|kemitraan|approved|disetujui", re.I)


FORM4_BIG_USD = 1_000_000  # transaksi orang dalam di pasar (kode P/S) senilai ≥ ini dinilai "tinggi"
RANK = {"rendah": 0, "sedang": 1, "tinggi": 2}


def data_brief(data: dict | None) -> dict | None:
    """Ringkas `data` terstruktur (Form 4, jenis pengumuman BEI, dsb.) untuk AI: kecil dan tanpa nilai None."""
    if not data:
        return None
    out = {k: v for k, v in data.items() if k != "transactions" and v is not None and not isinstance(v, (dict, list))}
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


class Assessment(BaseModel):
    hash: str
    summary_id: str
    importance: Level
    direction: Dir


class _Out(BaseModel):
    idx: int
    ringkasan: str = ""
    importance: Level = "rendah"
    direction: Dir = "netral"


class _Batch(BaseModel):
    items: list[_Out] = Field(default_factory=list)


def keyword_assess(it: IntelItem) -> Assessment:
    text = f"{it.title} {it.summary or ''}"
    level: Level = "tinggi" if HIGH.search(text) else "rendah"
    d_raw = it.data or {}
    if d_raw.get("jenis") == "kepemilikan" and d_raw.get("perubahan_lembar"):
        delta = float(d_raw["perubahan_lembar"])
        pct_diff = abs((d_raw.get("setelah_pct") or 0) - (d_raw.get("sebelum_pct") or 0))
        imp: Level = "tinggi" if (pct_diff >= 1.0 or d_raw.get("direksi_komisaris") or d_raw.get("pengendali")) else "sedang"
        return Assessment(hash=it.hash, summary_id=it.title[:300], importance=imp,
                          direction="positif" if delta > 0 else "negatif")
    buy, sell = _form4_trade(d_raw)
    if max(buy, sell) >= FORM4_BIG_USD:
        return Assessment(hash=it.hash, summary_id=it.title[:300], importance="tinggi",
                          direction="positif" if buy >= sell else "negatif")
    if max(buy, sell) > 0:
        return Assessment(hash=it.hash, summary_id=it.title[:300], importance=level,
                          direction="positif" if buy >= sell else "negatif")
    if NEG.search(text):
        d: Dir = "negatif"
    elif POS.search(text):
        d = "positif"
    else:
        d = "netral"
    return Assessment(hash=it.hash, summary_id=it.title[:300], importance=level, direction=d)


def assess(items: list[IntelItem]) -> list[Assessment]:
    """Satu panggilan AI per ≤ 20 item (job `intel`). Kuota habis / AI mati → aturan kata kunci."""
    out: list[Assessment] = []
    ai_ok = True
    for start in range(0, len(items), BATCH):
        chunk = items[start:start + BATCH]
        got: dict[int, _Out] = {}
        if ai_ok:
            payload = {"item": [{"idx": i, "label": x.kind, "sumber": x.source, "judul": x.title,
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
            if o is None:
                out.append(keyword_assess(x))
            else:
                kw = keyword_assess(x)
                out.append(Assessment(hash=x.hash, summary_id=(o.ringkasan or x.title)[:300],
                                      importance=max(kw.importance, o.importance, key=RANK.__getitem__),
                                      direction=o.direction))
    return out
