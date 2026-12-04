"""Whale Tracker: jejak pemain besar per aset, tanpa AI.

- Saham Indo: arus bersih investor asing 1, 5, dan 20 hari bursa (ringkasan perdagangan harian BEI),
  lonjakan volume, dan laporan perubahan kepemilikan dari intel BEI/KSEI.
- Saham US: Form 4 orang dalam 90 hari (beli/jual di pasar), 13D/13G terbaru, dan 13F (hanya dari daftar
  manajer tetap; bila tidak ada, ditulis "tidak ada data 13F").
- Crypto: sinyal on-chain 7 hari dan pembelian dompet smart money.

Hasilnya dipakai agent teknikal dan CIO (rapat pagi dan /cek) dan ditampilkan di seksi "Whale" /cek.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from hedge.data import derivatives, etf_flows
from hedge.intel import official
from hedge.intel.importance import _form4_trade
from hedge.onchain import labels
from hedge.report.format import fmt_big as _short
from hedge.report.format import BULAN, _trim, esc, fmt_idr, fmt_link, fmt_num, fmt_signed_pct
from hedge.store import db

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
SUMMARY_PATH = "/primary/TradingSummary/GetStockSummary"
WINDOWS = (1, 5, 20)
LOOKBACK_WEEKDAYS = 30  # libur bursa: cari 20 hari bursa dalam 30 hari kerja terakhir
VOLUME_SPIKE = 2.0
SETTING_PREFIX = "idx_flow_"
_MEM: dict[date, dict[str, "ForeignFlow"]] = {}
RETRY_AFTER_S = 600  # setelah BEI gagal/diblokir, jangan coba lagi selama 10 menit (satu job)
_FAILED_AT: float | None = None


@dataclass
class ForeignFlow:
    net_value_idr: float
    buy: float  # nilai beli asing (Rp)
    sell: float  # nilai jual asing (Rp)
    volume: float = 0.0  # volume total hari itu (lembar)


@dataclass
class WhaleView:
    market: str
    symbol: str
    lines: list[str] = field(default_factory=list)  # teks Telegram (HTML aman)
    data: dict = field(default_factory=dict)  # ringkasan untuk agent AI

    @property
    def empty(self) -> bool:
        return not self.data


# ---------- saham Indo ----------

def _parse_summary(data: dict) -> dict[str, ForeignFlow]:
    out: dict[str, ForeignFlow] = {}
    for r in data.get("data") or []:
        code = (r.get("StockCode") or "").strip().upper()
        if not code:
            continue
        vol = float(r.get("Volume") or 0)
        value = float(r.get("Value") or 0)
        px = value / vol if vol > 0 and value > 0 else float(r.get("Close") or 0)  # harga rata-rata hari itu
        fb = float(r.get("ForeignBuy") or 0) * px  # kolom foreign BEI dalam lembar
        fs = float(r.get("ForeignSell") or 0) * px
        out[code] = ForeignFlow(net_value_idr=fb - fs, buy=fb, sell=fs, volume=vol)
    return out


def _wib_today() -> date:
    return datetime.now(WIB).date()


def idx_foreign_flow(d: date, *, save: bool = True) -> dict[str, ForeignFlow]:
    """Arus asing per saham pada tanggal `d` (dict kosong untuk hari libur). Gagal → {} + peringatan di log.

    Hari yang sudah lewat disimpan di settings (`idx_flow_YYYYMMDD`) supaya tidak diunduh ulang."""
    if d in _MEM:
        return _MEM[d]
    key = f"{SETTING_PREFIX}{d:%Y%m%d}"
    try:
        stored = db.get_setting(key)
    except Exception as e:  # noqa: BLE001  (DB gangguan: ambil langsung dari BEI)
        log.info("Cache arus asing tidak terbaca: %s", type(e).__name__)
        stored = None
    if isinstance(stored, dict):
        flows = {s: ForeignFlow(v[0] - v[1], v[0], v[1], v[2]) for s, v in stored.items()}
        _MEM[d] = flows
        return flows
    global _FAILED_AT
    if _FAILED_AT is not None and time.monotonic() - _FAILED_AT < RETRY_AFTER_S:
        return {}
    try:
        with httpx.Client(follow_redirects=True) as client:
            data = official._idx_get(client, SUMMARY_PATH, {"length": 9999, "start": 0, "date": f"{d:%Y%m%d}"})
        if not isinstance(data, dict) or "data" not in data:
            raise ValueError("format ringkasan BEI berubah")
        flows = _parse_summary(data)
    except Exception as e:  # noqa: BLE001  (diblokir, jaringan, format berubah)
        log.warning("Arus asing BEI gagal: %s", type(e).__name__)
        _FAILED_AT = time.monotonic()
        return {}
    if d < _wib_today():  # hari bursa yang sudah selesai: simpan
        _MEM[d] = flows
        if save:
            try:
                db.set_setting(key, {s: [round(f.buy), round(f.sell), round(f.volume)] for s, f in flows.items()
                                     if f.volume > 0 or f.buy or f.sell})
            except Exception as e:  # noqa: BLE001
                log.info("Cache arus asing tidak tersimpan: %s", type(e).__name__)
    return flows


def _trading_days(symbol: str, now: datetime, save: bool) -> list[ForeignFlow]:
    """Arus asing `symbol` untuk 20 hari bursa terakhir (terbaru dulu)."""
    out: list[ForeignFlow] = []
    d = now.astimezone(WIB).date()
    tried = 0
    while len(out) < max(WINDOWS) and tried < LOOKBACK_WEEKDAYS:
        if d.weekday() < 5:
            tried += 1
            flows = idx_foreign_flow(d, save=save)
            if flows and symbol in flows:
                out.append(flows[symbol])
        d -= timedelta(days=1)
    return out


def top_foreign(now: datetime, n: int = 3, *, save: bool = True) -> tuple[str | None, list, list]:
    """Net asing terbesar (beli dan jual) di hari bursa terakhir yang sudah selesai (sebelum hari ini, WIB).

    Return (tanggal ISO | None, [(kode, net Rp)] beli terbesar, [(kode, net Rp)] jual terbesar)."""
    d = now.astimezone(WIB).date() - timedelta(days=1)
    for _ in range(7):
        if d.weekday() < 5:
            flows = idx_foreign_flow(d, save=save)
            if flows:
                ranked = sorted(flows.items(), key=lambda kv: kv[1].net_value_idr)
                buys = [(s, f.net_value_idr) for s, f in reversed(ranked) if f.net_value_idr > 0][:n]
                sells = [(s, f.net_value_idr) for s, f in ranked if f.net_value_idr < 0][:n]
                return d.isoformat(), buys, sells
        d -= timedelta(days=1)
    return None, [], []


def _ownership(symbol: str, days: int = 30) -> list:
    items = db.intel_for("IDX", symbol, days=days)
    return [it for it in items if (it.data or {}).get("jenis") == "kepemilikan"]


def idx_whale_view(symbol: str, *, now: datetime | None = None, save: bool = True) -> WhaleView:
    now = now or datetime.now(timezone.utc)
    sym = symbol.upper()
    v = WhaleView("IDX", sym)
    days = _trading_days(sym, now, save)
    if days:
        nets = {n: sum(f.net_value_idr for f in days[:n]) for n in WINDOWS if len(days) >= n}
        for n, x in nets.items():
            v.data[f"asing_net_{n}h"] = round(x)
        vols = [f.volume for f in days[:20] if f.volume > 0]
        if days[0].volume > 0 and len(vols) >= 5:
            v.data["rasio_volume"] = round(days[0].volume / (sum(vols) / len(vols)), 2)
        parts = [f"{n} hari {_short(x, signed=True)}" for n, x in nets.items()]
        trend = "beli" if nets.get(5, nets.get(1, 0)) >= 0 else "jual"
        v.lines.append(f"Asing net {trend}: {' · '.join(parts)}")
        rv = v.data.get("rasio_volume")
        if rv is not None:
            spike = " (lonjakan volume)" if rv >= VOLUME_SPIKE else ""
            v.lines.append(f"Volume terakhir {fmt_num(rv, 1)}× rata-rata 20 hari{spike}")
    else:
        v.lines.append("Arus asing: data BEI tidak tersedia saat ini")
    try:
        own = _ownership(sym)
    except Exception as e:  # noqa: BLE001
        log.info("Intel kepemilikan gagal: %s", type(e).__name__)
        own = []
    if own:
        v.data["kepemilikan"] = [_own_data(it) for it in own[:3]]
        v.lines.append("Perubahan kepemilikan &gt; 1%: " + "; ".join(_own_text(it) for it in own[:3]))
    return v


def _pct(x: float) -> str:
    return _trim(fmt_num(x, 2)) + "%"


def _own_data(it):
    d = it.data or {}
    if "setelah_pct" not in d:
        return it.title
    return {"judul": it.title, **{k: v for k, v in d.items() if k != "jenis" and v is not None}}


def _own_text(it) -> str:
    """Isi laporan KSEI kalau PDF sudah diurai, kalau belum cukup judul pengumuman."""
    d = it.data or {}
    if "setelah_pct" not in d:
        return fmt_link(it.title, it.source_url)
    who = esc(d.get("pemilik") or "pemegang saham")
    if d.get("direksi_komisaris"):
        who += f" ({esc(d.get('jabatan') or 'direksi/komisaris')})"
    pct = (f"{_pct(d['sebelum_pct'])} → " if d.get("sebelum_pct") is not None else "") + _pct(d["setelah_pct"])
    delta = d.get("perubahan_lembar")
    detail = ""
    if delta:
        side = "beli" if delta > 0 else "jual"
        avg = d.get(f"harga_rata_{side}")
        detail = (f", {'tambah' if delta > 0 else 'kurangi'} {_short(abs(delta), prefix='')} lembar"
                  + (f" (rata-rata {side} {fmt_idr(avg)})" if avg else ""))
    return f"{who}: {pct}{detail} {fmt_link('[laporan]', it.source_url)}"


# ---------- saham US ----------

def _form(it) -> str:
    return str((it.data or {}).get("form") or "").upper().removesuffix("/A")


def _yf_holders(sym: str):
    import yfinance as yf

    t = yf.Ticker(sym)
    return t.institutional_holders, t.major_holders


def _institutions(sym: str) -> dict | None:
    """Ringkasan pemegang institusi dari Yahoo (diolah dari laporan 13F). None kalau tidak ada data."""
    ih, mh = _yf_holders(sym)
    out: dict = {}
    if mh is not None and not mh.empty and "Value" in mh.columns:
        m = mh["Value"].to_dict()
        if m.get("institutionsPercentHeld") is not None:
            out["institusi_pct"] = round(float(m["institutionsPercentHeld"]) * 100, 2)
        if m.get("institutionsCount") is not None:
            out["jumlah_institusi"] = int(m["institutionsCount"])
        if m.get("insidersPercentHeld") is not None:
            out["orang_dalam_pct"] = round(float(m["insidersPercentHeld"]) * 100, 2)
    if ih is not None and not ih.empty:
        def row(r) -> dict:
            return {"nama": str(r["Holder"]), "porsi_pct": round(float(r["pctHeld"]) * 100, 2),
                    "ubah_pct": round(float(r["pctChange"]) * 100, 2)}

        rows = [row(r) for _, r in ih.iterrows()]
        out["terbesar"] = rows[:5]
        up = max(rows, key=lambda x: x["ubah_pct"])
        down = min(rows, key=lambda x: x["ubah_pct"])
        if up["ubah_pct"] > 0:
            out["tambah_terbesar"] = up
        if down["ubah_pct"] < 0:
            out["kurang_terbesar"] = down
        out["per_tanggal"] = _pd_date(ih["Date Reported"].max())
    return out or None


def _pd_date(x) -> str | None:
    try:
        return x.date().isoformat()
    except AttributeError:
        return None


def _institution_lines(d: dict) -> list[str]:
    head = "Institusi (13F"
    if d.get("per_tanggal"):
        y, mo, dd = (int(p) for p in d["per_tanggal"].split("-"))
        head += f", per {dd} {BULAN[mo]} {y}"
    head += "): "
    parts = []
    if d.get("institusi_pct") is not None:
        s = f"{_trim(fmt_num(d['institusi_pct'], 2))}% saham dipegang"
        if d.get("jumlah_institusi"):
            s += f" {fmt_num(d['jumlah_institusi'])} institusi"
        parts.append(s)
    if d.get("orang_dalam_pct") is not None:
        parts.append(f"orang dalam {_trim(fmt_num(d['orang_dalam_pct'], 2))}%")
    lines = [head + " · ".join(parts)] if parts else []
    if d.get("terbesar"):
        lines.append("Terbesar: " + ", ".join(f"{esc(r['nama'])} {_trim(fmt_num(r['porsi_pct'], 2))}%"
                                              for r in d["terbesar"][:3]))
    moves = []
    if d.get("tambah_terbesar"):
        r = d["tambah_terbesar"]
        moves.append(f"Penambahan terbesar: {esc(r['nama'])} {fmt_signed_pct(r['ubah_pct'], 2)}")
    if d.get("kurang_terbesar"):
        r = d["kurang_terbesar"]
        moves.append(f"Pengurangan terbesar: {esc(r['nama'])} {fmt_signed_pct(r['ubah_pct'], 2)}")
    if moves:
        lines.append(" · ".join(moves) + " (perubahan jumlah saham dibanding laporan sebelumnya)")
    return lines


def us_whale_view(symbol: str, *, now: datetime | None = None) -> WhaleView:
    sym = symbol.upper()
    v = WhaleView("US", sym)
    items = db.intel_for("US", sym, days=90)
    buy = sell = 0.0
    nb = ns = 0
    for it in items:
        if _form(it) != "4":
            continue
        b, s = _form4_trade(it.data)
        buy += b
        sell += s
        nb += 1 if b > 0 else 0
        ns += 1 if s > 0 else 0
    v.data["form4_90h"] = {"beli_usd": round(buy), "jual_usd": round(sell), "bersih_usd": round(buy - sell),
                           "transaksi_beli": nb, "transaksi_jual": ns}
    if nb or ns:
        v.lines.append(f"Orang dalam (Form 4, 90 hari): beli {_short(buy, 'US$')} ({nb}×) · jual "
                       f"{_short(sell, 'US$')} ({ns}×) · bersih {_short(buy - sell, 'US$', signed=True)}")
    else:
        v.lines.append("Orang dalam (Form 4, 90 hari): tidak ada beli/jual di pasar")
    big = [it for it in items if any(k in _form(it) for k in ("13D", "13G"))]
    if big:
        v.data["13d_13g"] = [it.title for it in big[:3]]
        v.lines.append("Pemegang besar (13D/13G): " + "; ".join(fmt_link(it.title, it.source_url) for it in big[:3]))
    try:
        inst = _institutions(sym)
    except Exception as e:  # noqa: BLE001 - Yahoo gagal: seksi lain tetap jalan
        log.info("Pemegang institusi gagal: %s", type(e).__name__)
        inst = None
    if inst:
        v.data["institusi"] = inst
        v.lines += _institution_lines(inst)
    f13 = [it for it in items if _form(it) == "13F-HR"]
    if f13:
        v.data["13f"] = [it.title for it in f13[:3]]
        v.lines.append("13F: " + "; ".join(fmt_link(it.title, it.source_url) for it in f13[:3]))
    elif not inst:
        v.lines.append("13F: tidak ada data 13F")
    return v


# ---------- crypto ----------

def crypto_whale_view(symbol: str, *, now: datetime | None = None) -> WhaleView:
    now = now or datetime.now(timezone.utc)
    sym = symbol.upper()
    v = WhaleView("CRYPTO", sym)
    sig = [it for it in db.intel_for("CRYPTO", sym, days=7) if it.kind == "onchain"]
    if sig:
        v.data["sinyal_onchain_7h"] = [it.title for it in sig[:5]]
        v.lines.append("Sinyal on-chain 7 hari: " + "; ".join(fmt_link(it.title, it.source_url) for it in sig[:5]))
    else:
        v.lines.append("Sinyal on-chain 7 hari: tidak ada")
    rows = db.activity(sym, now - timedelta(days=7))
    smart = {(r["chain"], r["address"]) for r in rows
             if r.get("direction") == "beli" and labels.label_of(r["chain"], r["address"]) == "smart_money"}
    v.data["smart_money_beli_7h"] = len(smart)
    v.lines.append(f"Smart money: {len(smart)} dompet membeli dalam 7 hari" if smart
                   else "Smart money: belum ada pembelian tercatat dalam 7 hari")
    try:
        d = derivatives.snapshot(sym)
    except Exception as e:  # noqa: BLE001 - Gate gagal: seksi lain tetap jalan
        log.info("Derivatif Gate gagal: %s", type(e).__name__)
        v.lines.append("Derivatif: data Gate gagal")
    else:
        if d is not None:
            v.data["derivatif"] = derivatives.as_dict(d)
            v.lines += derivatives.lines(d)
    try:
        etf = etf_flows.snapshot(sym)
    except Exception as e:  # noqa: BLE001 - Farside gagal/diblokir: seksi lain tetap jalan
        log.info("ETF Farside gagal: %s", type(e).__name__)
        v.lines.append("ETF spot: data Farside gagal")
    else:
        if etf is not None:
            v.data["etf_spot_as"] = etf
            v.lines += etf_flows.lines(sym, etf)
    return v


def whale_view(market: str, symbol: str, *, now: datetime | None = None, save: bool = True) -> WhaleView | None:
    """Whale view sesuai pasar; gagal → None (dicatat di log, tanpa simbol)."""
    try:
        if market == "IDX":
            return idx_whale_view(symbol, now=now, save=save)
        if market == "US":
            return us_whale_view(symbol, now=now)
        if market == "CRYPTO":
            return crypto_whale_view(symbol, now=now)
    except Exception as e:  # noqa: BLE001
        log.warning("Whale view gagal: %s", type(e).__name__)
    return None


def whale_lines(view: WhaleView | None) -> list[str]:
    if view is None:
        return ["<b>Whale</b>: data tidak tersedia saat ini"]
    return ["<b>Whale</b>"] + [f"• {ln}" for ln in view.lines]

