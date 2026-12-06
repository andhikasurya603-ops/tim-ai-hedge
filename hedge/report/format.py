"""Teks laporan (bahasa Indonesia, angka format Indonesia, HTML Telegram)."""
from __future__ import annotations

import html

from hedge.models import Pick, Sizing

MARKET_NAME = {"IDX": "Saham Indonesia", "US": "Saham US", "CRYPTO": "Crypto"}
TIER_NAME = {"L1": "Lapis 1", "L2": "Lapis 2", "L3": "Lapis 3", "MAJOR": "Majors", "ALT": "Altcoin",
             "MICIN": "Micin"}
STYLE_NAME = {"harian": "Harian", "swing": "Swing", "investasi": "Investasi"}
STANCE_NAME = {"agresif": "agresif 🟢", "normal": "normal 🟡", "bertahan": "bertahan 🔴"}
FLAG_TEXT = {
    "lot_melebihi_risiko": "⚠️ 1 lot melebihi batas risiko; sebaiknya dilewati atau dikecilkan",
    "batas_posisi": "dibatasi maks 20% modal per posisi",
    "batas_micin": "⚠️ batas total micin 10% modal sudah penuh; lewati",
    "dipangkas_batas_micin": "dipangkas karena batas total micin 10% modal",
    "batas_risiko_total": "⚠️ batas total risiko terbuka 8% modal sudah penuh; lewati",
    "dipangkas_batas_risiko": "dipangkas karena batas total risiko terbuka 8% modal",
}


