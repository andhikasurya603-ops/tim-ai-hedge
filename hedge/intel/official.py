"""Kolektor sumber resmi: keterbukaan informasi & pengumuman BEI, filing SEC, pengumuman listing exchange.

Semua item berlabel `fakta_resmi` dan menautkan dokumen aslinya.
BEI: HANYA sumber resmi BEI (JSON idx.id / idx.co.id, lalu relai gratis ke domain yang sama).
Berita media tidak pernah dipakai sebagai pengganti.

Cadangan manual dari laptop (IP rumahan):  python -m hedge.intel.official --backfill
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx

from hedge.intel.normalize import IntelItem

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
NY = ZoneInfo("America/New_York")
BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/130.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "id-ID,id;q=0.9,en;q=0.8",
    "Referer": "https://www.idx.co.id/id/perusahaan-tercatat/keterbukaan-informasi/",
}
BACKFILL_MAX = timedelta(days=7)
BACKFILL_OVERLAP = timedelta(hours=1)  # item yang terbit terlambat di sekitar kursor tetap tertangkap (dedup lewat hash)
ALERT_EVERY = timedelta(hours=6)
SOURCE_NAME = {"bei": "BEI (keterbukaan informasi)", "sec": "SEC EDGAR", "kucoin": "Pengumuman KuCoin",
               "listing": "Daftar koin exchange lokal"}


# ---------- status (settings DB) & pelaporan kegagalan ----------

class StateBackend(Protocol):
    def get(self, key: str) -> Any: ...
    def set(self, key: str, value: Any) -> None: ...
    def send(self, text: str) -> None: ...
    def run(self, job: str, ok: bool, error: str | None) -> None: ...


class _DbState:
    def get(self, key: str) -> Any:
        from hedge.store import db

        return db.get_setting(key)

    def set(self, key: str, value: Any) -> None:
        from hedge.store import db

        db.set_setting(key, value)

    def send(self, text: str) -> None:
        from hedge.notify import telegram

        telegram.send(text)

    def run(self, job: str, ok: bool, error: str | None) -> None:
        from hedge.store import db

        db.run_finish(db.run_start(job), ok, error)


class ReadOnlyState:
    """Untuk dry run: membaca status asli, tapi tidak menulis, tidak mencatat runs, dan tidak mengirim Telegram."""

    def __init__(self, inner: StateBackend):
        self.inner = inner

    def get(self, key: str) -> Any:
        return self.inner.get(key)

    def set(self, key: str, value: Any) -> None:
        log.info("Dry run: status %s tidak disimpan", key)

    def send(self, text: str) -> None:
        log.info("Dry run: peringatan tidak dikirim")

    def run(self, job: str, ok: bool, error: str | None) -> None:
        pass


STATE: StateBackend = _DbState()


def _sleep(sec: float) -> None:
    time.sleep(sec)


def _get_map(key: str) -> dict:
    try:
        v = STATE.get(key)
    except Exception as e:  # noqa: BLE001
        log.warning("Baca %s gagal: %s", key, type(e).__name__)
        return {}
    return v if isinstance(v, dict) else {}


def _set_map(key: str, sub: str, value: Any) -> None:
    m = _get_map(key)
    m[sub] = value
    try:
        STATE.set(key, m)
    except Exception as e:  # noqa: BLE001
        log.warning("Simpan %s gagal: %s", key, type(e).__name__)


def report_failure(source: str, message: str, now: datetime | None = None) -> None:
    """Catat ke `runs` tiap kali; kirim Telegram maks sekali per 6 jam per sumber."""
    now = now or datetime.now(timezone.utc)
    log.warning("Sumber %s gagal: %s", source, message)
    try:
        STATE.run(f"intel:{source}", False, message[:500])
    except Exception as e:  # noqa: BLE001
        log.warning("Catat runs gagal: %s", type(e).__name__)
    last = _get_map("intel_fail_alert").get(source)
    if last and now - datetime.fromisoformat(last) < ALERT_EVERY:
        return
    from hedge.report.format import esc

    try:
        STATE.send(f"⚠️ Sumber intel {esc(SOURCE_NAME.get(source, source))} gagal: {esc(message[:300])}. "
                   "Kolektor terus mencoba tiap 30 menit.")
    except Exception as e:  # noqa: BLE001
        log.warning("Kirim peringatan gagal: %s", type(e).__name__)
        return
    _set_map("intel_fail_alert", source, now.isoformat())


def backfill_since(source: str, now: datetime) -> datetime:
    """Tarik sejak keberhasilan terakhir, maksimal 7 hari ke belakang."""
    last = _get_map("intel_last_ok").get(source)
    floor = now - BACKFILL_MAX
    if not last:
        return floor
    return max(datetime.fromisoformat(last) - BACKFILL_OVERLAP, floor)


def mark_ok(source: str, now: datetime) -> None:
    _set_map("intel_last_ok", source, now.isoformat())


# ---------- BEI ----------

IDX_HOSTS = ("https://www.idx.id", "https://www.idx.co.id")
IDX_ANN_PATH = "/primary/ListedCompany/GetAnnouncement"
IDX_PAGE = 100
IDX_MAX_PAGES = 30  # 3.000 pengumuman: cukup untuk isi ulang 7 hari
IDX_FALLBACK_URL = "https://www.idx.co.id/id/perusahaan-tercatat/keterbukaan-informasi/"
RELAY_HOSTS = {"www.idx.co.id", "idx.co.id", "www.idx.id", "idx.id"}


class Blocked(RuntimeError):
    pass


def _relays() -> list[tuple[str, str]]:
    secret = os.environ.get("IDX_RELAY_SECRET", "")
    urls = [u.strip() for u in os.environ.get("IDX_RELAY_URLS", "").split(",") if u.strip()]
    return [(u, secret) for u in urls] if secret else []


def _json_or_none(r: httpx.Response) -> Any:
    if r.status_code != 200:
        return None
    try:
        return r.json()
    except ValueError:
        return None  # halaman tantangan Cloudflare, bukan JSON


def _idx_get(client: httpx.Client, path: str, params: dict) -> Any:
    """Langsung ke idx.id/idx.co.id, lalu lewat relai. Raise Blocked kalau semua jalur gagal."""
    errors = []
    for host in IDX_HOSTS:
        try:
            data = _json_or_none(client.get(host + path, params=params, headers=BROWSER, timeout=30))
            if data is not None:
                return data
            errors.append(f"{httpx.URL(host).host}: diblokir")
        except httpx.HTTPError as e:
            errors.append(f"{httpx.URL(host).host}: {type(e).__name__}")
        _sleep(1.0)
    for relay, secret in _relays():
        target = str(httpx.URL(IDX_HOSTS[0] + path, params=params))
        if httpx.URL(target).host not in RELAY_HOSTS:
            continue
        try:
            data = _json_or_none(client.get(relay, params={"url": target}, headers={"x-relay-secret": secret},
                                            timeout=40))
            if data is not None:
                return data
            errors.append(f"relai {httpx.URL(relay).host}: gagal")
        except httpx.HTTPError as e:
            errors.append(f"relai {httpx.URL(relay).host}: {type(e).__name__}")
    raise Blocked("; ".join(errors) or "tidak ada jalur")


def _idx_time(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.split(".")[0])
    except ValueError:
        return None
    return (dt.replace(tzinfo=WIB) if dt.tzinfo is None else dt).astimezone(timezone.utc)


def _idx_kind(title: str) -> dict | None:
    t = title.lower()
    if "kepemilikan" in t or "1%" in t or "ksei" in t:
        return {"jenis": "kepemilikan"}
    if "suspensi" in t or "penghentian sementara" in t:
        return {"jenis": "suspensi"}
    if "pencabutan" in t and ("suspensi" in t or "penghentian" in t):
        return {"jenis": "buka_suspensi"}
    if "delisting" in t or "penghapusan pencatatan" in t:
        return {"jenis": "delisting"}
    return None


def parse_idx_announcements(data: dict) -> list[IntelItem]:
    out: list[IntelItem] = []
    for rep in data.get("Replies") or []:
        p = rep.get("pengumuman") or {}
        code = (p.get("Kode_Emiten") or "").strip().upper()
        title = re.sub(r"\s+", " ", (p.get("JudulPengumuman") or p.get("PerihalPengumuman") or "").strip())
        if not title:
            continue
        atts = rep.get("attachments") or []
        main = [a for a in atts if not a.get("IsAttachment")] or atts
        url = (main[0].get("FullSavePath") if main else None) or \
            f"{IDX_FALLBACK_URL}?no={p.get('NoPengumuman') or p.get('Id2') or title}"
        assets = [("IDX", code)] if re.fullmatch(r"[A-Z]{4}", code) else []
        out.append(IntelItem(
            kind="fakta_resmi", source="bei", source_market="IDX", source_url=url,
            title=f"{code}: {title}" if assets else title, summary=p.get("PerihalPengumuman") or "",
            published_at=_idx_time(p.get("TglPengumuman")), assets=assets, data=_idx_kind(title),
        ))
    return out


def _idx_fetch(since: datetime, client: httpx.Client | None, now: datetime) -> tuple[list[IntelItem], bool]:
    """(item, terpotong). Terpotong = BEI punya lebih banyak pengumuman daripada batas halaman."""
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        items: list[IntelItem] = []
        for page in range(IDX_MAX_PAGES):
            params = {"kodeEmiten": "", "emitenType": "*", "indexFrom": page * IDX_PAGE, "pageSize": IDX_PAGE,
                      "dateFrom": since.astimezone(WIB).strftime("%Y%m%d"),
                      "dateTo": now.astimezone(WIB).strftime("%Y%m%d"), "lang": "id", "keyword": ""}
            data = _idx_get(client, IDX_ANN_PATH, params)
            if not isinstance(data, dict) or "Replies" not in data:
                raise ValueError("format jawaban BEI berubah (tidak ada 'Replies')")
            batch = parse_idx_announcements(data)
            items += [i for i in batch if not i.published_at or i.published_at >= since]
            total = int(data.get("ResultCount") or 0)
            if len(batch) < IDX_PAGE or (page + 1) * IDX_PAGE >= total:
                return items, False
            _sleep(1.0)
        return items, True
    finally:
        if own:
            client.close()


def idx_disclosures(since: datetime, client: httpx.Client | None = None, now: datetime | None = None) -> list[IntelItem]:
    """Keterbukaan informasi & pengumuman emiten BEI sejak `since`. Semua jalur diblokir → [] + peringatan."""
    now = now or datetime.now(timezone.utc)
    try:
        return _idx_fetch(since, client, now)[0]
    except Blocked as e:
        report_failure("bei", f"semua jalur ke situs BEI diblokir ({e})", now)
    except (httpx.HTTPError, ValueError, KeyError) as e:
        report_failure("bei", f"{type(e).__name__}: {e}", now)
    return []


def _ksei(items: list[IntelItem]) -> None:
    """Urai PDF laporan kepemilikan (KSEI). Gagal: item tetap berisi judul, job tidak ikut gagal."""
    from hedge.intel import ksei

    try:
        failed = ksei.enrich(items)
    except Exception as e:  # noqa: BLE001
        log.warning("Urai laporan KSEI gagal: %s", type(e).__name__)
        return
    if failed:
        log.info("Laporan KSEI tidak terbaca: %d", failed)


def collect_idx(now: datetime, client: httpx.Client | None = None) -> list[IntelItem]:
    """Dipakai job intel: isi ulang sejak keberhasilan terakhir; gagal → [] + peringatan (maks 1×/6 jam)."""
    since = backfill_since("bei", now)
    try:
        items, truncated = _idx_fetch(since, client, now)
    except Blocked as e:
        report_failure("bei", f"semua jalur ke situs BEI diblokir ({e})", now)
        return []
    except Exception as e:  # noqa: BLE001
        report_failure("bei", f"{type(e).__name__}: {e}", now)
        return []
    _ksei(items)
    if truncated:  # kursor tidak dimajukan supaya celah tidak dianggap sudah terbaca
        report_failure("bei", f"hasil terpotong: lebih dari {IDX_PAGE * IDX_MAX_PAGES} pengumuman sejak "
                              f"{since.astimezone(WIB):%d-%m-%Y %H.%M} WIB, sebagian terlewat", now)
        return items
    mark_ok("bei", now)
    return items


# ---------- SEC EDGAR ----------

SEC_FORMS = {"8-K", "4", "SC 13D", "SC 13G", "SCHEDULE 13D", "SCHEDULE 13G", "13F-HR"}
SEC_CACHE = Path(__file__).resolve().parents[2] / "data" / "cache" / "sec_tickers.json"
SEC_CACHE_TTL = timedelta(days=7)
SEC_MIN_INTERVAL = 0.12  # ≤ 10 request/detik
SEC_MAX_FORM4_XML = 25
_sec_last = 0.0


class SecConfigError(RuntimeError):
    pass


def _sec_form_ok(form: str) -> bool:
    return form.upper().removesuffix("/A") in SEC_FORMS


def _sec_get(client: httpx.Client, url: str) -> httpx.Response:
    global _sec_last
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if not ua or "@" not in ua:
        raise SecConfigError("SEC_USER_AGENT belum di-set (isi: nama dan email, lihat runbook)")
    wait = SEC_MIN_INTERVAL - (time.monotonic() - _sec_last)
    if wait > 0:
        _sleep(wait)
    _sec_last = time.monotonic()
    r = client.get(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}, timeout=30)
    r.raise_for_status()
    return r


def sec_ticker_map(client: httpx.Client) -> dict[str, int]:
    """ticker → CIK, cache berkas mingguan."""
    try:
        if SEC_CACHE.exists() and datetime.now().timestamp() - SEC_CACHE.stat().st_mtime < SEC_CACHE_TTL.total_seconds():
            return json.loads(SEC_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    raw = _sec_get(client, "https://www.sec.gov/files/company_tickers.json").json()
    m = {str(v["ticker"]).upper().replace(".", "-"): int(v["cik_str"]) for v in raw.values()}
    try:
        SEC_CACHE.parent.mkdir(parents=True, exist_ok=True)
        SEC_CACHE.write_bytes(json.dumps(m).encode())
    except OSError:
        pass
    return m


def _f(x: str | None) -> float | None:
    try:
        return float(x) if x not in (None, "") else None
    except ValueError:
        return None


def parse_form4(xml_text: str) -> dict:
    root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)

    def val(node, path):
        el = node.find(path)
        return el.text.strip() if el is not None and el.text else None

    txs = []
    for t in root.iter("nonDerivativeTransaction"):
        shares = _f(val(t, "transactionAmounts/transactionShares/value"))
        price = _f(val(t, "transactionAmounts/transactionPricePerShare/value"))
        txs.append({
            "code": val(t, "transactionCoding/transactionCode"),
            "acquired_disposed": val(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
            "date": val(t, "transactionDate/value"),
            "shares": int(shares) if shares is not None and shares.is_integer() else shares,
            "price": price,
            "value": shares * price if shares is not None and price is not None else None,
            "shares_after": _f(val(t, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
        })
    owner = val(root, "reportingOwner/reportingOwnerId/rptOwnerName")
    title = val(root, "reportingOwner/reportingOwnerRelationship/officerTitle")
    return {"owner": owner, "owner_title": title, "transactions": txs}


def _sec_submission_items(client: httpx.Client, ticker: str, cik: int, since: datetime, budget: list[int]) -> list[IntelItem]:
    sub = _sec_get(client, f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
    r = sub.get("filings", {}).get("recent", {})
    name = sub.get("name") or ticker
    out = []
    for i, form in enumerate(r.get("form", [])):
        if not _sec_form_ok(form):
            continue
        filed = datetime.fromisoformat(r["filingDate"][i]).replace(tzinfo=timezone.utc)
        if filed < since.replace(hour=0, minute=0, second=0, microsecond=0):
            continue
        acc = r["accessionNumber"][i]
        doc = r.get("primaryDocument", [""] * (i + 1))[i] or ""
        raw_doc = doc.split("/", 1)[1] if doc.startswith("xsl") and "/" in doc else doc
        base = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/"
        url = base + (raw_doc or f"{acc}-index.htm")
        acc_time = (r.get("acceptanceDateTime") or [None] * (i + 1))[i]
        published = datetime.fromisoformat(acc_time.replace("Z", "+00:00")) if acc_time else filed
        data: dict[str, Any] = {"form": form, "accession": acc}
        if form.upper().removesuffix("/A") == "4" and raw_doc.endswith(".xml") and budget[0] > 0:
            budget[0] -= 1
            try:
                data.update(parse_form4(_sec_get(client, url).text))
            except (httpx.HTTPError, ET.ParseError) as e:
                log.info("Satu Form 4 gagal diurai: %s", type(e).__name__)
        desc = (r.get("primaryDocDescription") or [""] * (i + 1))[i] or ""
        out.append(IntelItem(kind="fakta_resmi", source="sec", source_market="US", source_url=url,
                             title=f"{ticker}: {form} {name}".strip(), summary=desc, published_at=published,
                             assets=[("US", ticker)], data=data))
    return out


ATOM = "{http://www.w3.org/2005/Atom}"


def _sec_current(client: httpx.Client, form: str, since: datetime, cik_to_ticker: dict[int, str]) -> list[IntelItem]:
    text = _sec_get(client, f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={form}"
                            f"&count=100&output=atom").text
    root = ET.fromstring(text.encode("latin-1", errors="replace") if text.startswith("<?xml") else text.encode())
    out = []
    for e in root.iter(f"{ATOM}entry"):
        title = (e.findtext(f"{ATOM}title") or "").strip()
        m = re.match(r"(.+?) - (.+) \((\d{10})\) \((\w+)\)", title)
        if not m:
            continue
        ftype, name, cik, role = m.groups()
        if role not in ("Issuer", "Filer", "Subject") or not _sec_form_ok(ftype):
            continue
        ticker = cik_to_ticker.get(int(cik))
        if not ticker:
            continue
        upd = e.findtext(f"{ATOM}updated")
        published = datetime.fromisoformat(upd) if upd else None
        if published and published < since:
            continue
        link = e.find(f"{ATOM}link")
        url = link.get("href") if link is not None else ""
        acc = (e.findtext(f"{ATOM}id") or "").rsplit("=", 1)[-1]
        out.append(IntelItem(kind="fakta_resmi", source="sec", source_market="US", source_url=url,
                             title=f"{ticker}: {ftype} {name.strip()}", published_at=published,
                             assets=[("US", ticker)], data={"form": ftype, "accession": acc}))
    return out


def sec_filings(tickers: set[str], since: datetime, universe: set[str] | None = None,
                client: httpx.Client | None = None, now: datetime | None = None) -> list[IntelItem]:
    """Filing SEC. Per CIK hanya untuk `tickers` (aset fokus); feed "current" 8-K/Form 4 untuk `universe`."""
    now = now or datetime.now(timezone.utc)
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        tmap = sec_ticker_map(client)
        rev = {}
        for t, c in tmap.items():
            rev.setdefault(c, t)
        items: list[IntelItem] = []
        budget = [SEC_MAX_FORM4_XML]
        focus = {t.upper() for t in tickers}
        for t in sorted(focus):
            cik = tmap.get(t)
            if cik is None:
                continue
            try:
                items += _sec_submission_items(client, t, cik, since, budget)
            except httpx.HTTPError as e:
                log.info("Submissions satu emiten gagal: %s", type(e).__name__)
        wide = {c: t for c, t in rev.items() if t in {u.upper() for u in (universe or set())} and t not in focus}
        if wide:
            for form in ("8-K", "4"):
                items += _sec_current(client, form, since, wide)
        # satu item per accession
        seen, out = set(), []
        for it in items:
            key = (it.data or {}).get("accession") or it.hash
            if key not in seen:
                seen.add(key)
                out.append(it)
        mark_ok("sec", now)
        return out
    except SecConfigError as e:
        report_failure("sec", str(e), now)
        return []
    except (httpx.HTTPError, ET.ParseError, ValueError, KeyError) as e:
        report_failure("sec", f"{type(e).__name__}: {e}", now)
        return []
    finally:
        if own:
            client.close()


def sec_13f(managers_csv: Path, since: datetime, client: httpx.Client | None = None) -> list[IntelItem]:
    """13F-HR dari daftar CIK manajer tetap (`data/sec_13f_managers.csv`: cik,name). Dipanggil per kuartal."""
    import csv

    if not managers_csv.exists():
        return []
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    out: list[IntelItem] = []
    try:
        with managers_csv.open(encoding="utf-8") as fh:
            rows = [r for r in csv.DictReader(fh) if (r.get("cik") or "").strip().isdigit()]
        for r in rows:
            cik = int(r["cik"])
            try:
                sub = _sec_get(client, f"https://data.sec.gov/submissions/CIK{cik:010d}.json").json()
            except (httpx.HTTPError, SecConfigError) as e:
                log.info("13F %s gagal: %s", cik, type(e).__name__)
                continue
            rec = sub.get("filings", {}).get("recent", {})
            for i, form in enumerate(rec.get("form", [])):
                if form.upper().removesuffix("/A") != "13F-HR":
                    continue
                filed = datetime.fromisoformat(rec["filingDate"][i]).replace(tzinfo=timezone.utc)
                if filed < since:
                    continue
                acc = rec["accessionNumber"][i]
                url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc.replace('-', '')}/{acc}-index.htm"
                out.append(IntelItem(kind="fakta_resmi", source="sec", source_market="US", source_url=url,
                                     title=f"13F-HR {r.get('name') or sub.get('name')}", published_at=filed,
                                     data={"form": form, "accession": acc, "manager": r.get("name")}))
        return out
    finally:
        if own:
            client.close()


# ---------- exchange crypto ----------

KUCOIN_URL = "https://api.kucoin.com/api/v3/announcements"


def kucoin_announcements(since: datetime, client: httpx.Client | None = None) -> list[IntelItem]:
    """Pengumuman listing resmi KuCoin (API publik). Gagal → []."""
    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        r = client.get(KUCOIN_URL, params={"annType": "new-listings", "lang": "en_US", "pageSize": 50},
                       headers=BROWSER, timeout=20)
        r.raise_for_status()
        out = []
        for a in (r.json().get("data") or {}).get("items") or []:
            published = datetime.fromtimestamp(int(a["cTime"]) / 1000, tz=timezone.utc)
            if published < since:
                continue
            title = (a.get("annTitle") or "").strip()
            syms = re.findall(r"\(([A-Z0-9]{2,15})\)", title)
            out.append(IntelItem(kind="fakta_resmi", source="kucoin", source_market="CRYPTO",
                                 source_url=a.get("annUrl") or f"https://www.kucoin.com/announcement/{a.get('annId')}",
                                 title=title, summary=a.get("annDesc") or "", published_at=published,
                                 data={"jenis": "listing_global", "symbols": syms}))
        return out
    except (httpx.HTTPError, ValueError, KeyError) as e:
        report_failure("kucoin", f"{type(e).__name__}: {e}")
        return []
    finally:
        if own:
            client.close()


EXCHANGE_URL = {
    "Tokocrypto": "https://www.tokocrypto.com/id/markets",
    "Pintu": "https://pintu.co.id/market",
    "Triv": "https://triv.co.id/id/markets",
    "FLOQ": "https://floq.co.id/pasar",
}


def listing_changes(current: dict[str, set[str]], now: datetime) -> list[IntelItem]:
    """Koin baru di Tokocrypto/Pintu/Triv/FLOQ dibanding snapshot (settings.listing_snapshot).

    Snapshot = semua koin yang pernah terlihat per exchange. Snapshot pertama hanya disimpan (tanpa item)
    supaya tidak membanjiri.
    """
    prev = _get_map("listing_snapshot")
    items: list[IntelItem] = []
    for ex, syms in current.items():
        if not syms:
            continue  # scraper gagal: jangan anggap semua koin "baru" berikutnya
        before = set(prev.get(ex) or [])
        if ex in prev:
            for s in sorted(syms - before):
                items.append(IntelItem(
                    kind="fakta_resmi", source=f"listing_{ex.lower()}", source_market="CRYPTO",
                    source_url=f"{EXCHANGE_URL.get(ex, '')}?koin={s}&tgl={now:%Y%m%d}",
                    title=f"{s} kini bisa diperdagangkan di {ex}", published_at=now, assets=[("CRYPTO", s)],
                    data={"jenis": "listing_baru", "exchange": ex, "symbol": s}))
        prev[ex] = sorted(syms | before)  # gabungan yang pernah terlihat: koin yang hilang sekali tidak jadi "baru"
    try:
        STATE.set("listing_snapshot", prev)
    except Exception as e:  # noqa: BLE001
        log.warning("Simpan snapshot listing gagal: %s", type(e).__name__)
    return items


def exchange_announcements(since: datetime, client: httpx.Client | None = None,
                           now: datetime | None = None) -> list[IntelItem]:
    """Listing baru di exchange lokal (selisih daftar koin) + pengumuman listing KuCoin."""
    from hedge.data import listings

    now = now or datetime.now(timezone.utc)
    current: dict[str, set[str]] = {}
    for name, fn in listings.SCRAPERS.items():
        try:
            current[name] = {s.upper() for s in fn()}
        except Exception as e:  # noqa: BLE001
            log.info("Daftar koin %s gagal: %s", name, type(e).__name__)
            current[name] = set()
    if not any(current.values()):
        report_failure("listing", "semua halaman daftar koin exchange lokal gagal", now)
    return listing_changes(current, now) + kucoin_announcements(since, client=client)


# ---------- CLI cadangan manual ----------

def main() -> None:
    ap = argparse.ArgumentParser(description="Kolektor resmi BEI (cadangan manual dari IP rumahan)")
    ap.add_argument("--backfill", action="store_true", help="tarik sejak keberhasilan terakhir (maks 7 hari) lalu simpan")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if not a.backfill:
        ap.print_help()
        return
    from hedge.store import db

    now = datetime.now(timezone.utc)
    items, truncated = _idx_fetch(backfill_since("bei", now), None, now)
    new = db.upsert_intel(items)
    if truncated:
        print("Peringatan: hasil BEI terpotong, kursor tidak dimajukan. Jalankan lagi nanti.")
    else:
        mark_ok("bei", now)
    print(f"{len(items)} item BEI diambil, {len(new)} baru disimpan.")


if __name__ == "__main__":
    main()
