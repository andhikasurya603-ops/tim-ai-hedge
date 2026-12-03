"""Job intel (tiap 30 menit): kumpulkan → cocokkan → klaster cerita → nilai → simpan → alert.

  python -m hedge.pipeline.intel [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from hedge import config, runlog
from hedge.data import prices
from hedge.intel import credibility as cred
from hedge.intel import importance, news, official
from hedge.intel.normalize import IntelItem, assign_stories, match_symbols
from hedge.intel.sources import priors
from hedge.models import Asset
from hedge.notify import telegram
from hedge.report.format import esc, fmt_num
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
CURSOR_OVERLAP = timedelta(hours=6)
FIRST_RUN = timedelta(hours=24)
EMERGENCY_RUMOR_MIN = 0.6
INTEL_RUMOR_MIN = 0.7
INTEL_ALERTS_PER_DAY = 10
MAX_PRICE_CHECKS = 20
DEDUP_KEEP = timedelta(days=7)
MANAGERS_13F = Path(__file__).resolve().parents[2] / "data" / "sec_13f_managers.csv"
KIND_LABEL = {"fakta_resmi": "Fakta resmi", "berita": "Berita", "onchain": "On-chain"}


@dataclass
class IntelRunResult:
    new: int = 0
    alerts: int = 0
    failures: list[str] = field(default_factory=list)
    by_source: dict[str, int] = field(default_factory=dict)  # item baru per sumber (uji asap)


def _safe(fn, default, label: str, failures: list[str]):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", label, e)
        failures.append(f"{label}: {type(e).__name__}")
        return default


def _label(it: IntelItem) -> str:
    if it.kind == "rumor":
        return f"Rumor {fmt_num(it.credibility or 0, 2)}"
    return KIND_LABEL.get(it.kind, it.kind)


def format_alert(it: IntelItem, symbols: list[str], summary: str, emergency: bool) -> str:
    icon = "🚨" if emergency else "🔎"
    head = f"{icon} [{_label(it)}] <b>{esc(', '.join(symbols))}</b>" if symbols else f"{icon} [{_label(it)}]"
    parts = [head, esc(it.title)]
    if summary and summary.strip() != it.title.strip():
        parts.append(esc(summary))
    parts.append(f'<a href="{esc(it.source_url)}">{esc(it.source)}</a>')
    return " — ".join(parts)


def _pruned(m: dict | None, now: datetime) -> dict:
    out = {}
    for k, v in (m or {}).items():
        try:
            if now - datetime.fromisoformat(v) < DEDUP_KEEP:
                out[k] = v
        except (TypeError, ValueError):
            continue
    return out


def _focus_us(open_keys: set, held: set, thesis: set) -> set[str]:
    short = set()
    try:
        short = {s for m, s in (db.get_setting("shortlist_today") or []) if m == "US"}
    except Exception:  # noqa: BLE001
        pass
    return {s for m, s in (open_keys | held | thesis) if m == "US"} | short


def run_intel(now: datetime, *, dry_run: bool = False) -> IntelRunResult:
    if not dry_run:
        return _run_intel(now, dry_run=False)
    saved = official.STATE
    official.STATE = official.ReadOnlyState(saved)  # kolektor tidak boleh memajukan kursor/snapshot saat dry run
    try:
        return _run_intel(now, dry_run=True)
    finally:
        official.STATE = saved


def _run_intel(now: datetime, *, dry_run: bool) -> IntelRunResult:
    res = IntelRunResult()
    f = res.failures

    cursor_raw = _safe(lambda: db.get_setting("intel_cursor"), None, "Kursor intel", f)
    cursor = datetime.fromisoformat(cursor_raw) if cursor_raw else now - FIRST_RUN
    since = cursor - CURSOR_OVERLAP

    assets: dict[str, list[Asset]] = {m: _safe(lambda m=m: db.load_assets(m), [], f"Daftar aset {m}", f)
                                      for m in config.MARKETS}
    universe = {m: {a.symbol: a.name for a in lst} for m, lst in assets.items()}
    by_key = {a.key: a for lst in assets.values() for a in lst}
    open_keys = _safe(db.open_keys, set(), "Rekomendasi terbuka", f)
    held = _safe(db.user_position_keys, set(), "Posisi user", f)
    thesis_keys = _safe(db.thesis_keys, set(), "Daftar tesis", f)
    watched = open_keys | held

    # 1. kumpulkan
    items: list[IntelItem] = []
    warnings: list[str] = []
    items += _safe(lambda: official.collect_idx(now), [], "BEI", f)
    items += _safe(lambda: official.sec_filings(_focus_us(open_keys, held, thesis_keys), since,
                                                universe=set(universe.get("US", {})), now=now), [], "SEC", f)
    local = now.astimezone(WIB)
    if local.month in (2, 5, 8, 11) and local.hour == 6 and local.minute < 30:  # 13F: sekali sehari di bulan lapor
        items += _safe(lambda: official.sec_13f(MANAGERS_13F, since), [], "SEC 13F", f)
    items += _safe(lambda: official.exchange_announcements(since, now=now), [], "Pengumuman exchange", f)
    items += _safe(lambda: news.fetch_news(since, warnings=warnings), [], "Berita", f)
    for w in warnings:
        log.info("%s", w)

    # 2. buang yang sudah ada, cocokkan simbol, klaster cerita
    uniq: dict[str, IntelItem] = {}
    for it in items:
        uniq.setdefault(it.hash, it)
    have = _safe(lambda: db.existing_hashes(list(uniq)), set(), "Cek duplikat", f) if uniq else set()
    fresh = [it for h, it in uniq.items() if h not in have]
    for it in fresh:
        if not it.assets:
            it.assets = match_symbols(it, universe)
    recent = _safe(lambda: db.recent_intel(48), [], "Intel 48 jam", f) if fresh else []
    changed = assign_stories(fresh, recent)

    # 3. nilai kepentingan (AI hanya untuk item yang menyangkut aset) + kredibilitas rumor
    relevant = [it for it in fresh if it.assets]
    assessed = {a.hash: a for a in _safe(lambda: importance.assess(relevant), [], "Penilaian AI", f)}
    for it in fresh:
        a = assessed.get(it.hash) or importance.keyword_assess(it)
        it.importance, it.direction = a.importance, a.direction
        if a.summary_id and a.summary_id != it.title and not it.summary:
            it.summary = a.summary_id
    if any(it.kind == "rumor" for it in fresh):
        if not dry_run:
            _safe(lambda: db.seed_reputation(priors()), None, "Reputasi sumber", f)
        reps = _safe(db.source_reputation, {}, "Reputasi sumber", f)
        official_stories = {i.story_id for i in list(recent) + fresh if i.kind == "fakta_resmi" and i.story_id}
        checks = 0
        for it in fresh:
            if it.kind != "rumor":
                continue
            r = reps.get(it.source) or {"prior": priors().get(it.source, 0.3), "hits": 0, "misses": 0}
            confirms = False
            for key in it.assets[:1]:
                asset = by_key.get(key)
                if asset and checks < MAX_PRICE_CHECKS:
                    checks += 1
                    confirms = cred.market_confirms(prices.fetch_daily(asset, days=60), it.direction)
            it.credibility = cred.credibility(cred.source_rep(r["prior"], r["hits"], r["misses"]),
                                              it.independent_sources, confirms, it.story_id in official_stories)

    # 4. simpan
    if dry_run:
        new = fresh
    else:
        new = _safe(lambda: db.upsert_intel(fresh), [], "Simpan intel", f) if fresh else []
        if changed:
            _safe(lambda: db.update_stories(changed), None, "Perbarui klaster", f)
    res.new = len(new)
    for it in new:
        res.by_source[it.source] = res.by_source.get(it.source, 0) + 1

    # 5. alert
    alerted_keys = _pruned(_safe(lambda: db.get_setting("intel_alerted_keys"), {}, "Dedup alert", f), now)
    alerted_stories = _pruned(_safe(lambda: db.get_setting("intel_alerted_stories"), {}, "Dedup alert", f), now)
    today = local.strftime("%Y-%m-%d")
    cnt = _safe(lambda: db.get_setting("intel_alert_count"), None, "Hitungan alert", f) or {}
    daily = int(cnt.get("n", 0)) if cnt.get("date") == today else 0
    to_mark: list[str] = []
    messages: list[str] = []
    for it in new:
        hit = [k for k in it.assets if k in watched]
        official_or_news = it.kind in ("fakta_resmi", "berita")
        rumor_ok = it.kind == "rumor" and (it.credibility or 0) >= EMERGENCY_RUMOR_MIN
        if it.importance == "tinggi" and hit and (official_or_news or rumor_ok):
            keys = [f"{it.story_id}|{m}|{s}" for m, s in hit]
            fresh_keys = [k for k in keys if k not in alerted_keys]
            if fresh_keys:
                for k in fresh_keys:
                    alerted_keys[k] = now.isoformat()
                syms = [s for (m, s), k in zip(hit, keys) if k in fresh_keys]
                messages.append(format_alert(it, syms, it.summary, emergency=True))
                if it.id:
                    to_mark.append(it.id)
            continue
        if (it.kind == "rumor" and (it.credibility or 0) >= INTEL_RUMOR_MIN and it.assets
                and it.story_id not in alerted_stories and daily < INTEL_ALERTS_PER_DAY):
            alerted_stories[it.story_id] = now.isoformat()
            daily += 1
            messages.append(format_alert(it, [s for _, s in it.assets], it.summary, emergency=False))
            if it.id:
                to_mark.append(it.id)
    res.alerts = len(messages)

    # 6. pemicu kilat (Fase 3) — dimatikan lewat settings.flash_enabled sampai Fase 3 selesai
    if not dry_run and _safe(lambda: db.get_setting("flash_enabled"), False, "Flag kilat", f) is True:
        for it in new:
            if it.kind == "fakta_resmi" and it.importance == "tinggi" and it.direction == "positif":
                for key in it.assets:
                    if key in by_key:
                        _safe(lambda k=key, t=it.title: _flash(k, t), None, f"Kilat {key[1]}", f)

    # 7. tesis: perbarui yang mendapat intel penting, lalu cek syarat gugur
    if not dry_run:
        touched: dict[tuple[str, str], list[IntelItem]] = {}
        for it in new:
            if it.importance in ("sedang", "tinggi"):
                for key in it.assets:
                    if key in thesis_keys:
                        touched.setdefault(key, []).append(it)
        _safe(lambda: _thesis_work(touched, now), None, "Tesis", f)

    if dry_run:
        for m in messages:
            print(m)
        return res
    for m in messages:
        _safe(lambda m=m: telegram.send(m), None, "Kirim alert", f)
    if to_mark:
        _safe(lambda: db.mark_alerted(to_mark), None, "Tandai alert", f)
    _safe(lambda: db.set_setting("intel_alerted_keys", alerted_keys), None, "Dedup alert", f)
    _safe(lambda: db.set_setting("intel_alerted_stories", alerted_stories), None, "Dedup alert", f)
    _safe(lambda: db.set_setting("intel_alert_count", {"date": today, "n": daily}), None, "Hitungan alert", f)
    _safe(lambda: db.set_setting("intel_cursor", now.isoformat()), None, "Kursor intel", f)
    return res


def _flash(key: tuple[str, str], reason: str) -> None:
    try:
        from hedge.pipeline.flash import run_flash  # Fase 3
    except ImportError:
        return
    run_flash(key[0], key[1], reason)


def _thesis_work(touched: dict, now: datetime) -> None:
    from hedge.agents import budget, thesis
    from hedge.agents.llm import LLMUnavailable

    for (market, symbol), its in touched.items():
        try:
            thesis.update_thesis(market, symbol, thesis.inputs_for(market, symbol), job="intel",
                                 reason="intel baru: " + "; ".join(i.title[:80] for i in its[:3]))
        except (budget.BudgetExhausted, LLMUnavailable) as e:
            log.info("Tesis %s tidak diperbarui: %s", symbol, type(e).__name__)
            break
    thesis.check_invalidations(now)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    now = datetime.now(timezone.utc)
    if a.dry_run:
        r = run_intel(now, dry_run=True)
        print(f"intel: {r.new} baru ({r.by_source}), {r.alerts} alert, gagal: {r.failures}")
        return
    with runlog.guard("intel"):
        r = run_intel(now)
        log.info("intel: %d baru, %d alert, %d sumber gagal", r.new, r.alerts, len(r.failures))


if __name__ == "__main__":
    main()
