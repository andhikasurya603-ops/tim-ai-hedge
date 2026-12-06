"""Pelacak rotasi sektor & narasi (tanpa AI).

IDX: indeks sektoral resmi BEI (ringkasan indeks harian idx.id). US: ETF sektor SPDR vs SPY (yfinance).
Crypto: kategori CoinGecko; perubahan 5/20 hari dari riwayat snapshot harian di settings.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

from hedge.data import coingecko

log = logging.getLogger(__name__)

WIB = ZoneInfo("Asia/Jakarta")
IDX_SECTORS = {
    "IDXENERGY": "Energi", "IDXBASIC": "Barang baku", "IDXINDUST": "Perindustrian", "IDXNONCYC": "Konsumen primer",
    "IDXCYCLIC": "Konsumen non-primer", "IDXHEALTH": "Kesehatan", "IDXFINANCE": "Keuangan", "IDXPROPERT": "Properti",
    "IDXTECHNO": "Teknologi", "IDXINFRA": "Infrastruktur", "IDXTRANS": "Transportasi & logistik",
}
US_SECTORS = {
    "XLK": "Teknologi", "XLF": "Keuangan", "XLE": "Energi", "XLV": "Kesehatan", "XLY": "Konsumen non-primer",
    "XLP": "Konsumen primer", "XLI": "Industri", "XLB": "Material", "XLU": "Utilitas", "XLRE": "Properti",
    "XLC": "Komunikasi",
}
IDX_INDEX_PATH = "/primary/TradingSummary/GetIndexSummary"
CRYPTO_HIST_KEY = "rotation_crypto_hist"
CRYPTO_TOP = 40


@dataclass
class Row:
    code: str
    name: str
    ret5: float
    ret20: float | None
    rel5: float
    rel20: float | None
    rs_ratio: float | None = None
    rs_mom: float | None = None
    quadrant: str | None = None

    @property
    def score(self) -> float:
        return self.rel5 + (self.rel20 or 0.0)


def _rrg_metrics(asset_s: pd.Series, bench_s: pd.Series) -> tuple[float | None, float | None, str | None]:
    """JdK-style RS-Ratio & RS-Momentum + kuadran RRG (Leading/Improving/Weakening/Lagging)."""
    joined = pd.concat([asset_s.rename("a"), bench_s.rename("b")], axis=1).dropna()
    if len(joined) < 15:
        return None, None, None
    b = joined["b"].where(joined["b"] > 0)
    rs = (joined["a"] / b).dropna()
    if len(rs) < 15 or float(rs.std()) <= 1e-12:
        return None, None, None
    norm_rs = 100.0 + ((rs - rs.mean()) / rs.std()) * 5.0
    rs_ratio = float(norm_rs.ewm(span=5, adjust=False).mean().iloc[-1])
    mom_val = float(norm_rs.diff(5).iloc[-1]) if len(norm_rs) >= 6 else 0.0
    try:
        import numpy as np
        import statsmodels.api as sm

        y = norm_rs.tail(10).to_numpy(dtype=float)
        x = sm.add_constant(np.arange(len(y), dtype=float))
        slope = float(sm.OLS(y, x).fit().params[1])
        rs_mom = 100.0 + slope * 2.5 + mom_val * 0.5
    except Exception:  # noqa: BLE001
        rs_mom = 100.0 + mom_val
    if rs_ratio >= 100.0 and rs_mom >= 100.0:
        quad = "Leading"
    elif rs_ratio < 100.0 and rs_mom >= 100.0:
        quad = "Improving"
    elif rs_ratio >= 100.0 and rs_mom < 100.0:
        quad = "Weakening"
    else:
        quad = "Lagging"
    return round(rs_ratio, 2), round(rs_mom, 2), quad


@dataclass
class RotationView:
    idx: list[Row] = field(default_factory=list)
    us: list[Row] = field(default_factory=list)
    crypto: list[Row] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


def _ret(s: pd.Series, n: int) -> float | None:
    s = s.dropna()
    if len(s) <= n:
        return None
    return (float(s.iloc[-1]) / float(s.iloc[-1 - n]) - 1) * 100


def rank(closes: dict[str, pd.Series], bench: str, names: dict[str, str]) -> list[Row]:
    """Urutkan berdasar kinerja relatif terhadap benchmark (5 hari + 20 hari)."""
    b5, b20 = _ret(closes[bench], 5), _ret(closes[bench], 20)
    if b5 is None:
        return []
    rows = []
    for code, name in names.items():
        s = closes.get(code)
        if s is None:
            continue
        r5, r20 = _ret(s, 5), _ret(s, 20)
        if r5 is None:
            continue
        rs_r, rs_m, quad = _rrg_metrics(s, closes[bench])
        rows.append(Row(code, name, r5, r20, r5 - b5, (r20 - b20) if r20 is not None and b20 is not None else None,
                        rs_ratio=rs_r, rs_mom=rs_m, quadrant=quad))
    return sorted(rows, key=lambda r: r.score, reverse=True)


def parse_index_summary(data: dict) -> tuple[str | None, dict[str, float]]:
    rows = data.get("data") or []
    day = rows[0]["Date"][:10] if rows else None
    closes = {r["IndexCode"]: float(r["Close"]) for r in rows
              if r.get("IndexCode") in IDX_SECTORS or r.get("IndexCode") == "COMPOSITE"}
    return day, closes


def idx_sectors(today: date, client: httpx.Client | None = None) -> list[Row]:
    from hedge.intel import official

    own = client is None
    client = client or httpx.Client(follow_redirects=True)
    try:
        by_day: dict[str, dict[str, float]] = {}
        d = today
        for _ in range(40):
            if len(by_day) >= 21:
                break
            if d.weekday() < 5:
                data = official._idx_get(client, IDX_INDEX_PATH, {"length": 60, "start": 0, "date": d.strftime("%Y%m%d")})
                day, closes = parse_index_summary(data)
                if day and closes:
                    by_day.setdefault(day, closes)
                official._sleep(0.5)
            d -= timedelta(days=1)
        days = sorted(by_day)
        frame = pd.DataFrame([by_day[k] for k in days], index=days)
        return rank({c: frame[c] for c in frame.columns}, "COMPOSITE", IDX_SECTORS) if "COMPOSITE" in frame else []
    finally:
        if own:
            client.close()


def us_sectors() -> list[Row]:
    import yfinance as yf

    tickers = ["SPY", *US_SECTORS]
    df = yf.download(tickers, period="3mo", interval="1d", auto_adjust=True, progress=False, threads=False)
    close = df["Close"] if isinstance(df.columns, pd.MultiIndex) else df
    return rank({t: close[t] for t in tickers if t in close}, "SPY", US_SECTORS)


def crypto_rank(hist: dict[str, dict[str, float]], names: dict[str, str], today: str) -> list[Row]:
    days = sorted(d for d in hist if d <= today)
    if len(days) < 2:
        return []
    frame = pd.DataFrame([hist[d] for d in days], index=days)
    rows = []
    t = datetime.fromisoformat(today).date()
    for code, name in names.items():
        if code not in frame:
            continue
        s = frame[code].dropna()
        if s.empty:
            continue

        def ago(n: int) -> float | None:
            target = (t - timedelta(days=n)).isoformat()
            older = s[s.index <= target]
            base = older.iloc[-1] if len(older) else s.iloc[0]
            return None if base == 0 or s.index[0] > target and n > 7 else (float(s.iloc[-1]) / float(base) - 1) * 100

        r5 = ago(5)
        if r5 is None:
            continue
        r20 = ago(20)
        rows.append(Row(code, name, r5, r20, r5, r20))
    return sorted(rows, key=lambda r: r.score, reverse=True)


def crypto_narratives(now: datetime, get=None, set_=None) -> list[Row]:
    """Simpan snapshot kapitalisasi kategori CoinGecko harian; urutkan perubahan 5/20 hari."""
    from hedge.store import db

    get = get or db.get_setting
    set_ = set_ or db.set_setting
    with httpx.Client(timeout=30) as c:
        r = c.get(f"{coingecko.BASE}/coins/categories", headers=coingecko.headers(), params={"order": "market_cap_desc"})
        r.raise_for_status()
        cats = r.json()[:CRYPTO_TOP]
    today = now.astimezone(WIB).date().isoformat()
    hist = get(CRYPTO_HIST_KEY) or {}
    hist[today] = {x["id"]: float(x.get("market_cap") or 0) for x in cats}
    cutoff = (now.astimezone(WIB).date() - timedelta(days=30)).isoformat()
    hist = {d: v for d, v in hist.items() if d >= cutoff}
    set_(CRYPTO_HIST_KEY, hist)
    names = {x["id"]: x["name"] for x in cats}
    rows = crypto_rank(hist, names, today)
    if rows:
        return rows
    # riwayat belum cukup: pakai perubahan 24 jam dari CoinGecko
    return sorted((Row(x["id"], x["name"], float(x.get("market_cap_change_24h") or 0), None,
                       float(x.get("market_cap_change_24h") or 0), None) for x in cats),
                  key=lambda r: r.score, reverse=True)


def rotation_snapshot(now: datetime | None = None) -> RotationView:
    now = now or datetime.now(timezone.utc)
    v = RotationView()
    for label, attr, fn in (("Sektor IDX", "idx", lambda: idx_sectors(now.astimezone(WIB).date())),
                            ("Sektor US", "us", us_sectors),
                            ("Narasi crypto", "crypto", lambda: crypto_narratives(now))):
        try:
            setattr(v, attr, fn())
        except Exception as e:  # noqa: BLE001
            log.warning("%s gagal: %s", label, e)
            v.failures.append(f"{label}: {type(e).__name__}")
    return v
