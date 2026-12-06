"""Penjaga tesis: tesis hidup per aset + syarat gugur yang dicek mesin.

AI menulis cerita, katalis, risiko, dan syarat gugur. Level harga untuk syarat gugur selalu diambil kode
dari rekomendasi (`level_from`), tidak pernah dari angka AI.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hedge.agents import budget
from hedge.agents.llm import ask_json
from hedge.intel.importance import data_brief
from hedge.agents.roles import load_prompt
from hedge.data import prices
from hedge.models import Asset
from hedge.store import db

log = logging.getLogger(__name__)

RuleKind = Literal["laba_turun_2q", "unlock_besar", "intel_negatif_resmi", "harga_tutup_di_bawah", "lainnya"]
LevelName = Literal["sl", "entry_low", "entry_high", "tp1"]
UNLOCK_WINDOW_DAYS = 14
DEFAULT_UNLOCK_PCT = 2.0
RULE_NAME = {
    "laba_turun_2q": "laba turun 2 kuartal berturut-turut", "unlock_besar": "unlock token besar",
    "intel_negatif_resmi": "kabar resmi negatif", "harga_tutup_di_bawah": "harga tutup di bawah level",
    "lainnya": "lainnya",
}


class RuleParams(BaseModel):
    """Parameter syarat gugur. Field tak dikenal (mis. angka harga dari AI) dibuang."""
    model_config = ConfigDict(extra="ignore")
    level_from: LevelName | None = None
    pct_circ_min: float | None = Field(None, ge=0, le=100)


class Rule(BaseModel):
    kind: RuleKind
    description: str = ""
    params: RuleParams = Field(default_factory=RuleParams)


class Thesis(BaseModel):
    story: str
    catalysts: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    invalidation: list[Rule] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)


class ThesisInputs(BaseModel):
    tech: dict | None = None
    fund: dict | None = None
    tokenomics: dict | None = None
    intel: list[dict] = Field(default_factory=list)  # {judul, ringkasan, label, url, tanggal}
    catalysts: list[dict] = Field(default_factory=list)  # {tanggal, jenis, judul, url}


@dataclass
class Trigger:
    market: str
    symbol: str
    kind: str
    description: str
    detail: str


def _rule_dump(r: Rule) -> dict:
    return {"kind": r.kind, "description": r.description, "params": r.params.model_dump(exclude_none=True)}


IMPORTANCE_RANK = {"tinggi": 2, "sedang": 1, "rendah": 0}


def top_intel(items: list, n: int | None = None) -> list:
    """Urutkan intel: penting dulu, fakta/berita sebelum rumor, kredibilitas, terbaru — lalu buang duplikat mirip."""
    from hedge.intel.normalize import dedup_items

    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    ranked = sorted(items, key=lambda it: (IMPORTANCE_RANK.get(it.importance or "", 0), it.kind != "rumor",
                                           it.credibility or 0.0, it.published_at or it.fetched_at or epoch),
                    reverse=True)
    deduped = dedup_items(ranked)
    return deduped[:n] if n is not None else deduped


def intel_brief(items: list, n: int = 25) -> list[dict]:
    out = []
    for it in top_intel(items, n):
        when = it.published_at or it.fetched_at
        out.append({"judul": it.title, "ringkasan": (it.summary or "")[:300], "label": it.kind,
                    "kredibilitas": it.credibility, "penting": it.importance, "arah": it.direction,
                    "url": it.source_url, "tanggal": when.date().isoformat() if when else None,
                    "data": data_brief(it.data)})
    return out


def catalyst_brief(rows: list[dict]) -> list[dict]:
    return [{"tanggal": str(c["date"]), "jenis": c["kind"], "judul": c["title"], "url": c.get("source_url"),
             "data": c.get("data")} for c in rows]


def inputs_for(market: str, symbol: str, **extra: Any) -> ThesisInputs:
    """Kumpulkan intel 7 hari & katalis 30 hari dari DB untuk satu aset."""
    today = datetime.now(timezone.utc).date()
    cats = db.catalysts_between(today, today + timedelta(days=30), keys={(market, symbol)})
    return ThesisInputs(intel=intel_brief(db.intel_for(market, symbol, days=7)), catalysts=catalyst_brief(cats),
                        **extra)


def save_thesis(market: str, symbol: str, t: Thesis, inputs: ThesisInputs, *, reason: str | None = None,
                prev: dict | None = None) -> Thesis:
    """Validasi URL sumber dari kode, jaga aturan rumor, dan simpan tesis ke DB."""
    if prev is None:
        prev = db.get_thesis(market, symbol)
    known = [x.get("url") for x in inputs.intel + inputs.catalysts if x.get("url")]
    t.sources = list(dict.fromkeys(known))  # sumber = URL input saja; URL karangan AI dibuang
    if not any(x.get("label") and x["label"] != "rumor" for x in inputs.intel) and not (inputs.tech or inputs.fund):
        t.risks = list(dict.fromkeys(t.risks + ["Tesis belum didukung fakta resmi atau analisis; jangan jadikan "
                                               "rumor satu-satunya alasan."]))
    body = t.model_dump(exclude={"invalidation"})
    db.save_thesis(market, symbol, body, [_rule_dump(r) for r in t.invalidation],
                   reason or ("tesis awal" if not prev else "pembaruan"), t.sources)
    return t


ThesisOut = Thesis


def update_thesis(market: str, symbol: str, inputs: ThesisInputs, *, job: str, reason: str | None = None) -> Thesis:
    """Buat/perbarui tesis (anggaran `job`). Raise BudgetExhausted/LLMUnavailable ke pemanggil."""
    prev = db.get_thesis(market, symbol)
    payload = {"pasar": market, "simbol": symbol, "masukan": inputs.model_dump(),
               "tesis_sebelumnya": prev["body"] if prev else None}
    with budget.job(job):
        t = ask_json(load_prompt("thesis"), json.dumps(payload, ensure_ascii=False, default=str), Thesis)
    return save_thesis(market, symbol, t, inputs, reason=reason, prev=prev)


# ---------- syarat gugur ----------

CLOSE_HISTORY_DAYS = 120  # fetch_daily butuh ≥ 60 baris (MIN_ROWS)
SESSION_CLOSE = {"IDX": ("Asia/Jakarta", 16, 15), "US": ("America/New_York", 16, 0)}


def last_closed(df, market: str, now: datetime) -> float | None:
    """Harga tutup candle harian terakhir yang SUDAH selesai (candle hari ini yang masih berjalan dibuang)."""
    from zoneinfo import ZoneInfo

    if df is None or df.empty:
        return None
    if market == "CRYPTO":
        today, closed = now.astimezone(timezone.utc).date(), False  # candle harian crypto = hari UTC
    else:
        tz, h, m = SESSION_CLOSE[market]
        local = now.astimezone(ZoneInfo(tz))
        today, closed = local.date(), (local.hour, local.minute) >= (h, m)
    last = df.index[-1]
    last_day = last.date() if hasattr(last, "date") else last
    rows = df["close"]
    if last_day >= today and not closed:
        rows = rows.iloc[:-1]
    return float(rows.iloc[-1]) if len(rows) else None


def _eval_close_below(market: str, symbol: str, params: RuleParams, ctx: dict) -> tuple[bool, str]:
    rec = ctx.get("rec")
    level_name = params.level_from or "sl"
    level = (rec or {}).get(level_name)
    if not rec or level is None:
        return False, ""
    df = prices.fetch_daily(Asset(symbol, market, rec.get("tier") or "L1"), days=CLOSE_HISTORY_DAYS)
    close = last_closed(df, market, ctx["now"])
    if close is None:
        return False, ""
    return close < float(level), f"harga tutup terakhir di bawah level {level_name} rekomendasi"


def _position_levels(p: dict) -> dict:
    """Level pengganti untuk posisi milikmu yang tidak punya rekomendasi terbuka."""
    entry = p.get("entry_price")
    return {"tier": p.get("tier"), "sl": p.get("stop_current"), "entry_low": entry, "entry_high": entry}


def _eval_unlock(market: str, symbol: str, params: RuleParams, ctx: dict) -> tuple[bool, str]:
    from hedge.report.format import _trim, fmt_day, fmt_num

    today: date = ctx["now"].date()
    lim = params.pct_circ_min if params.pct_circ_min is not None else DEFAULT_UNLOCK_PCT
    for c in db.catalysts_between(today, today + timedelta(days=UNLOCK_WINDOW_DAYS), keys={(market, symbol)}):
        pct = (c.get("data") or {}).get("pct_circ")
        if c.get("kind") == "unlock" and pct is not None and float(pct) >= lim:
            return True, f"unlock {_trim(fmt_num(float(pct), 2))}% suplai beredar pada {fmt_day(str(c['date']))}"
    return False, ""


def _eval_intel_negatif(market: str, symbol: str, params: RuleParams, ctx: dict) -> tuple[bool, str]:
    for it in db.intel_for(market, symbol, days=2):
        if it.kind == "fakta_resmi" and it.direction == "negatif" and it.importance in ("sedang", "tinggi"):
            return True, f"{it.title} ({it.source_url})"
    return False, ""


def _eval_laba_turun(market: str, symbol: str, params: RuleParams, ctx: dict) -> tuple[bool, str]:
    if market not in ("IDX", "US"):
        return False, ""
    import yfinance as yf

    try:
        inc = yf.Ticker(f"{symbol}.JK" if market == "IDX" else symbol).quarterly_income_stmt
        row = inc.loc["Net Income"].dropna()
    except Exception:  # noqa: BLE001
        return False, ""
    if len(row) < 3:
        return False, ""
    q0, q1, q2 = (float(x) for x in row.iloc[:3])  # terbaru dulu
    return (q0 < q1 < q2), "laba bersih turun dua kuartal berturut-turut"


EVALUATORS: dict[str, Callable[[str, str, RuleParams, dict], tuple[bool, str]]] = {
    "harga_tutup_di_bawah": _eval_close_below,
    "unlock_besar": _eval_unlock,
    "intel_negatif_resmi": _eval_intel_negatif,
    "laba_turun_2q": _eval_laba_turun,
}


RULE_STATE_KEY = "thesis_rule_state"


def _rule_key(market: str, symbol: str, rule: "Rule") -> str:
    import json

    return f"{market}|{symbol}|{rule.kind}|{json.dumps(rule.params.model_dump(exclude_none=True), sort_keys=True)}"


def check_invalidations(now: datetime, send: Callable[[str], Any] | None = None) -> list[Trigger]:
    """Evaluasi syarat gugur untuk aset dengan rekomendasi/posisi terbuka.

    Tiap syarat memberi alert sekali selama kondisinya terpenuhi (tidak terulang saat tesis ditulis ulang
    dengan syarat yang sama), dan siap memberi alert lagi setelah kondisinya kembali tidak terpenuhi.
    Alert yang gagal terkirim dicoba lagi di job berikutnya.
    """
    from hedge.notify import telegram
    from hedge.report.format import esc

    send = send or telegram.send
    recs = {(r["market"], r["symbol"]): r for r in db.open_recommendations()}
    for p in db.user_positions():
        recs.setdefault((p["market"], p["symbol"]), _position_levels(p))
    keys = set(recs)
    raw_state = db.get_setting(RULE_STATE_KEY)
    state = {k: v for k, v in (raw_state if isinstance(raw_state, dict) else {}).items()
             if tuple(k.split("|", 2)[:2]) in keys}  # aset yang sudah tidak dipantau: lupakan
    out: list[Trigger] = []
    errors = 0
    for market, symbol in sorted(keys):
        t = db.get_thesis(market, symbol)
        if not t:
            continue
        for raw in t.get("invalidation") or []:
            try:
                rule = Rule(**raw)
            except ValueError:
                continue
            if rule.kind == "lainnya":  # hanya ditampilkan, tidak pernah dievaluasi mesin
                continue
            fn = EVALUATORS.get(rule.kind)
            if fn is None:
                continue
            rk = _rule_key(market, symbol, rule)
            try:
                hit, detail = fn(market, symbol, rule.params, {"rec": recs.get((market, symbol)), "now": now})
            except Exception:  # noqa: BLE001
                errors += 1
                continue
            if not hit:
                state.pop(rk, None)  # kondisi pulih: siap memberi alert lagi
                continue
            if rk in state:
                continue
            try:
                send(f"⚠️ Tesis <b>{esc(symbol)}</b> gugur: {esc(rule.description or RULE_NAME[rule.kind])}"
                     f" ({esc(detail)}). Tinjau ulang posisimu; ketik /tesis {esc(symbol)} untuk detail.")
            except Exception as e:  # noqa: BLE001
                log.warning("Kirim alert tesis gagal: %s", type(e).__name__)
                continue  # tidak ditandai: dicoba lagi di job berikutnya
            state[rk] = now.isoformat()
            out.append(Trigger(market, symbol, rule.kind, rule.description, detail))
            db.log_thesis_trigger(market, symbol, t["version"], t.get("body") or {}, f"gugur:{rule.kind}", detail)
    if errors:
        log.warning("%d syarat gugur gagal dicek", errors)
    if state != raw_state:
        db.set_setting(RULE_STATE_KEY, state)
    return out
