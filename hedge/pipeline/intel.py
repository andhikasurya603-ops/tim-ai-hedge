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
from hedge.intel import importance, news, official, sentiment_alert
from hedge.intel.normalize import IntelItem, assign_stories, match_symbols
from hedge.intel.sources import priors
from hedge.models import Asset
from hedge.notify import telegram
from hedge.report.format import esc, fmt_link, fmt_num
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
CURSOR_OVERLAP = timedelta(hours=6)
FIRST_RUN = timedelta(hours=24)
EMERGENCY_RUMOR_MIN = 0.6
INTEL_RUMOR_MIN = 0.7
INTEL_ALERTS_PER_DAY = 10
US_FLOW_FOCUS_LIMIT = 40
US_FORM4_BUY_MIN_USD = 250_000.0
US_FORM4_SELL_MIN_USD = 2_000_000.0
MAX_PRICE_CHECKS = 20
DEDUP_KEEP = timedelta(days=7)
ALERT_RETRY = timedelta(hours=2)  # alert yang gagal terkirim dicoba lagi di job berikutnya selama 2 jam
FAIL_ALERT_EVERY = timedelta(hours=6)
DEFERRED_KEYS = frozenset({"intel_last_ok", "listing_snapshot"})  # kursor kolektor: baru disimpan setelah intel tersimpan
MANAGERS_13F = Path(__file__).resolve().parents[2] / "data" / "sec_13f_managers.csv"
KIND_LABEL = {"fakta_resmi": "Fakta resmi", "berita": "Berita", "onchain": "On-chain"}


@dataclass
class IntelRunResult:
    new: int = 0
    alerts: int = 0
    sentiment_alerts: int = 0
    failures: list[str] = field(default_factory=list)
    by_source: dict[str, int] = field(default_factory=dict)  # item baru per sumber (uji asap)
    save_failed: bool = False


class _DeferredState:
    """Menahan kursor kolektor (DEFERRED_KEYS) sampai intel benar-benar tersimpan; kunci lain langsung diteruskan."""

    def __init__(self, inner: official.StateBackend):
        self.inner = inner
        self.pending: dict[str, object] = {}

    def get(self, key: str):
        return self.pending[key] if key in self.pending else self.inner.get(key)

    def set(self, key: str, value) -> None:
        if key in DEFERRED_KEYS:
            self.pending[key] = value
        else:
            self.inner.set(key, value)

    def send(self, text: str) -> None:
        self.inner.send(text)

    def run(self, job: str, ok: bool, error: str | None) -> None:
        self.inner.run(job, ok, error)

    def flush(self) -> None:
        for k, v in self.pending.items():
            self.inner.set(k, v)
        self.pending.clear()


def _safe(fn, default, label: str, failures: list[str]):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("%s gagal: %s", label, type(e).__name__)
        failures.append(f"{label}: {type(e).__name__}")
        return default


def _label(it: IntelItem) -> str:
    if it.kind == "rumor":
        return f"Rumor {fmt_num(it.credibility or 0, 2)}"
    return KIND_LABEL.get(it.kind, it.kind)


def ownership_flow_note(it: IntelItem) -> str | None:
    """Ringkas siapa yang melakukan akumulasi atau distribusi pada saham IDX (KSEI) / US (Form 4)."""
    d = it.data or {}
    if d.get("jenis") == "kepemilikan" and d.get("perubahan_lembar"):
        delta = float(d["perubahan_lembar"])
        who = str(d.get("pemilik") or "pemegang saham ≥5%")
        if d.get("jabatan"):
            who += f" ({d['jabatan']})"
        elif d.get("direksi_komisaris"):
            who += " (direksi/komisaris)"
        side = "🟢 Akumulasi" if delta > 0 else "🔴 Distribusi"
        verb = "beli" if delta > 0 else "jual"
        pct = ""
        if d.get("setelah_pct") is not None:
            bef = f"{fmt_num(float(d['sebelum_pct']), 2)}% → " if d.get("sebelum_pct") is not None else ""
            pct = f", porsi {bef}{fmt_num(float(d['setelah_pct']), 2)}%"
        return f"{side} KSEI · {who}: {verb} {fmt_num(abs(delta), 0)} lbr{pct}"
    if d.get("owner") and (str(d.get("form") or "").upper().removesuffix("/A") == "4" or d.get("transactions")):
        from hedge.intel.importance import _form4_trade

        buy, sell = _form4_trade(d)
        if max(buy, sell) > 0:
            who = str(d["owner"]) + (f" ({d['owner_title']})" if d.get("owner_title") else "")
            side = "🟢 Akumulasi" if buy >= sell else "🔴 Distribusi"
            verb = "beli" if buy >= sell else "jual"
            return f"{side} orang dalam (Form 4) · {who}: {verb} US${fmt_num(max(buy, sell), 0)}"
    return None


