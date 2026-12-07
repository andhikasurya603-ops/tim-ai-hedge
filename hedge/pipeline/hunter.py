"""Auto-alert Momentum Hunter IDX (tanpa AI, Rp0): ARB/ARA/Volume/Breakout/Foreign + Custom Rules.

Bisa dijalankan terjadwal lewat GitHub Actions (`hunter.yml`) maupun langsung di komputer lokal:
  python -m hedge.pipeline.hunter [--loop --interval 300] [--force] [--dry-run]
"""
from __future__ import annotations

import argparse
import logging
import os
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from hedge import config, runlog
from hedge.analysis import fundamentals, hunters
from hedge.data import prices, universe
from hedge.models import Asset, Pick
from hedge.notify import telegram
from hedge.pipeline.morning import expires_at
from hedge.report.format import esc, fmt_big, fmt_idr, fmt_num, fmt_price, fmt_rr, fmt_signed_pct
from hedge.risk.levels import compute_levels
from hedge.risk.sizing import drawdown_scale, open_risk_idr, size_position
from hedge.store import db
from hedge.whale import stocks

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
SNAPSHOT_KEY = "hunter_snapshot"
ALERT_STATE_KEY = "hunter_alert_state"
CUSTOM_KEY = "custom_screeners"
CONFIG_KEY = "hunter_config"
MAX_ALERTS_PER_HUNTER = 5
MAX_UNIVERSE_PREVIEW = 150
AUTO_REC_MIN_SCORE = 0.80
MAX_AUTO_REC_PER_RUN = 2
MAX_AUTO_REC_PER_DAY = 3
STYLE_BY_HUNTER: dict[str, str] = {
    "ara_hunter": "harian",
    "arb_intraday": "harian",
    "open_low_hunter": "harian",
    "volume_hunter": "harian",
    "bsjp_hunter": "harian",
    "canslim_id": "investasi",
}


def is_idx_window(now: datetime) -> bool:
    """Jam aktif pemindaian IDX: Senin–Jumat 08.55–16.20 WIB (mencakup pembukaan s.d. pasca-penutupan)."""
    local = now.astimezone(WIB)
    if local.weekday() >= 5:
        return False
    mins = local.hour * 60 + local.minute
    return (8 * 60 + 55) <= mins <= (16 * 60 + 20)


def _collect_foreign_stats(now: datetime, save: bool = True) -> dict[str, dict[str, Any]]:
    """Hitung ringkasan arus asing (1H, 5H, 20H, streak) per emiten IDX dari cache/BEI."""
    d = now.astimezone(WIB).date()
    days_flows: list[dict[str, stocks.ForeignFlow]] = []
    tried = 0
    while len(days_flows) < 20 and tried < 30:
        if d.weekday() < 5:
            tried += 1
            try:
                fl = stocks.idx_foreign_flow(d, save=save)
            except Exception as e:  # noqa: BLE001
                log.debug("Arus asing %s gagal: %s", d, type(e).__name__)
                fl = {}
            if fl:
                days_flows.append(fl)
        d -= timedelta(days=1)
    if not days_flows:
        return {}

    symbols = {sym for day_map in days_flows for sym in day_map}
    out: dict[str, dict[str, Any]] = {}
    for sym in symbols:
        seq = [day_map[sym].net_value_idr for day_map in days_flows if sym in day_map]
        if not seq:
            continue
        streak = 0
        for v in seq:
            if v > 0:
                streak += 1
            else:
                break
        out[sym] = {
            "net_1d": round(seq[0]),
            "net_5d": round(sum(seq[:5])),
            "net_20d": round(sum(seq[:20])),
            "streak": streak,
        }
    return out


def _safe_setting(key: str, default: Any) -> Any:
    try:
        val = db.get_setting(key)
        return default if val is None else val
    except Exception as e:  # noqa: BLE001
        log.debug("Baca setting %s gagal: %s", key, type(e).__name__)
        return default


