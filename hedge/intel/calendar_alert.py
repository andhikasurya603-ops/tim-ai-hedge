"""Pengingat kalender di briefing malam: acara malam ini sampai lusa, tiap acara diingatkan sekali.

- Makro dunia: kalender ForexFactory minggu ini (gratis, tanpa kunci; hanya dampak tinggi untuk AS, Eropa,
  Tiongkok, Jepang, Inggris). Cadangan: `data/macro_calendar.csv` (FOMC).
- Indonesia: BI-Rate dan inflasi BPS (`load_macro_calendar`), aksi korporasi emiten pantauanmu (posisi,
  rekomendasi terbuka, tesis, shortlist), plus dividen/IPO/aksi korporasi lain emiten mana pun (maks 5).
- Aset pantauan lain (saham US, crypto): katalis terjadwalnya.

Sentimen = perkiraan dampak sebelum angka keluar: dividen dan listing positif, unlock token negatif (aturan kode);
acara lain dinilai satu panggilan AI dari perkiraan vs angka sebelumnya dan berita; tanpa dasar "belum diketahui".
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field

from hedge.agents.llm import LLMUnavailable, ask_json
from hedge.report.format import BULAN, esc, fmt_link

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
FF_SOURCE = "Kalender makro dunia (ForexFactory)"
FLAGS = {"USD": "🇺🇸", "EUR": "🇪🇺", "CNY": "🇨🇳", "JPY": "🇯🇵", "GBP": "🇬🇧"}
DAYS_AHEAD = 2
EXTRA_IDX_KINDS = {"dividen", "ipo", "lainnya"}
EXTRA_IDX_MAX = 5
CODE_SENTIMENT = {"dividen": ("positif", "pembagian dividen"), "listing": ("positif", "listing di exchange baru"),
                  "unlock": ("negatif", "token baru masuk peredaran")}
LABEL = {"positif": "🟢 positif", "negatif": "🔴 negatif", "belum_diketahui": "⚪ belum diketahui"}
HARI = ("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
SECTIONS = (("dunia", "🌍 Makro dunia"), ("indonesia", "🇮🇩 Indonesia"), ("pantau", "📌 Aset pantauanmu"))
NEWS_MAX = 20


class EventView(BaseModel):
    id: int
    nama: str = ""
    sentimen: Literal["positif", "negatif", "belum_diketahui"] = "belum_diketahui"
    alasan: str = ""


class EventViews(BaseModel):
    events: list[EventView] = Field(default_factory=list)


@dataclass
class Event:
    day: date
    time: str | None
    section: str
    title: str
    kind: str = "makro"
    symbol: str | None = None
    flag: str = ""
    forecast: str = ""
    previous: str = ""
    url: str | None = None
    name: str = ""
    sentiment: str = "belum_diketahui"
    reason: str = ""

    @property
    def key(self) -> str:
        return f"{self.day.isoformat()}|{self.section}|{self.symbol or ''}|{self.title}"


# ---------- sumber (diganti di tes) ----------

def _ff_json() -> list[dict]:
    r = httpx.get(FF_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=20, follow_redirects=True)
    r.raise_for_status()
    return r.json()


def _macro(today: date, days: int) -> list:
    from hedge.intel.catalysts import load_macro_calendar

    return load_macro_calendar(today, days)


def _catalysts(d1: date, d2: date) -> list[dict]:
    from hedge.store import db

    return db.catalysts_between(d1, d2)


def _focus() -> set[tuple[str, str]]:
    from hedge.store import db

    keys = set(db.open_keys()) | set(db.user_position_keys()) | set(db.thesis_keys())
    try:
        keys |= {tuple(k) for k in db.get_setting("shortlist_today") or []}
    except Exception:  # noqa: BLE001
        pass
    return keys


def _news() -> list[str]:
    from hedge.store import db

    items = [it for it in db.recent_intel(72) if it.kind in ("berita", "fakta_resmi")
             and it.importance in ("tinggi", "sedang")]
    items.sort(key=lambda it: (bool(it.assets), it.importance != "tinggi"))  # kabar umum (makro) dulu
    return [it.title for it in items[:NEWS_MAX]]


def _ask(payload: dict) -> EventViews:
    from hedge.agents.roles import load_prompt

    return ask_json(load_prompt("calendar"), json.dumps(payload, ensure_ascii=False, default=str), EventViews)


# ---------- kumpulkan ----------

def _world(now: datetime, end: date) -> list[Event]:
    out = []
    for r in _ff_json():
        if r.get("impact") != "High" or r.get("country") not in FLAGS:
            continue
        try:
            when = datetime.fromisoformat(r["date"]).astimezone(WIB)
        except (KeyError, ValueError):
            continue
        if when < now or when.date() > end:
            continue
        out.append(Event(day=when.date(), time=when.strftime("%H.%M"), section="dunia", title=str(r["title"]),
                         flag=FLAGS[r["country"]], forecast=str(r.get("forecast") or ""),
                         previous=str(r.get("previous") or ""), url="https://www.forexfactory.com/calendar"))
    return out


def collect(now: datetime, failures: list[str] | None = None) -> list[Event]:
    local = now.astimezone(WIB)
    today, end = local.date(), local.date() + timedelta(days=DAYS_AHEAD)
    events: list[Event] = []
    try:
        events += _world(local, end)
    except Exception as e:  # noqa: BLE001 - ForexFactory gagal: FOMC dari CSV tetap tampil
        log.warning("%s gagal: %s", FF_SOURCE, type(e).__name__)
        if failures is not None:
            failures.append(FF_SOURCE)
    rate_days = {e.day for e in events if "funds rate" in e.title.lower() or "fomc" in e.title.lower()}
    for c in _macro(today, DAYS_AHEAD):
        if c.kind == "fomc" and c.date in rate_days:
            continue
        events.append(Event(day=c.date, time=None, section="dunia" if c.market == "US" else "indonesia",
                            title=c.title, kind=c.kind, flag="🇺🇸" if c.market == "US" else "", url=c.source_url))
    focus = _focus()
    extra = 0
    for r in _catalysts(today, end):
        sym, market, kind = r.get("symbol"), r.get("market"), r.get("kind")
        if not sym:
            continue  # makro dari DB: sudah dari CSV
        mine = (market, sym) in focus
        if market == "IDX" and not mine:
            if kind not in EXTRA_IDX_KINDS or extra >= EXTRA_IDX_MAX:
                continue
            extra += 1
        elif market != "IDX" and not mine:
            continue
        events.append(Event(day=date.fromisoformat(str(r["date"])[:10]), time=None,
                            section="indonesia" if market == "IDX" else "pantau", title=str(r["title"]), kind=kind,
                            symbol=sym, url=r.get("source_url")))
    seen, uniq = set(), []
    for e in events:
        if e.key not in seen:
            seen.add(e.key)
            uniq.append(e)
    return sorted(uniq, key=lambda e: (e.day, e.time or "", e.section, e.title))


# ---------- sentimen ----------

def judge(events: list[Event], failures: list[str] | None = None) -> None:
    from hedge.agents import budget

    ask = []
    for e in events:
        if e.kind in CODE_SENTIMENT:
            e.sentiment, e.reason = CODE_SENTIMENT[e.kind]
        else:
            ask.append(e)
    if not ask:
        return
    payload = {"acara": [{"id": i, "judul": e.title, "tanggal": e.day.isoformat(), "jam_wib": e.time,
                          "negara_atau_pasar": e.flag or e.section, "kode": e.symbol, "perkiraan": id_num(e.forecast) or None,
                          "sebelumnya": id_num(e.previous) or None} for i, e in enumerate(ask)],
               "berita_terbaru": _news_safe()}
    try:
        res = _ask(payload)
    except (LLMUnavailable, budget.BudgetExhausted) as e:
        log.info("Sentimen kalender tanpa AI: %s", type(e).__name__)
        if failures is not None:
            failures.append("Sentimen kalender (AI tidak tersedia)")
        return
    for v in res.events:
        if 0 <= v.id < len(ask):
            ev = ask[v.id]
            ev.name, ev.sentiment, ev.reason = v.nama.strip(), v.sentimen, v.alasan.strip()


def _news_safe() -> list[str]:
    try:
        return _news()
    except Exception as e:  # noqa: BLE001
        log.info("Berita untuk kalender gagal: %s", type(e).__name__)
        return []


# ---------- teks ----------

UNITS = {"K": " rb", "M": " jt", "B": " M", "T": " T"}


def id_num(s: str) -> str:
    """Angka ForexFactory (format Inggris) ke format Indonesia: 0.3% -> 0,3%, 92K -> 92 rb, 2.1B -> 2,1 M."""
    s = re.sub(r"(?<=\d)\.(?=\d)", ",", s.strip())
    return re.sub(r"(?<=\d)([KMBT])(?![A-Za-z])", lambda m: UNITS[m.group(1)], s)

def _day(d: date) -> str:
    return f"{HARI[d.weekday()]} {d.day} {BULAN[d.month]}"


def _line(e: Event) -> str:
    when = _day(e.day) + (f" {e.time} WIB" if e.time else "")
    who = f"{e.flag} " if e.flag else ""
    sym = f"{esc(e.symbol)} · " if e.symbol else ""
    name = e.name or e.title
    line = f"• {when} · {who}{sym}{fmt_link(name, e.url)}"
    nums = [x for x in (f"perkiraan {id_num(e.forecast)}" if e.forecast else "",
                        f"sebelumnya {id_num(e.previous)}" if e.previous else "") if x]
    if nums:
        line += f" ({esc(' · '.join(nums))})"
    line += f" — {LABEL.get(e.sentiment, LABEL['belum_diketahui'])}"
    if e.reason:
        line += f": {esc(e.reason)}"
    return line


def build(now: datetime, *, reminded: set[str] | None = None,
          failures: list[str] | None = None) -> tuple[str | None, list[str]]:
    """(teks pesan atau None kalau tidak ada acara baru, kunci acara yang disebut)."""
    reminded = reminded or set()
    events = [e for e in collect(now, failures) if e.key not in reminded]
    if not events:
        return None, []
    judge(events, failures)
    local = now.astimezone(WIB).date()
    out = [f"⏰ <b>Pengingat kalender</b> · malam ini s/d {_day(local + timedelta(days=DAYS_AHEAD))}"]
    for sec, title in SECTIONS:
        lines = [_line(e) for e in events if e.section == sec]
        if lines:
            out += ["", f"<b>{title}</b>", *lines]
    out += ["", "<i>Sentimen = perkiraan dampak sebelum angka keluar, bukan kepastian. "
                "Makro dunia: ForexFactory (jam WIB).</i>"]
    return "\n".join(out), [e.key for e in events]
