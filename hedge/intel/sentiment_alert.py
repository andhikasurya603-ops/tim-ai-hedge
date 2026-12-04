"""Alert otomatis "sentimen naik" (tanpa tombol persetujuan): aset yang kabar positifnya menumpuk 48 jam terakhir.

Skor per aset (satu cerita dihitung sekali, bobot terbesar):
- fakta resmi: tinggi 3, sedang 2 · berita & on-chain: tinggi 2, sedang 1
- rumor kredibel (>= 0,7): 0,5 per cerita, maksimal 1 (rumor tidak pernah cukup sendirian)
- kabar negatif mengurangi dengan bobot yang sama
Syarat: skor >= 3 dan minimal satu kabar positif bukan rumor. Harga 5 hari naik dengan volume >= 1,2x
rata-rata 20 hari menambah 1 poin (hanya untuk urutan; harga dihitung kode).

Batas: maks 5 alert per hari (WIB), maks 2 per job, satu aset paling sering sekali per 3 hari, tidak dikirim
22.00-06.00 WIB. Crypto hanya koin yang bisa dibeli di aplikasimu. Ini bukan rekomendasi beli.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from hedge.report.format import MARKET_NAME, _trim, esc, fmt_intel_line, fmt_num, fmt_signed_pct

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
STATE_KEY = "sentiment_alerts"
MAX_PER_DAY = 5
MAX_PER_RUN = 2
COOLDOWN = timedelta(days=3)
WINDOW = timedelta(hours=48)
MIN_SCORE = 3.0
QUIET_FROM, QUIET_TO = 22, 6  # jam WIB
RUMOR_MIN = 0.7
RUMOR_WEIGHT, RUMOR_CAP = 0.5, 1.0
VOLUME_CONFIRM = 1.2
PRICE_CHECKS = 6
REASONS_MAX = 3
WEIGHT = {("fakta_resmi", "tinggi"): 3.0, ("fakta_resmi", "sedang"): 2.0,
          ("berita", "tinggi"): 2.0, ("berita", "sedang"): 1.0,
          ("onchain", "tinggi"): 2.0, ("onchain", "sedang"): 1.0}


@dataclass
class Candidate:
    key: tuple[str, str]
    score: float
    reasons: list = field(default_factory=list)  # kabar positif, terkuat dulu
    negatives: int = 0


def _weight(it) -> float:
    if it.kind == "rumor":
        return RUMOR_WEIGHT if (it.credibility or 0) >= RUMOR_MIN else 0.0
    return WEIGHT.get((it.kind, it.importance), 0.0)


def _when(it):
    return it.published_at or it.fetched_at


def candidates(items, by_key: dict, now: datetime | None = None) -> list[Candidate]:
    """Aset yang lolos syarat skor, urut skor tertinggi."""
    per: dict[tuple[str, str], dict[str, tuple[float, int, object]]] = {}  # aset -> cerita -> (bobot, arah, item)
    for it in items:
        if it.direction not in ("positif", "negatif"):
            continue
        if now is not None and (_when(it) is None or now - _when(it) > WINDOW):
            continue
        w = _weight(it)
        if w <= 0:
            continue
        sign = 1 if it.direction == "positif" else -1
        for key in it.assets:
            asset = by_key.get(tuple(key))
            if asset is None or (asset.market == "CRYPTO" and not asset.venues):
                continue
            story = f"{it.story_id or it.hash}|{sign}"
            cur = per.setdefault(tuple(key), {}).get(story)
            if cur is None or w > cur[0]:
                per[tuple(key)][story] = (w, sign, it)
    out = []
    for key, stories in per.items():
        pos = sorted((v for v in stories.values() if v[1] > 0), key=lambda v: -v[0])
        neg = [v for v in stories.values() if v[1] < 0]
        rumor = min(RUMOR_CAP, sum(w for w, _, i in pos if i.kind == "rumor"))
        solid = sum(w for w, _, i in pos if i.kind != "rumor")
        score = solid + rumor - sum(w for w, _, i in neg if i.kind != "rumor")
        if solid > 0 and score >= MIN_SCORE:
            out.append(Candidate(key, score, [i for _, _, i in pos], len(neg)))
    return sorted(out, key=lambda c: -c.score)


def price_line(df) -> tuple[bool, str | None]:
    """(harga & volume ikut menguat?, baris teks) dari candle harian; angka dihitung kode."""
    if df is None or len(df) < 7:
        return False, None
    close, vol = df["close"], df["volume"]
    chg = (float(close.iloc[-1]) / float(close.iloc[-6]) - 1) * 100
    base = vol.iloc[-21:-1]
    ratio = float(vol.iloc[-1]) / float(base.mean()) if len(base) and float(base.mean()) > 0 else None
    text = f"Harga 5 hari {fmt_signed_pct(chg, 1)}"
    if ratio is not None:
        text += f" · volume {_trim(fmt_num(ratio, 1))}× rata-rata 20 hari"
    return chg > 0 and (ratio or 0) >= VOLUME_CONFIRM, text


def format_alert(asset, cand: Candidate, price: str | None) -> str:
    lines = [f"📈 <b>Sentimen naik: {esc(asset.symbol)}</b> · {MARKET_NAME[asset.market]}"
             + (f" · {esc(asset.name)}" if asset.name else ""), "Alasan:"]
    for it in cand.reasons[:REASONS_MAX]:
        line = fmt_intel_line(it)
        if it.summary and it.summary.strip() != it.title.strip():
            line += f": {esc(it.summary)}"
        lines.append(line)
    if price:
        lines.append(f"• {price}")
    if cand.negatives:
        lines.append(f"⚠️ Ada {cand.negatives} kabar negatif dalam 48 jam terakhir.")
    lines.append(f"<i>Bukan rekomendasi beli. Cek level dan risikonya: /cek {esc(asset.symbol)}</i>")
    return "\n".join(lines)


def _state(raw, today: str, now: datetime) -> dict:
    st = raw if isinstance(raw, dict) else {}
    last = {}
    for k, v in (st.get("last") or {}).items():
        try:
            if now - datetime.fromisoformat(v) < COOLDOWN:
                last[k] = v
        except (TypeError, ValueError):
            continue
    n = int(st.get("n") or 0) if st.get("date") == today else 0
    return {"date": today, "n": n, "last": last}


def run(now: datetime, items, by_key: dict, *, get, set_, send, fetch, dry_run: bool = False,
        failures: list[str] | None = None) -> list[str]:
    """Kirim alert sentimen naik yang lolos batas; kembalikan teks yang dikirim (dry run: dicetak saja)."""
    local = now.astimezone(WIB)
    if local.hour >= QUIET_FROM or local.hour < QUIET_TO:
        return []
    today = local.date().isoformat()
    st = _state(get(STATE_KEY), today, now)
    room = min(MAX_PER_RUN, MAX_PER_DAY - st["n"])
    if room <= 0:
        return []
    cands = [c for c in candidates(items, by_key, now=now) if f"{c.key[0]}|{c.key[1]}" not in st["last"]]
    scored = []
    for c in cands[:PRICE_CHECKS]:
        asset = by_key[c.key]
        try:
            ok, line = price_line(fetch(asset, days=60))
        except Exception as e:  # noqa: BLE001 - harga gagal: alert tetap tanpa baris harga
            log.info("Harga untuk alert sentimen gagal: %s", type(e).__name__)
            ok, line = False, None
        scored.append((c.score + (1 if ok else 0), c, line))
    scored.sort(key=lambda x: -x[0])
    out = []
    for _, c, line in scored[:room]:
        text = format_alert(by_key[c.key], c, line)
        if dry_run:
            print(text)
            out.append(text)
            continue
        try:
            from hedge.notify.telegram import action_buttons

            try:
                send(text, reply_markup=action_buttons(c.key[0], c.key[1]))
            except TypeError:
                send(text)
        except Exception as e:  # noqa: BLE001
            log.warning("Kirim alert sentimen gagal: %s", type(e).__name__)
            if failures is not None:
                failures.append(f"Kirim alert sentimen: {type(e).__name__}")
            continue
        st["n"] += 1
        st["last"][f"{c.key[0]}|{c.key[1]}"] = now.isoformat()
        out.append(text)
    if out and not dry_run:
        set_(STATE_KEY, st)
    return out