def _format_hunter_alert(hunter_id: str, hits: list[hunters.HunterHit]) -> tuple[str, dict]:
    first = hits[0]
    lines = [
        f"<b>{first.icon} {esc(first.hunter_name)}</b> · Saham Indo",
        "",
    ]
    buttons: list[list[dict[str, str]]] = []
    for h in hits[:MAX_ALERTS_PER_HUNTER]:
        m = h.metrics
        sym = h.asset.symbol
        val_txt = fmt_big(float(m.get("value_today") or 0), prefix="Rp")
        chg_txt = fmt_signed_pct(float(m.get("chg_1d_pct") or 0), 1)
        rvol_txt = f"{fmt_num(float(m.get('rvol') or 0), 1)}×"
        f1 = m.get("foreign_net_1d")
        if f1 is not None and f1 != 0:
            sign = "+" if float(f1) > 0 else "-"
            f_txt = f" · Asing {sign}{fmt_big(abs(float(f1)), prefix='Rp')}"
        else:
            f_txt = ""
        lines.append(
            f"• <b>{esc(sym)}</b> {fmt_price(float(m['close']), 'IDR')} ({chg_txt}) · "
            f"RVOL {rvol_txt} · Nilai {val_txt}{f_txt}\n"
            f"  <i>{esc(h.reason)}</i>"
        )
        if len(buttons) < 4:
            buttons.append([
                {"text": f"🔍 Cek {sym}", "callback_data": f"act:cek:IDX:{sym}"},
                {"text": f"📰 Berita {sym}", "callback_data": f"act:berita:IDX:{sym}"},
            ])
    lines += ["", "<i>Alert radar momentum kode (Rp0), bukan rekomendasi resmi. Klik Cek untuk analisis pro 3 tahap.</i>"]
    return "\n".join(lines), {"inline_keyboard": buttons}