def _attach_extra_assets(it: IntelItem, extra_symbols: list[str], universe: dict[str, dict[str, str]]) -> None:
    """Validasi simbol tambahan dari AI terhadap universe agar AI tidak pernah mengarang simbol liar."""
    if not extra_symbols:
        return
    have = set(it.assets)
    order = ([it.source_market] if it.source_market in universe else []) + [
        m for m in ("IDX", "US", "CRYPTO") if m != it.source_market and m in universe
    ]
    for raw in extra_symbols:
        sym = raw.strip().upper().removesuffix(".JK")
        if not sym:
            continue
        for m in order:
            if sym in universe.get(m, {}):
                if (m, sym) not in have:
                    it.assets.append((m, sym))
                    have.add((m, sym))
                break


def format_alert(it: IntelItem, symbols: list[str], summary: str, emergency: bool) -> str:
    icon = "🚨" if emergency else "🔎"
    dir_icon = "🟢" if it.direction == "positif" else "🔴" if it.direction == "negatif" else "⚪"
    head = f"{icon} [{_label(it)}] <b>{esc(', '.join(symbols))}</b>" if symbols else f"{icon} [{_label(it)}]"
    parts = [head, esc(it.title)]
    note = ownership_flow_note(it)
    ai_info = (it.data or {}).get("ai_analysis") if isinstance(it.data, dict) else None
    if note:
        parts.append(esc(note))
    elif isinstance(ai_info, dict) and ai_info.get("reason"):
        scope = f" ({ai_info['impact_label']})" if ai_info.get("impact_label") else ""
        parts.append(f"{dir_icon} {esc(str(ai_info['reason']))}{esc(scope)}")
    elif summary and summary.strip() != it.title.strip():
        parts.append(esc(summary))
    parts.append(fmt_link(it.source, it.source_url))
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


def us_flow_alert_ok(it: IntelItem) -> bool:
    """True bila Form 4 saham US cukup besar (beli ≥ US$250 rb atau jual ≥ US$2 jt) untuk alert umum."""
    d = it.data or {}
    if not (d.get("owner") and (str(d.get("form") or "").upper().removesuffix("/A") == "4" or d.get("transactions"))):
        return False
    from hedge.intel.importance import _form4_trade

    buy, sell = _form4_trade(d)
    return buy >= US_FORM4_BUY_MIN_USD or sell >= US_FORM4_SELL_MIN_USD


def _focus_us(open_keys: set, held: set, thesis: set, us_assets: list[Asset] | None = None) -> set[str]:
    short = set()
    try:
        short = {s for m, s in (db.get_setting("shortlist_today") or []) if m == "US"}
    except Exception:  # noqa: BLE001
        pass
    core = {s for m, s in (open_keys | held | thesis) if m == "US"} | short
    if us_assets:
        l1 = sorted(
            (a for a in us_assets if a.tier == "L1" and a.symbol not in core),
            key=lambda a: float(a.mcap or 0.0),
            reverse=True,
        )
        core |= {a.symbol for a in l1[:US_FLOW_FOCUS_LIMIT]}
    return core


def run_intel(now: datetime, *, dry_run: bool = False) -> IntelRunResult:
    saved = official.STATE
    # dry run: kolektor tidak boleh memajukan kursor/snapshot; run biasa: kursor ditahan sampai intel tersimpan
    official.STATE = official.ReadOnlyState(saved) if dry_run else _DeferredState(saved)
    try:
        res = _run_intel(now, dry_run=dry_run)
    finally:
        official.STATE = saved
    if res.save_failed:  # runlog.guard mengirim ⚠️ ke Telegram; kursor tidak maju sehingga job berikutnya menarik ulang
        raise RuntimeError("Simpan intel gagal; kursor tidak dimajukan")
    return res


