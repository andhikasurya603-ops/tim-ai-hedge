"""Membaca isi PDF/lampiran keterbukaan informasi material BEI & SEC (Backlog #6).

Dibatasi ketat untuk aset pantauan/posisi/rekomendasi/shortlist dan jenis dokumen material
(akuisisi, rights issue/PMHMETD, dividen, RUPS, suspensi, PKPU, buyback, SEC 8-K/13D/13G).
Laporan kepemilikan KSEI dilewati karena sudah diurai terstruktur oleh `hedge/intel/ksei.py`.
"""
from __future__ import annotations

import json
import logging
import os
import re

import httpx
from pydantic import BaseModel

from hedge.agents import budget, roles
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.intel import ksei

log = logging.getLogger(__name__)

MAX_PER_RUN = 5
MAX_TEXT_CHARS = 12_000
MATERIAL_RE = re.compile(
    r"\b(akuisisi|divestasi|rights?\s*issue|pmhmetd|hmtd|dividen|rups|merger|penggabungan|"
    r"tender\s*offer|penawaran\s*tender|suspensi|gagal\s*bayar|pkpu|pailit|buyback|"
    r"pembelian\s*kembali|obligasi|sukuk|8-k|13d|13g|material)\b",
    re.IGNORECASE,
)


class _SummaryOut(BaseModel):
    ringkasan: str


def is_material(it) -> bool:
    if it.kind != "fakta_resmi" or not it.source_url:
        return False
    if (it.data or {}).get("jenis") == "kepemilikan":
        return False  # sudah diurai ksei.py
    if it.source not in ("bei", "sec"):
        return False
    return bool(MATERIAL_RE.search(it.title or ""))


def _fetch_text(it) -> str:
    url = it.source_url or ""
    if it.source == "bei" and url.lower().endswith(".pdf"):
        return ksei._pdf_text(url)[:MAX_TEXT_CHARS]
    if it.source == "sec":
        ua = os.environ.get("SEC_USER_AGENT", "").strip()
        if "@" not in ua:
            return ""
        with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": ua}) as c:
            r = c.get(url)
            r.raise_for_status()
            raw = r.text
        from selectolax.lexbor import LexborHTMLParser

        txt = LexborHTMLParser(raw).body.text(separator="\n") if "<" in raw else raw
        txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
        return txt[:MAX_TEXT_CHARS]
    return ""


def _summarize_ai(it, text: str) -> str:
    payload = {"sumber": it.source, "judul": it.title, "teks_dokumen": text[:MAX_TEXT_CHARS]}
    with budget.job("intel"):
        res = ask_json(roles.load_prompt("disclosure_pdf"),
                       json.dumps(payload, ensure_ascii=False, default=str), _SummaryOut)
    return res.ringkasan.strip()[:400]


def enrich(items: list, tracked: set[tuple[str, str]]) -> int:
    """Unduh & ringkas dokumen keterbukaan material untuk aset `tracked` ke `it.summary` (maks MAX_PER_RUN)."""
    if not tracked:
        return 0
    done = 0
    for it in items:
        if done >= MAX_PER_RUN:
            break
        if not is_material(it):
            continue
        if not any(tuple(k) in tracked for k in (it.assets or [])):
            continue
        try:
            text = _fetch_text(it)
            if not text or len(text.strip()) < 40:
                continue
            summary = _summarize_ai(it, text)
            if summary:
                it.summary = summary
                done += 1
        except (budget.BudgetExhausted, LLMUnavailable) as e:
            log.info("Ringkas PDF keterbukaan berhenti: %s", type(e).__name__)
            break
        except Exception as e:  # noqa: BLE001
            log.info("Baca isi keterbukaan gagal: %s", type(e).__name__)
    return done