def _auto_promote_high_score(
    hits: list[hunters.HunterHit],
    frames: dict[tuple[str, str], Any],
    now: datetime,
    prev_auto: set[str],
    *,
    min_score: float,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Promosikan hit Hunter berskor tinggi ke `recommendations` (Web + Telegram) dengan pagar level & risiko kode."""
    if len(prev_auto) >= MAX_AUTO_REC_PER_DAY:
        return [], []

    try:
        open_keys = set(db.open_keys() or set())
        user_keys = set(db.user_position_keys() or set())
    except Exception:  # noqa: BLE001
        return [], []
    blocked = open_keys | user_keys

    capital = float(_safe_setting("capital", config.SIM_START_CAPITAL) or config.SIM_START_CAPITAL)
    try:
        user_pos = db.user_positions() or []
        sim_eq = float(db.sim_equity() or capital)
    except Exception:  # noqa: BLE001
        user_pos = []
        sim_eq = capital
    dd_scale = drawdown_scale(sim_eq, max(sim_eq, capital))
    running_risk = open_risk_idr(user_pos)

    # Ambil satu hit terbaik per simbol dengan skor >= ambang minimum
    best_by_sym: dict[str, hunters.HunterHit] = {}
    for h in sorted(hits, key=lambda x: x.score, reverse=True):
        if h.score < min_score:
            continue
        if h.asset.symbol not in best_by_sym:
            best_by_sym[h.asset.symbol] = h

    promoted: list[dict[str, Any]] = []
    added_syms: list[str] = []
    for sym, h in best_by_sym.items():
        if len(promoted) >= MAX_AUTO_REC_PER_RUN or len(prev_auto) + len(added_syms) >= MAX_AUTO_REC_PER_DAY:
            break
        if sym in prev_auto or h.asset.key in blocked or h.asset.key not in frames:
            continue
        df = frames[h.asset.key]
        style = STYLE_BY_HUNTER.get(h.hunter_id, "swing")
        lv = compute_levels(df, "IDX", h.asset.tier, style)  # type: ignore[arg-type]
        if lv is None and style == "swing":
            style = "harian"
            lv = compute_levels(df, "IDX", h.asset.tier, "harian")
        if lv is None:
            continue

        conviction = min(9, max(7, round(h.score * 10)))
        sz = size_position(capital, "IDX", h.asset.tier, conviction, lv.entry_mid, lv.sl, 1.0, risk_scale=dd_scale)
        new_risk = max(0.0, (lv.entry_mid - lv.sl) * sz.units)
        if sz.units <= 0 or running_risk + new_risk > config.MAX_TOTAL_RISK_PCT * capital + 1e-6:
            continue

        exp = expires_at(style, "IDX", now)
        pick = Pick(
            asset=h.asset,
            style=style,  # type: ignore[arg-type]
            levels=lv,
            conviction=conviction,
            risk_pct=sz.risk_pct,
            thesis=f"{h.hunter_name} (skor {round(h.score * 100)}/100): {h.reason}",
            bull=h.reason,
            bear="Momentum cepat: disiplin patuhi SL bila gagal bertahan di zona masuk.",
            sources=[f"Hunter: {h.hunter_name}", "Yahoo Finance (delay ±15 mnt)", "BEI GetStockSummary"],
            expires_at=exp,
        )
        try:
            rec_id = db.insert_recommendation(
                pick, sz, fx_at_entry=1.0, expires_at=exp,
                price_source=f"Hunter ({h.hunter_id})", origin="screen",
            )
        except Exception as e:  # noqa: BLE001
            log.warning("Simpan auto-rekomendasi hunter gagal: %s", type(e).__name__)
            continue

        running_risk += new_risk
        added_syms.append(sym)
        promoted.append({"id": rec_id, "symbol": sym, "hunter_id": h.hunter_id, "score": h.score})

        lot_txt = f"{fmt_num(sz.lots)} lot ({fmt_num(sz.units)} lbr)" if sz.lots else f"{fmt_num(sz.units)} lbr"
        card = "\n".join([
            f"⭐ <b>Rekomendasi Otomatis Hunter · {esc(sym)}</b> (Saham Indo · {esc(h.asset.tier)})",
            f"{h.icon} {esc(h.hunter_name)} · Skor <b>{round(h.score * 100)}/100</b> · Keyakinan <b>{conviction}/10</b>",
            f"• Gaya: {style} · Zona beli: {fmt_price(lv.entry_low, 'IDR')} – {fmt_price(lv.entry_high, 'IDR')}",
            f"• TP1: {fmt_price(lv.tp1, 'IDR')} · TP2: {fmt_price(lv.tp2, 'IDR')} · SL: {fmt_price(lv.sl, 'IDR')} · R:R {fmt_rr(lv.rr)}",
            f"• Porsi: {lot_txt} ({fmt_idr(sz.value)} · risiko {fmt_num(sz.risk_pct * 100, 1)}%)",
            f"• Dasar: {esc(h.reason)}",
        ])
        markup = {"inline_keyboard": [[
            {"text": f"📄 Lengkap {sym}", "callback_data": f"rec:{rec_id}"},
            {"text": f"🔍 Cek {sym}", "callback_data": f"act:cek:IDX:{sym}"},
            {"text": f"📰 Berita {sym}", "callback_data": f"act:berita:IDX:{sym}"},
        ]]}
        try:
            telegram.send(card, reply_markup=markup)
        except Exception as e:  # noqa: BLE001
            log.warning("Kirim kartu rekomendasi hunter gagal: %s", type(e).__name__)
    return promoted, added_syms


def run_hunter(
    *,
    now: datetime | None = None,
    dry_run: bool = False,
    force: bool = False,
    source: str = "lokal",
) -> dict[str, Any]:
    """Jalankan semua Hunter saat jam bursa IDX buka (atau `--force`), kirim alert & auto-rekomendasi."""
    now = now or datetime.now(timezone.utc)
    market_open = is_idx_window(now)
    if not force and not market_open:
        return {
            "skipped": True,
            "reason": "di luar jam bursa IDX",
            "market_open": False,
            "hits": [],
            "alerts_sent": 0,
            "auto_promoted": [],
        }
    effective_open = True

    assets = []
    try:
        assets = db.load_assets("IDX")
    except Exception:  # noqa: BLE001
        assets = []
    if not assets:
        assets = universe.idx_universe()

    frames, _ = prices.fetch_many(assets, days=260)
    bench = prices.fetch_idx_benchmark(days=260)
    foreign_stats = _collect_foreign_stats(now, save=not dry_run)

    raw_custom = _safe_setting(CUSTOM_KEY, [])
    custom_screeners = raw_custom if isinstance(raw_custom, list) else []
    cfg = _safe_setting(CONFIG_KEY, {})
    enabled_presets = set(cfg["enabled_presets"]) if isinstance(cfg, dict) and isinstance(cfg.get("enabled_presets"), list) else None
    raw_min_sc = cfg.get("auto_rec_min_score") if isinstance(cfg, dict) else None
    min_rec_score = max(0.70, min(0.95, float(raw_min_sc))) if isinstance(raw_min_sc, (int, float)) else AUTO_REC_MIN_SCORE

    as_of_wib = now.astimezone(WIB).date()
    metrics_map = hunters.build_idx_universe_metrics(
        assets, frames, benchmark=bench, foreign_stats=foreign_stats, as_of=as_of_wib,
    )
    hits = hunters.run_hunters(
        assets,
        frames,
        benchmark=bench,
        foreign_stats=foreign_stats,
        custom_screeners=custom_screeners,
        enabled_presets=enabled_presets,
        fund_fetcher=fundamentals.metrics,
        is_market_open=effective_open,
        as_of=as_of_wib,
    )

    # Dedup alert & auto-rekomendasi harian per tanggal WIB
    today_str = as_of_wib.isoformat()
    raw_state = _safe_setting(ALERT_STATE_KEY, {})
    same_day = isinstance(raw_state, dict) and raw_state.get("date") == today_str
    prev_sent = set(raw_state.get("sent") or []) if same_day else set()
    prev_auto = set(raw_state.get("auto_rec") or []) if same_day else set()

    by_hunter: dict[str, list[hunters.HunterHit]] = defaultdict(list)
    new_keys: list[str] = []
    for h in hits:
        if not h.alert_telegram:
            continue
        k = f"{h.hunter_id}:{h.asset.symbol}"
        if k in prev_sent:
            continue
        by_hunter[h.hunter_id].append(h)

    alerts_sent = 0
    promoted: list[dict[str, Any]] = []
    added_auto: list[str] = []
    if not dry_run:
        for hid, bucket in by_hunter.items():
            chosen = bucket[:MAX_ALERTS_PER_HUNTER]
            if not chosen:
                continue
            text, markup = _format_hunter_alert(hid, chosen)
            try:
                telegram.send(text, reply_markup=markup)
                alerts_sent += 1
                for h in chosen:
                    new_keys.append(f"{h.hunter_id}:{h.asset.symbol}")
            except Exception as e:  # noqa: BLE001
                log.warning("Kirim alert hunter %s gagal: %s", hid, type(e).__name__)

        promoted, added_auto = _auto_promote_high_score(
            hits, frames, now, prev_auto, min_score=min_rec_score,
        )

        # Simpan snapshot agar tampil langsung di Web Pendamping
        hit_syms = {h.asset.symbol for h in hits}
        sorted_metrics = sorted(metrics_map.values(), key=lambda m: float(m.get("value_today") or 0), reverse=True)
        preview_rows: list[dict[str, Any]] = []
        seen_sym: set[str] = set()
        for m in sorted_metrics:
            if m["symbol"] in hit_syms or len(preview_rows) < MAX_UNIVERSE_PREVIEW:
                if m["symbol"] not in seen_sym:
                    seen_sym.add(m["symbol"])
                    preview_rows.append(m)
        all_auto = sorted(prev_auto | set(added_auto))
        snap = {
            "updated_at": now.isoformat(),
            "source": source,
            "market_open": market_open,
            "universe_count": len(metrics_map),
            "auto_rec_min_score": min_rec_score,
            "auto_rec_symbols": all_auto,
            "presets": list(hunters.HUNTER_PRESETS),
            "catalog": list(hunters.CUSTOM_METRIC_CATALOG),
            "hits": hunters.serialize_hits(hits),
            "universe_metrics": preview_rows,
        }
        try:
            db.set_setting(SNAPSHOT_KEY, snap)
            db.set_setting(ALERT_STATE_KEY, {
                "date": today_str,
                "sent": sorted(prev_sent | set(new_keys)),
                "auto_rec": all_auto,
            })
        except Exception as e:  # noqa: BLE001
            log.warning("Simpan snapshot hunter gagal: %s", type(e).__name__)

    return {
        "skipped": False,
        "market_open": market_open,
        "universe_count": len(metrics_map),
        "hits": hits,
        "alerts_sent": alerts_sent,
        "new_hits": len(new_keys),
        "auto_promoted": promoted,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="IDX Momentum Hunter auto-alert & snapshot")
    ap.add_argument("--dry-run", action="store_true", help="Jalankan tanpa kirim Telegram/simpan DB")
    ap.add_argument("--force", action="store_true", help="Tetap jalan di luar jam bursa IDX")
    ap.add_argument("--loop", action="store_true", help="Jalankan berulang di komputer lokal selama jam bursa IDX")
    ap.add_argument("--interval", type=int, default=60, help="Jeda antar scan dalam detik (bawaan 60 dtk)")
    ap.add_argument("--source", default="github" if os.environ.get("GITHUB_ACTIONS") else "lokal")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if not args.loop:
        if args.dry_run:
            res = run_hunter(dry_run=True, force=args.force, source=args.source)
        else:
            with runlog.guard("hunter"):
                res = run_hunter(dry_run=False, force=args.force, source=args.source)
        log.info("Hunter selesai: skipped=%s, hits=%d, alerts=%d",
                 res.get("skipped"), len(res.get("hits") or []), res.get("alerts_sent", 0))
        return

    log.info("Mode pemantau lokal aktif (interval %d dtk). Tekan Ctrl+C untuk berhenti.", args.interval)
    while True:
        now = datetime.now(timezone.utc)
        wib_str = now.astimezone(WIB).strftime("%H:%M WIB")
        try:
            res = run_hunter(now=now, dry_run=args.dry_run, force=args.force, source=args.source)
            if res.get("skipped"):
                print(f"[{wib_str}] Pasar IDX tutup (pakai --force untuk uji kapan saja).")
            else:
                print(f"[{wib_str}] Scan {res['universe_count']} emiten -> {len(res['hits'])} kandidat, "
                      f"{res['alerts_sent']} alert baru terkirim.")
        except KeyboardInterrupt:
            break
        except Exception as e:  # noqa: BLE001
            log.warning("[%s] Putaran hunter gagal: %s", wib_str, type(e).__name__)
        time.sleep(max(60, args.interval))


if __name__ == "__main__":
    main()