def _flush_collector_state() -> None:
    st = official.STATE
    if isinstance(st, _DeferredState):
        st.flush()


def _report_failures(failures: list[str], now: datetime) -> None:
    """Gangguan sebagian (sumber/langkah gagal) tidak boleh diam: kirim ⚠️ maks sekali per 6 jam."""
    try:
        last = db.get_setting("intel_fail_alert_job")
        if last and now - datetime.fromisoformat(last) < FAIL_ALERT_EVERY:
            return
        telegram.send("⚠️ Job intel berjalan dengan gangguan: " + esc("; ".join(dict.fromkeys(failures)))
                      + ". Job tetap berjalan tiap 30 menit; peringatan ini maks sekali per 6 jam.")
        db.set_setting("intel_fail_alert_job", now.isoformat())
    except Exception as e:  # noqa: BLE001
        log.warning("Laporan gangguan intel gagal: %s", type(e).__name__)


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
    watch = _safe(db.watchlist_keys, set(), "Daftar pantauan", f) if hasattr(db, "watchlist_keys") else set()
    held = held | (watch or set())
    thesis_keys = _safe(db.thesis_keys, set(), "Daftar tesis", f)
    watched = open_keys | held

    # 1. kumpulkan
    items: list[IntelItem] = []
    warnings: list[str] = []
    items += _safe(lambda: official.collect_idx(now), [], "BEI", f)
    items += _safe(lambda: official.sec_filings(_focus_us(open_keys, held, thesis_keys, assets.get("US")), since,
                                                universe=set(universe.get("US", {})), now=now), [], "SEC", f)
    local = now.astimezone(WIB)
    if local.month in (2, 5, 8, 11) and local.hour == 6 and local.minute < 30:  # 13F: sekali sehari di bulan lapor
        items += _safe(lambda: official.sec_13f(MANAGERS_13F, since), [], "SEC 13F", f)
    items += _safe(lambda: official.exchange_announcements(since, now=now), [], "Pengumuman exchange", f)
    items += _safe(lambda: news.fetch_news(since, warnings=warnings), [], "Berita", f)
    # Tarik berita per aset untuk aset yang sedang dipegang/dipantau agar berita koin/saham spesifik tidak tenggelam
    focus_assets = [by_key[k] for k in sorted(watched) if k in by_key][:12]
    if focus_assets:
        from hedge.intel import symbol_news

        def _fetch_focus() -> list[IntelItem]:
            out: list[IntelItem] = []
            for a in focus_assets:
                try:
                    out += symbol_news.fetch(a, since)
                except Exception as e:  # noqa: BLE001
                    log.debug("Berita fokus %s gagal: %s", a.symbol, type(e).__name__)
            return out

        items += _safe(_fetch_focus, [], "Berita per aset pantauan", f)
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
    recent = _safe(lambda: db.recent_intel(48), [], "Intel 48 jam", f) if (fresh or not dry_run) else []
    changed = assign_stories(fresh, recent)

    # 3. nilai kepentingan (AI baca aset terkait + berita pasar luas hingga 60 item/run) + kredibilitas rumor
    non_onchain = [it for it in fresh if it.kind != "onchain"]
    relevant = sorted(non_onchain, key=lambda it: (bool(it.assets), it.kind == "fakta_resmi"), reverse=True)[:60]
    assessed = {a.hash: a for a in _safe(lambda: importance.assess(relevant), [], "Penilaian AI", f)}
    for it in fresh:
        a = assessed.get(it.hash) or importance.keyword_assess(it)
        it.importance, it.direction = a.importance, a.direction
        if getattr(a, "extra_assets", None):
            _attach_extra_assets(it, a.extra_assets, universe)
        if a.summary_id and a.summary_id != it.title and not it.summary:
            it.summary = a.summary_id
        if getattr(a, "reason", "") or getattr(a, "impact_label", "") or getattr(a, "scope", None):
            data = dict(it.data or {})
            data["ai_analysis"] = {
                "direction": it.direction,
                "reason": a.reason or a.summary_id,
                "scope": a.scope or ("aset_spesifik" if it.assets else "tidak_berdampak"),
                "impact_label": a.impact_label or ("Khusus " + ", ".join(s for _, s in it.assets[:3]) if it.assets else "Umum"),
            }
            it.data = data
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

    # 3b. baca isi PDF/lampiran keterbukaan material untuk aset pantauan/posisi/shortlist (Backlog #6)
    if not dry_run and fresh:
        from hedge.intel import disclosure_pdf

        short_keys = {tuple(x) for x in (_safe(lambda: db.get_setting("shortlist_today"), [], "Shortlist", f) or [])
                      if isinstance(x, (list, tuple)) and len(x) == 2}
        _safe(lambda: disclosure_pdf.enrich(fresh, watched | short_keys), 0, "Isi PDF keterbukaan", f)

    # 4. simpan
    if dry_run:
        new = fresh
    else:
        new = _safe(lambda: db.upsert_intel(fresh), None, "Simpan intel", f) if fresh else []
        if new is None:
            res.save_failed = True
            return res
        _safe(_flush_collector_state, None, "Kursor kolektor", f)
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
    # kandidat: item baru + item tersimpan yang alert-nya belum terkirim (mis. Telegram gagal) ≤ 2 jam lalu
    new_hashes = {it.hash for it in new}
    retry = [r for r in recent if not dry_run and r.id and not r.alerted and r.importance == "tinggi"
             and r.hash not in new_hashes and now - r.fetched_at <= ALERT_RETRY]
    claimed: set[str] = set()
    pending: list[tuple[str, list[str], str | None, str | None]] = []  # teks, kunci darurat, cerita rumor, id item
    for it in list(new) + retry:
        hit = [k for k in it.assets if k in watched]
        official_or_news = it.kind in ("fakta_resmi", "berita")
        rumor_ok = it.kind == "rumor" and (it.credibility or 0) >= EMERGENCY_RUMOR_MIN
        flow_note = ownership_flow_note(it)
        if hit and ((it.importance == "tinggi" and (official_or_news or rumor_ok)) or flow_note is not None):
            keys = [f"{it.story_id}|{m}|{s}" for m, s in hit]
            fresh_keys = [k for k in keys if k not in alerted_keys and k not in claimed]
            if fresh_keys:
                claimed.update(fresh_keys)
                syms = [s for (m, s), k in zip(hit, keys) if k in fresh_keys]
                pending.append((format_alert(it, syms, it.summary, emergency=True), fresh_keys, None, it.id))
            continue
        local_h = now.astimezone(WIB).hour
        quiet = local_h >= 22 or local_h < 6
        if it.assets and us_flow_alert_ok(it) and not quiet and daily < INTEL_ALERTS_PER_DAY:
            keys = [f"{it.story_id}|{m}|{s}" for m, s in it.assets]
            fresh_keys = [k for k in keys if k not in alerted_keys and k not in claimed]
            if fresh_keys:
                claimed.update(fresh_keys)
                daily += 1
                syms = [s for (m, s), k in zip(it.assets, keys) if k in fresh_keys]
                pending.append((format_alert(it, syms, it.summary, emergency=False), fresh_keys, None, it.id))
            continue
        if (not quiet and it.kind == "rumor" and (it.credibility or 0) >= INTEL_RUMOR_MIN and it.assets
                and it.story_id not in alerted_stories and it.story_id not in claimed
                and daily < INTEL_ALERTS_PER_DAY):
            claimed.add(it.story_id)
            daily += 1
            pending.append((format_alert(it, [s for _, s in it.assets], it.summary, emergency=False), [],
                            it.story_id, it.id))
    messages = [p[0] for p in pending]
    res.alerts = len(messages)

    # 6. rekomendasi kilat dimatikan: rekomendasi hanya dari rapat pagi (fakta penting tetap dikirim sebagai alert)

    # 7. tesis: perbarui yang mendapat intel penting, lalu cek syarat gugur
    if not dry_run:
        touched: dict[tuple[str, str], list[IntelItem]] = {}
        for it in new:
            if it.importance in ("sedang", "tinggi"):
                for key in it.assets:
                    if key in thesis_keys:
                        touched.setdefault(key, []).append(it)
        _safe(lambda: _thesis_work(touched, now), None, "Tesis", f)

    # 8. alert "sentimen naik" & "sentimen turun" otomatis (rumor tidak pernah cukup sendirian)
    pool = list({i.hash: i for i in list(recent) + list(new)}.values())
    rec_fn = getattr(db, "record_sentiment_alert", None)
    sent_up = _safe(lambda: sentiment_alert.run(now, pool, by_key, get=db.get_setting, set_=db.set_setting,
                                                send=telegram.send, fetch=prices.fetch_daily, dry_run=dry_run,
                                                failures=f, record=rec_fn,
                                                explain=None if dry_run else sentiment_alert.explain_ai),
                    [], "Alert sentimen", f)
    emergency_keys: set[tuple[str, str]] = set()
    for _, keys, _, _ in pending:
        for k in keys:
            parts = k.split("|", 2)
            if len(parts) == 3:
                emergency_keys.add((parts[1], parts[2]))
    tracked_down = (open_keys | held | thesis_keys) - emergency_keys
    pool_down = [it for it in pool if not any(f"{it.story_id}|{m}|{s}" in alerted_keys for m, s in it.assets)]
    sent_down = _safe(lambda: sentiment_alert.run_down(now, pool_down, by_key, tracked_down, get=db.get_setting,
                                                       set_=db.set_setting, send=telegram.send,
                                                       fetch=prices.fetch_daily, dry_run=dry_run,
                                                       failures=f, record=rec_fn), [], "Alert sentimen turun", f)
    res.sentiment_alerts = len(sent_up or []) + len(sent_down or [])

    if dry_run:
        for m in messages:
            print(m)
        return res
    # dedup & tanda "sudah dialert" hanya untuk alert yang benar-benar terkirim
    to_mark: list[str] = []
    sent_n = 0
    for text, keys, story, item_id in pending:
        if _safe(lambda t=text: telegram.send(t) or True, False, "Kirim alert", f):
            sent_n += 1
            for k in keys:
                alerted_keys[k] = now.isoformat()
            if story:
                alerted_stories[story] = now.isoformat()
            if item_id:
                to_mark.append(item_id)
        elif story:
            daily -= 1
    res.alerts = sent_n
    if to_mark:
        _safe(lambda: db.mark_alerted(to_mark), None, "Tandai alert", f)
    _safe(lambda: db.set_setting("intel_alerted_keys", alerted_keys), None, "Dedup alert", f)
    _safe(lambda: db.set_setting("intel_alerted_stories", alerted_stories), None, "Dedup alert", f)
    _safe(lambda: db.set_setting("intel_alert_count", {"date": today, "n": daily}), None, "Hitungan alert", f)
    _safe(lambda: db.set_setting("intel_cursor", now.isoformat()), None, "Kursor intel", f)
    if f:
        _report_failures(f, now)
    return res


def _flash(key: tuple[str, str], reason: str) -> None:
    from hedge.listing.flash import run_flash  # Fase 3; dipanggil hanya bila settings.flash_enabled

    run_flash(key[0], key[1], reason)


def _thesis_work(touched: dict, now: datetime) -> None:
    from hedge.agents import budget, thesis
    from hedge.agents.llm import LLMUnavailable

    errors: list[str] = []
    try:
        for (market, symbol), its in touched.items():
            try:
                thesis.update_thesis(market, symbol, thesis.inputs_for(market, symbol), job="intel",
                                     reason="intel baru: " + "; ".join(i.title[:80] for i in its[:3]))
            except (budget.BudgetExhausted, LLMUnavailable) as e:
                log.info("Pembaruan tesis berhenti: %s", type(e).__name__)
                break
            except Exception as e:  # noqa: BLE001 — satu aset rusak tidak boleh menghentikan aset lain
                errors.append(type(e).__name__)
    finally:
        thesis.check_invalidations(now)  # syarat gugur tetap dicek apa pun yang terjadi di atas
    if errors:
        raise RuntimeError(f"{len(errors)} tesis gagal diperbarui ({', '.join(sorted(set(errors)))})")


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
