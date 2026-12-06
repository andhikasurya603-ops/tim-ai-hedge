"""Adapter data harga OHLCV.

Saham IDX/US: Yahoo Finance (yfinance). Crypto selalu dalam IDR:
  1. Indodax pasangan /IDR kalau ada, segar, dan cukup likuid (hanya sumber harga, bukan tempat beli).
  2. Tokocrypto pasangan /IDR kalau ada dan datanya segar.
  3. Kalau tidak, pasangan /USDT dari exchange global (Binance market data → Gate → KuCoin → OKX lewat ccxt),
     dikali kurs USD/IDR (yfinance IDR=X).
Indodax dan Binance dicoba langsung dulu, lalu lewat relai Supabase kalau IP runner GitHub diblokir.
Kegagalan tidak pernah raise: kembalikan None dan catat warning.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import httpx
import pandas as pd

from hedge.data import relay
from hedge.models import Asset

log = logging.getLogger(__name__)

COLS = ["open", "high", "low", "close", "volume"]
MIN_ROWS = 60
MIN_HOURLY_ROWS = 24
STOCK_MAX_DAYS = 800
CRYPTO_MAX_DAYS = 800  # backtest butuh ≥ 365 candle; batas 365 membuat koin tepat di batas gugur
STALE_AFTER = timedelta(days=3)
GLOBAL_EXCHANGES = ("gate", "kucoin", "okx")
TOKO_KLINES = "https://cloudme-toko.2meta.app/api/v1/klines"
INDODAX_PAIRS = "https://indodax.com/api/pairs"
INDODAX_HISTORY = "https://indodax.com/tradingview/history_v2"
INDODAX_MIN_TURNOVER_IDR = 100_000_000  # median nilai transaksi harian; di bawah ini harga Indodax kurang wakil
BINANCE_API = "https://data-api.binance.vision/api/v3"
YF_BATCH = 200

_last_source: dict[tuple[str, str], str] = {}
_SOURCE_LOCK = threading.Lock()
_CCXT_LOCKS: dict[str, threading.Lock] = {}
_CCXT_LOCK_GUARD = threading.Lock()


def _ex_lock(eid: str) -> threading.Lock:
    with _CCXT_LOCK_GUARD:
        return _CCXT_LOCKS.setdefault(eid, threading.Lock())

SRC_YAHOO = "Yahoo Finance (delay ±15 mnt)"
SRC_TOKO = "Tokocrypto"
SRC_INDODAX = "Indodax (IDR)"
SRC_GLOBAL = "Harga global (Binance/Gate/KuCoin/OKX) × kurs USD/IDR"


def yf_ticker(asset: Asset) -> str:
    return f"{asset.symbol}.JK" if asset.market == "IDX" else asset.symbol


# ---------- helper sumber (dipalsukan di tes) ----------

def _yf_history(ticker: str, days: int, interval: str = "1d") -> pd.DataFrame | None:
    import yfinance as yf

    if interval == "1d":
        start = (datetime.now(timezone.utc) - timedelta(days=int(days * 1.5) + 10)).date()
        df = yf.Ticker(ticker).history(start=str(start), interval="1d", auto_adjust=True)
        return df.tail(days)
    period_days = max(2, days)
    return yf.Ticker(ticker).history(period=f"{min(period_days, 729)}d", interval=interval, auto_adjust=True)


def _yf_batch(tickers: list[str], days: int) -> dict[str, pd.DataFrame]:
    import yfinance as yf

    out: dict[str, pd.DataFrame] = {}
    start = (datetime.now(timezone.utc) - timedelta(days=int(days * 1.5) + 10)).date()
    for i in range(0, len(tickers), YF_BATCH):
        chunk = tickers[i : i + YF_BATCH]
        try:
            data = yf.download(chunk, start=str(start), interval="1d", group_by="ticker",
                               auto_adjust=True, progress=False, threads=True)
        except Exception as e:  # noqa: BLE001
            log.warning("yfinance batch gagal (%d ticker): %s", len(chunk), type(e).__name__)
            continue
        if data is None or data.empty:
            continue
        for t in chunk:
            try:
                sub = data[t] if isinstance(data.columns, pd.MultiIndex) else data
            except KeyError:
                continue
            sub = sub.dropna(how="all")
            if not sub.empty:
                out[t] = sub.tail(days)
    return out


def _http() -> httpx.Client:
    return httpx.Client(follow_redirects=True)


@lru_cache(maxsize=1)
def _toko_idr_bases() -> frozenset[str]:
    from hedge.data.listings import toko_markets

    try:
        with _http() as c:
            markets = toko_markets(c)
        return frozenset(str(m["baseAsset"]).upper() for m in markets
                         if m.get("quoteAsset") == "IDR" and str(m.get("spotTradingEnable", 1)) == "1")
    except Exception as e:  # noqa: BLE001
        log.warning("Daftar pasar Tokocrypto gagal: %s", e)  # log-aman: daftar seluruh pasar
        return frozenset()


def _toko_ohlcv(base: str, timeframe: str, n: int) -> pd.DataFrame | None:
    """Klines Tokocrypto /IDR (langsung, atau lewat relai). None kalau kosong atau basi."""
    from hedge.data import relay

    with _http() as c:
        rows = relay.get_json(TOKO_KLINES, {"symbol": f"{base}IDR", "interval": timeframe, "limit": min(n, 1000),
                                            "endTime": int(time.time() * 1000)}, client=c, timeout=20)
    if not isinstance(rows, list) or not rows:
        return None
    df = _from_ms_rows([[row[0], *map(float, row[1:6])] for row in rows])
    if datetime.now(timezone.utc) - df.index[-1].to_pydatetime().replace(tzinfo=timezone.utc) > STALE_AFTER:
        log.info("Satu koin Tokocrypto/IDR basi, pindah ke harga global")
        return None
    return df


def _now_ms() -> int:
    return int(time.time() * 1000)


def _load_indodax_bases() -> frozenset[str]:
    pairs = relay.get_json(INDODAX_PAIRS, timeout=20)
    return frozenset(str(p["traded_currency"]).upper() for p in pairs
                     if p.get("base_currency") == "idr" and not p.get("is_market_suspended"))


@lru_cache(maxsize=1)
def _indodax_bases() -> frozenset[str]:
    try:
        return _load_indodax_bases()
    except Exception as e:  # noqa: BLE001
        log.warning("Daftar pasangan Indodax gagal: %s", type(e).__name__)
        return frozenset()


def _indodax_ohlcv(base: str, timeframe: str, n: int) -> pd.DataFrame | None:
    """Candle Indodax /IDR. None kalau kosong, basi, atau pasarnya terlalu tipis."""
    step = 86_400 if timeframe == "1d" else 3_600
    now = _now_ms() // 1000
    rows = relay.get_json(INDODAX_HISTORY, {"symbol": f"{base}IDR", "tf": "1D" if timeframe == "1d" else "60",
                                            "from": now - (n + 2) * step, "to": now}, timeout=20)
    if not isinstance(rows, list) or not rows:
        return None
    df = _from_ms_rows([[int(r["Time"]) * 1000, r["Open"], r["High"], r["Low"], r["Close"], r["Volume"]]
                        for r in rows])
    df = df[~df.index.duplicated(keep="last")].tail(n)
    if datetime.now(timezone.utc) - df.index[-1].to_pydatetime().replace(tzinfo=timezone.utc) > STALE_AFTER:
        return None
    per_day = 1 if timeframe == "1d" else 24
    if float((df["close"] * df["volume"]).median()) * per_day < INDODAX_MIN_TURNOVER_IDR:
        return None
    return df


@lru_cache(maxsize=1)
def _binance_symbols() -> frozenset[str]:
    try:
        rows = relay.get_json(f"{BINANCE_API}/ticker/price", timeout=30)
        return frozenset(r["symbol"] for r in rows if str(r.get("symbol", "")).endswith("USDT"))
    except Exception as e:  # noqa: BLE001
        log.warning("Daftar pasangan Binance gagal: %s", type(e).__name__)
        return frozenset()


def _binance_ohlcv(base: str, timeframe: str, n: int) -> pd.DataFrame | None:
    symbol = f"{base}USDT"
    if symbol not in _binance_symbols():
        return None
    ms = 86_400_000 if timeframe == "1d" else 3_600_000
    end = _now_ms()
    since = end - n * ms
    rows: list = []
    while since < end:
        batch = relay.get_json(f"{BINANCE_API}/klines", {"symbol": symbol, "interval": timeframe,
                                                         "startTime": since, "limit": 1000}, timeout=30)
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < 1000:
            break
        since = int(batch[-1][0]) + ms
    if not rows:
        return None
    df = _from_ms_rows([[int(r[0]), *r[1:6]] for r in rows])
    return df[~df.index.duplicated(keep="last")].tail(n)


@lru_cache(maxsize=8)
def _exchange(eid: str):
    """Instance ccxt dengan pasar sudah dimuat (sekali per proses). None kalau tidak bisa diakses."""
    import ccxt

    try:
        ex = getattr(ccxt, eid)({"timeout": 20000, "enableRateLimit": True})
        ex.load_markets()
        return ex
    except Exception as e:  # noqa: BLE001
        log.warning("Exchange %s tidak bisa diakses: %s", eid, e)  # log-aman: nama exchange saja
        return None


def _global_ohlcv(base: str, timeframe: str, n: int) -> pd.DataFrame | None:
    try:
        df = _binance_ohlcv(base, timeframe, n)
        if df is not None and not df.empty:
            return df
    except Exception as e:  # noqa: BLE001 - Binance gagal/diblokir: lanjut ke exchange lain
        log.info("Binance: satu pasangan /USDT gagal: %s", type(e).__name__)
    ms = 86_400_000 if timeframe == "1d" else 3_600_000
    pair = f"{base}/USDT"
    for eid in GLOBAL_EXCHANGES:
        with _ex_lock(eid):
            ex = _exchange(eid)
            if ex is None or pair not in ex.markets:
                continue
            try:
                since = ex.milliseconds() - n * ms
                rows: list = []
                while True:
                    batch = ex.fetch_ohlcv(pair, timeframe, since=since, limit=1000)
                    if not batch:
                        break
                    rows.extend(batch)
                    if len(batch) < 2 or batch[-1][0] >= ex.milliseconds() - ms:
                        break
                    since = batch[-1][0] + ms
                if rows:
                    df = _from_ms_rows(rows)
                    return df[~df.index.duplicated(keep="last")].tail(n)
            except Exception as e:  # noqa: BLE001
                log.warning("%s: satu pasangan /USDT gagal: %s", eid, type(e).__name__)
    return None


@lru_cache(maxsize=4)
def _usd_idr_series(days: int) -> pd.Series:
    """Kurs USD/IDR harian. Raise kalau gagal (supaya hasil kosong tidak ikut di-cache)."""
    df = None
    for _ in range(2):
        df = _yf_history("IDR=X", days)
        if df is not None and not df.empty:
            break
        time.sleep(2)
    if df is None or df.empty:
        raise RuntimeError("kurs USD/IDR (IDR=X) kosong")
    s = df["Close"] if "Close" in df.columns else df["close"]
    s.index = _naive_dates(s.index)
    return s


FX_SPOT_SOURCES = (
    ("https://open.er-api.com/v6/latest/USD", None),
    ("https://api.frankfurter.app/latest", {"from": "USD", "to": "IDR"}),
)


def _usd_idr_spot() -> float:
    """Kurs USD/IDR terakhir dari sumber cadangan gratis (open.er-api, lalu Frankfurter)."""
    errors = []
    for url, params in FX_SPOT_SOURCES:
        try:
            rate = float(relay.get_json(url, params)["rates"]["IDR"])
        except Exception as e:  # noqa: BLE001
            errors.append(f"{url}: {e}")
            continue
        if rate > 0:
            return rate
    raise RuntimeError("kurs USD/IDR cadangan gagal: " + "; ".join(errors))


def _usd_idr_last() -> float:
    try:
        s = _usd_idr_series(10)
    except RuntimeError as e:
        log.warning("Kurs Yahoo gagal (%s); memakai kurs cadangan", type(e).__name__)
        return _usd_idr_spot()
    if s.empty:
        return _usd_idr_spot()
    return float(s.iloc[-1])


# ---------- normalisasi ----------

def _from_ms_rows(rows: list) -> pd.DataFrame:
    df = pd.DataFrame([r[:6] for r in rows], columns=["ts", *COLS])
    df.index = pd.to_datetime(df.pop("ts"), unit="ms")
    df.index.name = None
    return df.astype(float)


def _naive_dates(idx: pd.Index) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(idx)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    return idx


def _normalize(df: pd.DataFrame | None, min_rows: int) -> pd.DataFrame | None:
    if df is None or df.empty:
        return None
    df = df.rename(columns=lambda c: str(c).strip().lower())
    if not set(COLS) <= set(df.columns):
        return None
    df = df[COLS].astype(float).dropna(subset=["close"])
    df.index = _naive_dates(df.index)
    if len(df) < min_rows:
        return None
    return df


def _to_idr(df: pd.DataFrame, days: int, daily: bool) -> pd.DataFrame:
    try:
        fx = _usd_idr_series(max(days, 30)) if daily else pd.Series(dtype=float)
    except RuntimeError:
        fx = pd.Series(dtype=float)
    out = df.copy()
    if fx.empty:
        rate = _usd_idr_last()
        for c in ("open", "high", "low", "close"):
            out[c] = out[c] * rate
        return out
    keys = out.index.normalize()
    rate = fx.reindex(fx.index.union(keys)).sort_index().ffill().bfill().reindex(keys)
    for c in ("open", "high", "low", "close"):
        out[c] = out[c].to_numpy() * rate.to_numpy()
    return out


def _crypto(asset: Asset, timeframe: str, n: int) -> pd.DataFrame | None:
    base = asset.symbol.upper()
    if base in _indodax_bases():
        try:
            df = _indodax_ohlcv(base, timeframe, n)
        except Exception as e:  # noqa: BLE001 - Indodax gagal: lanjut ke sumber berikutnya
            log.info("Satu koin Indodax gagal (%s), pakai sumber berikutnya", type(e).__name__)
            df = None
        if df is not None and not df.empty:
            _last_source[asset.key] = SRC_INDODAX
            return df
    if base in _toko_idr_bases():
        try:
            df = _toko_ohlcv(base, timeframe, n)
        except Exception as e:  # noqa: BLE001 - Tokocrypto gagal/timeout: pindah ke harga global
            log.info("Satu koin Tokocrypto gagal (%s), pakai harga global", type(e).__name__)
            df = None
        if df is not None and not df.empty:
            _last_source[asset.key] = SRC_TOKO
            return df
    df = _global_ohlcv(base, timeframe, n)
    if df is None or df.empty:
        return None
    _last_source[asset.key] = SRC_GLOBAL
    return _to_idr(df, n, daily=timeframe == "1d")


# ---------- API publik ----------

def fetch_daily(asset: Asset, days: int = 400) -> pd.DataFrame | None:
    try:
        if asset.market == "CRYPTO":
            df = _crypto(asset, "1d", min(days, CRYPTO_MAX_DAYS))
        else:
            df = _yf_history(yf_ticker(asset), min(days, STOCK_MAX_DAYS))
        return _normalize(df, MIN_ROWS)
    except Exception as e:  # noqa: BLE001
        log.warning("Harga harian satu aset %s gagal: %s", asset.market, type(e).__name__)
        return None


def fetch_idx_benchmark(days: int = 400) -> pd.DataFrame | None:
    """Ambil candle harian IHSG (^JKSE) untuk rezim pasar & kekuatan relatif saham Indo."""
    try:
        return _normalize(_yf_history("^JKSE", min(days, STOCK_MAX_DAYS)), MIN_ROWS)
    except Exception as e:  # noqa: BLE001
        log.warning("Indeks acuan IHSG gagal: %s", type(e).__name__)
        return None


def fetch_hourly(asset: Asset, hours: int = 168) -> pd.DataFrame | None:
    try:
        if asset.market == "CRYPTO":
            df = _crypto(asset, "1h", hours)
        else:
            df = _yf_history(yf_ticker(asset), max(2, hours // 6), interval="60m")
            if df is not None:
                df = df.tail(hours)
        return _normalize(df, MIN_HOURLY_ROWS)
    except Exception as e:  # noqa: BLE001
        log.warning("Harga per jam satu aset %s gagal: %s", asset.market, type(e).__name__)
        return None


def fetch_many(assets: list[Asset], days: int = 400) -> tuple[dict[tuple[str, str], pd.DataFrame], list[tuple[str, str]]]:
    frames: dict[tuple[str, str], pd.DataFrame] = {}
    failed: list[tuple[str, str]] = []
    stocks = [a for a in assets if a.market != "CRYPTO"]
    if stocks:
        try:
            raw = _yf_batch([yf_ticker(a) for a in stocks], min(days, STOCK_MAX_DAYS))
        except Exception as e:  # noqa: BLE001
            log.warning("yfinance batch gagal: %s", type(e).__name__)
            raw = {}
        for a in stocks:
            df = _normalize(raw.get(yf_ticker(a)), MIN_ROWS)
            if df is None:
                failed.append(a.key)
            else:
                frames[a.key] = df
                _last_source[a.key] = SRC_YAHOO
    cryptos = [a for a in assets if a.market == "CRYPTO"]
    if cryptos:
        # Hangatkan cache bersama sekali sebelum worker paralel jalan.
        for warm in (_indodax_bases, _toko_idr_bases, _binance_symbols):
            try:
                warm()
            except Exception:  # noqa: BLE001
                pass
        try:
            _usd_idr_series(max(days, 30))
        except Exception:  # noqa: BLE001
            pass
        if len(cryptos) == 1:
            df = fetch_daily(cryptos[0], days)
            if df is None:
                failed.append(cryptos[0].key)
            else:
                frames[cryptos[0].key] = df
        else:
            with ThreadPoolExecutor(max_workers=min(8, len(cryptos))) as pool:
                for a, df in zip(cryptos, pool.map(lambda item: fetch_daily(item, days), cryptos)):
                    if df is None:
                        failed.append(a.key)
                    else:
                        frames[a.key] = df
    return frames, failed


def price_source(asset: Asset) -> str:
    if asset.market != "CRYPTO":
        return SRC_YAHOO
    if asset.key in _last_source:
        return _last_source[asset.key]
    base = asset.symbol.upper()
    if base in _indodax_bases():
        return SRC_INDODAX
    return SRC_TOKO if base in _toko_idr_bases() else SRC_GLOBAL
