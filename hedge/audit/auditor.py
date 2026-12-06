"""Auditor mingguan: membaca kekalahan minggu ini dan mengusulkan perubahan aturan.

Satu panggilan AI (anggaran job `evening`). Usulan AI hanya boleh menyentuh parameter di `rules.TUNABLE` dan
harus di dalam batasnya. Usulan yang sah di-backtest; hanya yang lebih baik dari aturan sekarang yang disimpan
(`menunggu`) dan dikirim ke Telegram dengan tombol Setuju/Tolak. Aturan baru hanya lahir lewat tombol Setuju
(fungsi Postgres `decide_proposal`).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import BaseModel, Field

from hedge import rules as rules_mod
from hedge.agents import budget
from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.agents.roles import load_prompt
from hedge.audit import track_record
from hedge.audit.attribution import agent_stats, rec_r
from hedge.audit.discipline import discipline_report
from hedge.backtest.engine import BacktestResult, compare_results, run_backtest
from hedge.backtest.report import LIMITATION, format_comparison
from hedge.notify import telegram
from hedge.report.format import esc, fmt_num
from hedge.store import db

log = logging.getLogger(__name__)

MIN_CLOSED = 5
WEEK = timedelta(days=7)
PROPOSAL_TTL = timedelta(days=7)
MARKETS = ["IDX", "US", "CRYPTO"]
# Gaya harian butuh candle per jam; di candle harian TP tidak mungkin tercapai, jadi tidak ikut backtest.
EXCLUDED_STYLES = frozenset({"harian"})
# Parameter yang tidak tersentuh backtest (cek kesehatan, anomali on-chain, kredibilitas rumor, SL harian):
# usulannya tidak akan pernah lolos gerbang, jadi tidak dikirim sebagai tombol — hanya dicatat sebagai temuan.
UNTESTABLE_PREFIXES = ("HEALTH.", "ANOMALY.", "CREDIBILITY_WEIGHTS.", "SL_ATR_MULT.harian")
BACKTESTABLE = tuple(k for k in rules_mod.TUNABLE if not k.startswith(UNTESTABLE_PREFIXES))


@dataclass(frozen=True)
class RuleProposal:
    param: str
    current: float
    proposed: float
    rationale: str


@dataclass
class AuditResult:
    findings: list[str] = field(default_factory=list)
    proposals: list[RuleProposal] = field(default_factory=list)
    rules_version: int | None = None
    backtest: BacktestResult | None = None  # backtest aturan sekarang, dipakai ulang oleh submit_proposals


class _ProposalOut(BaseModel):
    param: str
    proposed: float
    rationale: str = ""


class AuditorOut(BaseModel):
    findings: list[str] = Field(default_factory=list)
    proposals: list[_ProposalOut] = Field(default_factory=list)


_FRAMES: dict = {}


def _backtest(r: rules_mod.Rules) -> BacktestResult:
    """Backtest standar (18 bulan, sampel 150) dengan data yang dipakai bersama dalam satu proses."""
    return run_backtest(r, MARKETS, frames_memo=_FRAMES, exclude_styles=EXCLUDED_STYLES)


def _merged(r: rules_mod.Rules) -> dict:
    """Params lengkap (kunci yang tidak ada di baris DB diisi default)."""
    return {g: r._group(g) for g in rules_mod.default_params()}


def _current_value(params: dict, key: str) -> float:
    group, name = key.split(".", 1)
    return params[group][name]


def _diff(old: dict, new: dict) -> dict[str, float]:
    """Kunci tunable yang nilainya berubah (termasuk seluruh bobot yang ikut dinormalkan)."""
    out = {}
    for key in rules_mod.TUNABLE:
        a, b = _current_value(old, key), _current_value(new, key)
        if abs(float(a) - float(b)) > 1e-12:
            out[key] = b
    return out


def _losses(recs: list[dict], events: dict, opinions: dict) -> list[dict]:
    out = []
    for rec in recs:
        r = rec_r(rec, events.get(rec["id"], []))
        if r is None or r >= 0:
            continue
        out.append({"pasar": rec["market"], "simbol": rec["symbol"], "lapis": rec["tier"], "gaya": rec["style"],
                    "status": rec["status"], "r": round(r, 2), "versi_aturan": rec.get("rule_version"),
                    "pendapat_agent": [{"agent": o.agent, "sikap": o.stance, "skor": o.score, "catatan": o.notes}
                                       for o in opinions.get(rec["id"], [])]})
    return out


def audit_week(now: datetime, *, current_result: BacktestResult | None = None) -> AuditResult:
    """Temuan dan usulan Auditor untuk 7 hari sampai `now`. Kurang dari 5 rekomendasi selesai → tanpa AI."""
    since = now - WEEK
    recs = [r for r in db.finished_recs(since) if (r.get("origin") or "morning") == "morning"]
    events = db.rec_events([r["id"] for r in recs])
    closed = [r for r in recs if rec_r(r, events.get(r["id"], [])) is not None]
    if len(closed) < MIN_CLOSED:
        return AuditResult([f"Baru {len(closed)} rekomendasi selesai minggu ini (minimal {MIN_CLOSED}); "
                            "Auditor belum mengusulkan perubahan aturan."])
    total = track_record.evidence_n()
    if total < track_record.MIN_EVIDENCE:
        return AuditResult([f"Rekam jejak baru {total} rekomendasi selesai sejak awal (minimal "
                            f"{track_record.MIN_EVIDENCE}); aturan belum diubah supaya tidak menyetel diri "
                            "mengikuti kebetulan."])
    current = rules_mod.load_rules()
    params = _merged(current)
    opinions = db.opinions_for([r["id"] for r in closed])
    if current_result is None:
        current_result = _backtest(current)
    opt_cand = None
    if _FRAMES and current_result.n_trades > 0:
        try:
            from hedge.backtest.optimizer import suggest_best_proposal

            opt_cand = suggest_best_proposal(current, current_result, markets=MARKETS, frames_memo=_FRAMES,
                                             exclude_styles=EXCLUDED_STYLES, n_trials=10)
        except Exception as e:  # noqa: BLE001
            log.debug("Optuna optimizer gagal: %s", type(e).__name__)
    disc = discipline_report(since, now=now)
    payload = {
        "kekalahan": _losses(closed, events, opinions),
        "jumlah_selesai": len(closed),
        "rapor_agent": [vars(s) for s in agent_stats(closed, events, opinions)],
        "disiplin": vars(disc),
        "backtest_aturan_sekarang": current_result.summary(),
        "aturan_sekarang": params,
        "batas_parameter": {k: [float(lo), float(hi)] for k, (lo, hi) in rules_mod.TUNABLE.items()
                            if k in BACKTESTABLE},
        **({"kandidat_optuna": opt_cand} if opt_cand else {}),
    }
    try:
        with budget.job("evening"):
            out = ask_json(load_prompt("auditor"), json.dumps(payload, ensure_ascii=False, default=str), AuditorOut)
    except (budget.BudgetExhausted, LLMUnavailable) as e:
        log.warning("Auditor AI tidak tersedia: %s", type(e).__name__)
        return AuditResult(["Auditor AI tidak tersedia minggu ini; tidak ada usulan aturan."],
                           rules_version=current.version)
    proposals = []
    findings = list(out.findings)
    for p in out.proposals:
        try:
            rules_mod.apply_diff(params, {p.param: p.proposed})
        except ValueError as e:
            log.info("Usulan Auditor ditolak: %s", e)
            continue
        cur = _current_value(params, p.param)
        if abs(float(cur) - float(p.proposed)) <= 1e-12:
            continue  # sama dengan aturan sekarang
        if p.param not in BACKTESTABLE:
            findings.append(f"Usulan {param_label(p.param)} ({p.param}): {_num(cur)} → {_num(p.proposed)} tidak bisa diuji backtest, "
                            f"jadi tidak dikirim sebagai tombol. Alasan Auditor: {p.rationale}")
            continue
        proposals.append(RuleProposal(p.param, cur, p.proposed, p.rationale))
    return AuditResult(findings, proposals, rules_version=current.version, backtest=current_result)


def _keyboard(pid: str) -> dict:
    return {"inline_keyboard": [[{"text": "Setuju", "callback_data": f"rp:{pid}:ok"},
                                 {"text": "Tolak", "callback_data": f"rp:{pid}:no"}]]}


def _num(x: float) -> str:
    return fmt_num(x, 0 if float(x).is_integer() else 2)


PARAM_LABEL: dict[str, str] = {
    "SL_ATR_MULT.harian": "Pengali SL ATR (harian)",
    "SL_ATR_MULT.swing": "Pengali SL ATR (swing)",
    "SL_ATR_MULT.investasi": "Pengali SL ATR (investasi)",
    "MIN_RR.default": "Rasio untung:rugi minimal",
    "MIN_RR.MICIN": "Rasio untung:rugi minimal (micin)",
    "SCANNER_WEIGHTS.trend": "Bobot pemindai: tren",
    "SCANNER_WEIGHTS.momentum": "Bobot pemindai: momentum",
    "SCANNER_WEIGHTS.volume": "Bobot pemindai: volume",
    "SCANNER_WEIGHTS.breakout": "Bobot pemindai: breakout",
    "HEALTH.top10_max": "Batas konsentrasi 10 holder teratas",
    "ANOMALY.repeat_buys": "Minimal pembelian berulang on-chain",
    "CREDIBILITY_WEIGHTS.source_rep": "Bobot kredibilitas rumor: reputasi sumber",
    "CREDIBILITY_WEIGHTS.independent_sources": "Bobot kredibilitas rumor: sumber independen",
    "CREDIBILITY_WEIGHTS.market_confirms": "Bobot kredibilitas rumor: konfirmasi harga",
    "CREDIBILITY_WEIGHTS.official_followup": "Bobot kredibilitas rumor: tindak lanjut resmi",
}


def param_label(key: str) -> str:
    return PARAM_LABEL.get(key, key)


def _message(p: RuleProposal, diff: dict[str, float], comparison) -> str:
    lines = ["🛠 <b>Usulan perubahan aturan dari Auditor</b>",
             f"{esc(param_label(p.param))}: {_num(p.current)} → {_num(diff.get(p.param, p.proposed))}"]
    extra = [k for k in diff if k != p.param]
    if extra:
        lines.append("Ikut dinormalkan: " + ", ".join(f"{esc(param_label(k))} = {_num(diff[k])}" for k in extra))
    if p.rationale:
        lines.append(f"Alasan: {esc(p.rationale)}")
    lines.append(format_comparison(comparison))
    lines.append("Usulan berlaku 7 hari. Rekomendasi yang masih terbuka tetap memakai aturannya sendiri.")
    text = "\n".join(lines)
    return text if LIMITATION in text else text + "\n" + LIMITATION


def submit_proposals(result: AuditResult, *, now: datetime,
                     current_result: BacktestResult | None = None) -> list[str]:
    """Backtest tiap usulan; yang lebih baik disimpan `menunggu` dan dikirim dengan tombol. Kembalikan id-nya."""
    if not result.proposals:
        return []
    db.expire_proposals(before=now - PROPOSAL_TTL)
    current = rules_mod.load_rules()
    params = _merged(current)
    if current_result is None:
        current_result = result.backtest or _backtest(current)
    ids = []
    for p in result.proposals:
        new_params = rules_mod.apply_diff(params, {p.param: p.proposed})
        proposed = rules_mod.Rules(version=current.version + 1, params=new_params)
        comparison = compare_results(current_result, _backtest(proposed))
        if not comparison.better:
            log.info("Usulan %s tidak lolos backtest: %s", p.param, comparison.details["alasan_tolak"])
            continue
        diff = _diff(params, new_params)
        pid = db.insert_proposal(diff, p.rationale or p.param, comparison.details, base_version=current.version)
        telegram.send(_message(p, diff, comparison), reply_markup=_keyboard(pid))
        ids.append(pid)
    return ids
