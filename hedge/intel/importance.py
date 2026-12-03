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
                                 "isi": (x.summary or "")[:600]} for i, x in enumerate(chunk)]}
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
                                      importance="tinggi" if kw.importance == "tinggi" and o.importance == "rendah"
                                      else o.importance, direction=o.direction))
    return out