BULAN = ("", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
INTEL_LABEL = {"fakta_resmi": "resmi", "berita": "berita", "rumor": "rumor", "onchain": "on-chain"}


def esc(s: object) -> str:
    return html.escape(str(s), quote=False)


def fmt_link(title: str, url: str | None) -> str:
    if not url or not url.startswith(("https://", "http://")):
        return esc(title)
    return f'<a href="{html.escape(url, quote=True)}">{esc(title)}</a>'


def fmt_day(d) -> str:
    from datetime import date as _date

    if isinstance(d, str):
        d = _date.fromisoformat(d[:10])
    return f"{d.day} {BULAN[d.month]}"


def fmt_num(x: float, decimals: int = 0) -> str:
    s = f"{abs(x):,.{decimals}f}"
    s = s.replace(",", "_").replace(".", ",").replace("_", ".")
    return ("-" if x < 0 else "") + s


def _trim(s: str) -> str:
    if "," in s:
        s = s.rstrip("0").rstrip(",")
    return s


def fmt_price(x: float, ccy: str) -> str:
    if ccy == "USD":
        return f"US${fmt_num(x, 2 if abs(x) >= 1 else 4)}"
    if abs(x) >= 1000:
        return f"Rp{fmt_num(x, 0)}"
    if abs(x) >= 1:
        return f"Rp{_trim(fmt_num(x, 2))}"
    if x == 0:
        return "Rp0"
    digits = 4
    import math
    decimals = max(2, -int(math.floor(math.log10(abs(x)))) + digits - 1)
    return f"Rp{_trim(fmt_num(x, decimals))}"


def fmt_idr(x: float) -> str:
    return f"Rp{fmt_num(round(x), 0)}"


def fmt_rr(rr: float) -> str:
    return f"1:{fmt_num(rr, 1)}"


def fmt_min_rr(x: float) -> str:
    """Rasio minimal tanpa nol berlebih: 2 → "1:2", 2,5 → "1:2,5"."""
    return f"1:{_trim(fmt_num(x, 2))}"


def min_rr_text(rules) -> str:
    """Syarat rasio untung:rugi minimal dari aturan berlaku, mis. "1:2,5, micin 1:3"."""
    return f"{fmt_min_rr(rules.min_rr('L1'))}, micin {fmt_min_rr(rules.min_rr('MICIN'))}"


def fmt_pct(x: float) -> str:
    return f"{_trim(fmt_num(x * 100, 2))}%"


def fmt_signed_pct(x: float, decimals: int = 1) -> str:
    return ("+" if x > 0 else "") + _trim(fmt_num(x, decimals)) + "%"


def fmt_intel_line(it) -> str:
    """Satu baris intel: tanggal, judul bertaut, label; rumor dengan skor kredibilitas."""
    when = it.published_at or it.fetched_at
    line = f"• {fmt_day(when.date()) + ' · ' if when else ''}{fmt_link(it.title, it.source_url)}"
    line += f" ({INTEL_LABEL.get(it.kind, it.kind)}"
    if it.kind == "rumor":
        line += f", skor {fmt_num(it.credibility or 0.0, 2)}"
    return line + ")"


def fmt_catalyst_line(c: dict) -> str:
    sym = f"{esc(c['symbol'])} · " if c.get("symbol") else ""
    line = f"• {fmt_day(str(c['date']))} · {sym}{fmt_link(c['title'], c.get('source_url'))}"
    if c.get("kind") == "unlock":
        pct = (c.get("data") or {}).get("pct_circ")
        line += (" (porsi suplai beredar tidak diketahui)" if pct is None
                 else f" ({_trim(fmt_num(float(pct), 2))}% suplai beredar)")
    return line


def format_rotation(rot) -> list[str]:
    """Seksi Rotasi: kelompok yang paling kuat/lemah relatif terhadap pembandingnya (tanpa AI)."""
    lines = []
    for label, rows in (("Sektor IDX", getattr(rot, "idx", [])), ("Sektor US", getattr(rot, "us", [])),
                        ("Narasi crypto", getattr(rot, "crypto", []))):
        if not rows:
            continue
        rows = sorted(rows, key=lambda r: r.score, reverse=True)
        top = ", ".join(f"{esc(r.name)} ({fmt_signed_pct(r.rel5)})" for r in rows[:3])
        line = f"• {label} menguat: {top}"
        if len(rows) > 4:
            line += "; melemah: " + ", ".join(f"{esc(r.name)} ({fmt_signed_pct(r.rel5)})" for r in rows[-2:])
        lines.append(line)
    return lines


def fmt_big(x: float, prefix: str = "Rp", signed: bool = False) -> str:
    """Angka besar singkat format Indonesia: Rp1,2 M (miliar), Rp350 jt (juta), Rp2 T (triliun)."""
    sign = ("+" if x > 0 else "−" if x < 0 else "") if signed else ("−" if x < 0 else "")
    v = abs(x)
    for div, unit in ((1e12, " T"), (1e9, " M"), (1e6, " jt")):
        if v >= div:
            return f"{sign}{prefix}{_trim(fmt_num(v / div, 1))}{unit}"
    return f"{sign}{prefix}{fmt_num(v, 0)}"


FUNDING_HOT_PCT = 0.03  # funding normal ±0,01% per 8 jam


def format_crypto_mood(m) -> list[str]:
    """Baris seksi suasana pasar crypto; kosong kalau tidak ada angka sama sekali."""
    if m is None:
        return []
    out = []
    if m.fng is not None:
        line = f"• Fear &amp; Greed: {m.fng} ({esc(m.fng_label or '-')})"
        if m.fng_week_ago is not None:
            line += f", seminggu lalu {m.fng_week_ago}"
        out.append(line + " · sumber: alternative.me")
    if m.funding_pct is not None:
        line = f"• Funding BTC (Gate): {fmt_signed_pct(m.funding_pct, 4)} per 8 jam"
        if m.funding_pct >= FUNDING_HOT_PCT:
            line += " — pasar mulai terlalu panas"
        elif m.funding_pct < 0:
            line += " — lebih banyak posisi short"
        out.append(line)
    if m.stable_usd is not None:
        line = f"• Pasokan stablecoin: {fmt_big(m.stable_usd, prefix='US$')}"
        if m.stable_chg_7d_pct is not None:
            line += f", {fmt_signed_pct(m.stable_chg_7d_pct, 1)} dalam 7 hari"
        out.append(line + " (DefiLlama)")
    return out


def format_listing_micin(listings: list[dict], health: dict[str, dict], micin: list[str],
                         boosted: list[str] | None = None) -> list[str]:
    """Seksi Listing & Micin: listing baru 24 jam (status kesehatan dari coin_health) dan micin terpilih hari ini."""
    lines = []
    for r in listings:
        h = health.get(r["symbol"])
        if h is None:
            st = "belum dicek kesehatannya"
        elif h.get("ok"):
            st = "lolos cek kesehatan"
        else:
            st = "tidak lolos cek kesehatan (" + esc("; ".join(h.get("reasons") or [])) + ")"
        status = "sudah bisa dibeli" if r.get("status") == "aktif" else "baru diumumkan"
        name = fmt_link(r["symbol"], r.get("source_url")) if r.get("source_url") else f"<b>{esc(r['symbol'])}</b>"
        lines.append(f"• {name} di {esc(', '.join(r.get('exchanges') or []))}: {status}, {st}")
    if micin:
        lines.append(f"• Micin terpilih: {esc(', '.join(micin))}")
    if boosted:
        lines.append(f"• ⚠️ Sedang dipromosikan berbayar di DexScreener: {esc(', '.join(boosted))}. "
                     "Hype bisa dibeli; jangan jadikan alasan masuk.")
    return lines


def format_whale(signals: list[dict], *, buys: list[tuple[str, float]], sells: list[tuple[str, float]],
                 day: str | None, actors: list[dict] | None = None) -> list[str]:
    """Seksi Whale: sinyal on-chain terkuat 24 jam, pelaku akumulasi/distribusi saham, dan net asing BEI."""
    lines = [f"• {fmt_link(s['title'], s.get('url'))}" + (f" ({esc(s['note'])})" if s.get("note") else "")
             for s in signals]
    for a in actors or []:
        lines.append(f"• {esc(a['text'])} — {fmt_link(a.get('src', 'laporan'), a.get('url'))}")
    if day and (buys or sells):
        parts = []
        if buys:
            parts.append("beli " + ", ".join(f"{esc(sym)} {fmt_big(v, signed=True)}" for sym, v in buys))
        if sells:
            parts.append("jual " + ", ".join(f"{esc(sym)} {fmt_big(v, signed=True)}" for sym, v in sells))
        lines.append(f"• Net asing BEI terbesar {fmt_day(day)}: " + "; ".join(parts))
    return lines


def fmt_units(sizing: Sizing, market: str) -> str:
    if market == "IDX":
        return f"{sizing.lots or 0} lot ({fmt_num(sizing.units, 0)} lembar)"
    unit = "lembar" if market == "US" else "koin"
    return f"{_trim(fmt_num(sizing.units, 6 if sizing.units < 1 else 4))} {unit}"


def fmt_deadline(dt, style: str) -> str:
    """Tenggat rekomendasi dalam tanggal WIB."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    wib = dt.astimezone(ZoneInfo("Asia/Jakarta"))
    base = f"{wib.day} {BULAN[wib.month]} {wib.year}"
    if style == "harian":
        return f"{base} {wib:%H.%M} WIB (harian)"
    if style == "swing":
        return f"{base} (10 hari bursa)"
    return f"{base} (90 hari)"


def format_pick(pick: Pick, sizing: Sizing, *, compact: bool = False) -> str:
    a, lv = pick.asset, pick.levels
    ccy = a.quote_ccy or ("USD" if a.market == "US" else "IDR")
    p = lambda x: fmt_price(x, ccy)  # noqa: E731
    venues = ", ".join(a.venues) if a.venues else "-"
    porsi = f"risiko {fmt_pct(sizing.risk_pct)} modal · {fmt_units(sizing, a.market)} ≈ {fmt_idr(sizing.value)}"
    if sizing.flag:
        porsi += f" · {FLAG_TEXT.get(sizing.flag, sizing.flag)}"
    lines = [
        f"<b>{esc(a.symbol)}</b> · {MARKET_NAME[a.market]} · {TIER_NAME[a.tier]} · {STYLE_NAME[pick.style]}"
        f" · beli di: {esc(venues)}",
        f"Zona masuk: {p(lv.entry_low)}–{p(lv.entry_high)}",
        f"TP1: {p(lv.tp1)} · TP2: {p(lv.tp2)} · SL: {p(lv.sl)} · Rasio {fmt_rr(lv.rr)}",
        f"Keyakinan: {pick.conviction}/10",
        f"Porsi: {porsi}",
    ]
    if pick.expires_at is not None:
        lines.append(f"Tenggat: {esc(fmt_deadline(pick.expires_at, pick.style))}")
    lines.append(f"Tesis: {esc(pick.thesis)}")
    if not compact:
        lines += [
            f"🐂 Bull: {esc(pick.bull)}",
            f"🐻 Bear: {esc(pick.bear)}",
            f"Sumber: {esc('; '.join(pick.sources) or '-')}",
        ]
        if pick.links:
            lines.append("Intel: " + " · ".join(fmt_link(t, u) for t, u in pick.links[:3]))
    return "\n".join(lines)


def format_morning(stance: str, picks_by_market: dict, failures: list[str], sim_equity: float,
                   ai_ok: bool, notes: list[str] | None = None, catalysts: list[dict] | None = None,
                   rotation=None, listings: list[str] | None = None, whale: list[str] | None = None,
                   crypto_mood=None, active_markets: tuple[str, ...] = ("IDX", "US", "CRYPTO"),
                   *, compact: bool = False) -> str:
    out = ["<b>☀️ Laporan Pagi Tim AI</b>", f"Sikap makro: {STANCE_NAME.get(stance, esc(stance))}"]
    if active_markets != ("IDX", "US", "CRYPTO"):
        out.append("<i>Akhir pekan: bursa IDX &amp; US libur, analisis khusus Crypto.</i>")
    if not ai_ok:
        out += ["", "Analisis AI tidak tersedia hari ini, jadi tidak ada rekomendasi."]
    else:
        for market in active_markets:
            out += ["", f"<b>— {MARKET_NAME[market]} —</b>"]
            items = picks_by_market.get(market) or []
            if not items:
                out.append("hari ini tidak ada")
                continue
            for i, (pick, sizing) in enumerate(items):
                if i:
                    out.append("")
                out.append(format_pick(pick, sizing, compact=compact))
    if catalysts:
        out += ["", "<b>📅 Katalis 7 hari ke depan</b>"] + [fmt_catalyst_line(c) for c in catalysts]
    rot_lines = format_rotation(rotation) if rotation is not None else []
    if rot_lines:
        out += ["", "<b>🔄 Rotasi</b> (kinerja relatif 5 hari)"] + rot_lines
    mood_lines = format_crypto_mood(crypto_mood)
    if mood_lines:
        out += ["", "<b>🌡️ Suasana pasar crypto</b>"] + mood_lines
    if listings:
        out += ["", "<b>🆕 Listing &amp; Micin</b> (24 jam terakhir)"] + listings
    if whale:
        out += ["", "<b>🐋 Whale</b>"] + whale
    out += ["", f"📈 Portofolio simulasi: {fmt_idr(sim_equity)}"]
    if notes:
        out += [f"ℹ️ {esc(n)}" for n in notes]
    if failures:
        out += ["", "<b>Sumber yang gagal:</b>"] + [f"• {esc(f)}" for f in failures]
    out += ["", "<i>Bukan nasihat keuangan berlisensi. Keputusan dan eksekusi di tanganmu.</i>"]
    return "\n".join(out)
