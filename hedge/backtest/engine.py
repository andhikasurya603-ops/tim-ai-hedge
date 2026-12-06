"""Backtester aturan: pemindai → level → porsi → siklus, tanpa AI.

Setiap hari simulasi hanya melihat candle sampai hari itu (`df.loc[:hari]`). Rekomendasi yang dibuat dari close hari
itu baru bisa terisi di candle berikutnya. Siklus memakai `hedge.risk.lifecycle.step`, yang identik dengan monitor.
Bagian AI (teknikal, bull/bear, CIO) tidak di-backtest; kandidat diambil dari skor pemindai teratas.
"""
from __future__ import annotations

import logging
import random
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd

from hedge.analysis.indicators import ema
from hedge.analysis.scanner import MAX_PER_MARKET, market_regime, score
from hedge.config import FULL_CONVICTION, MAX_PICKS_PER_MARKET, MAX_TOTAL_RISK_PCT, ROUNDTRIP_FEE_PCT, SIM_START_CAPITAL, Market
from hedge.models import Asset
from hedge.risk.levels import compute_levels
from hedge.risk.lifecycle import FINAL_STATUSES, Bar, RecState, step
from hedge.risk.sizing import drawdown_scale, size_position
from hedge.rules import Rules

log = logging.getLogger(__name__)

MIN_CANDLES: dict[str, int] = {"IDX": 650, "US": 650, "CRYPTO": 365}
USD_IDR = 16_000.0  # kurs tetap untuk simulasi; hasil utama dinilai dalam R, bukan rupiah
EXPIRY_BARS = {"harian": 1, "swing": 15}  # candle harian (swing maks 3 minggu); investasi: 90 hari kalender
INVESTASI_DAYS = 90
FAR = "9999-12-31T00:00:00+00:00"

Fetch = Callable[..., "pd.DataFrame | None"]


@dataclass
class Trade:
    market: str
    symbol: str
    tier: str
    style: str
    opened: str
    closed: str
    entry: float
    exit: float
    outcome: str
    r: float
    pnl: float


@dataclass
class BacktestResult:
    trades: list[Trade] = field(default_factory=list)
    n_trades: int = 0
    win_rate: float = 0.0
    avg_r: float = 0.0
    max_drawdown: float = 0.0
    equity_curve: list[tuple[str, float]] = field(default_factory=list)
    by_market: dict[str, dict] = field(default_factory=dict)
    by_tier: dict[str, dict] = field(default_factory=dict)
    by_style: dict[str, dict] = field(default_factory=dict)
    coverage: dict[str, dict] = field(default_factory=dict)
    decisions: list[dict] = field(default_factory=list)
    rule_version: int | None = None
    months: int = 0
    excluded_styles: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        """Ringkasan untuk disimpan (`rule_proposals.backtest`): tanpa daftar transaksi dan keputusan."""
        return {"rule_version": self.rule_version, "months": self.months, "n_trades": self.n_trades,
                "win_rate": round(self.win_rate, 4), "avg_r": round(self.avg_r, 4),
                "max_drawdown": round(self.max_drawdown, 4), "by_market": self.by_market, "by_tier": self.by_tier,
                "by_style": self.by_style, "coverage": self.coverage, "gaya_dikecualikan": self.excluded_styles}


@dataclass
class Comparison:
    better: bool
    details: dict


def realized_r(*, entry: float, sl: float, tp1_hit: bool, tp1: float, exit_price: float,
               fee_pct: float = 0.0) -> float:
    """R terealisasi: 0,5 × R di TP1 + 0,5 × R di harga keluar sisa, dikurangi estimasi biaya transaksi (fee_pct)."""
    risk = entry - sl
    if risk <= 0:
        return 0.0
    gross = (0.5 * (tp1 - entry) / risk + 0.5 * (exit_price - entry) / risk) if tp1_hit else (exit_price - entry) / risk
    fee_r = (entry * fee_pct / risk) if fee_pct > 0 else 0.0
    return gross - fee_r


def _style(sub: pd.DataFrame) -> str:
    """Aturan sederhana: breakout → harian; selain itu (termasuk tren kuat) → swing."""
    c = float(sub["close"].iloc[-1])
    prior_high = float(sub["high"].iloc[-21:-1].max())
    if c >= prior_high:
        return "harian"
    return "swing"


def _trend_strong(sub: pd.DataFrame) -> bool:
    close = sub["close"]
    return float(close.iloc[-1]) > float(ema(close, 20).iloc[-1]) > float(ema(close, 50).iloc[-1])


def day_picks(by_market: dict[str, list[tuple[Asset, pd.DataFrame]]], day: pd.Timestamp, rules: Rules,
              open_keys: set[tuple[str, str]],
              benchmarks: dict[str, pd.DataFrame] | None = None) -> list[dict]:
    """Pilihan hari `day` dari data ≤ `day` saja: skor pemindai teratas yang punya level, maks 3 per pasar."""
    out: list[dict] = []
    benches = benchmarks or {}
    for market, items in by_market.items():
        bm = benches.get(market)
        bm_sub = bm.loc[:day].dropna() if bm is not None else None
        if bm_sub is not None and market_regime(bm_sub) == "bear":
            # Tetap saring agar di rezim bear hanya ambil aset yang bertahan di atas EMA20.
            bear_mode = True
        else:
            bear_mode = False
        scored = []
        for asset, df in items:
            if (market, asset.symbol) in open_keys or day not in df.index or pd.isna(df.at[day, "close"]):
                continue
            sub = df.loc[:day].dropna()
            if bear_mode and len(sub) >= 20 and float(sub["close"].iloc[-1]) <= float(ema(sub["close"], 20).iloc[-1]):
                continue
            s = score(sub, market, rules, benchmark=bm_sub)
            if s is not None:
                scored.append((s, asset, sub))
        scored.sort(key=lambda x: (-x[0], x[1].symbol))
        n = 0
        for s, asset, sub in scored[:MAX_PER_MARKET]:
            style = _style(sub)
            lv = compute_levels(sub, market, asset.tier, style, rules)
            if lv is None:
                continue
            out.append({"day": day, "market": market, "symbol": asset.symbol, "tier": asset.tier, "style": style,
                        "score": round(s, 6), "trend_kuat": _trend_strong(sub),
                        "levels": (lv.entry_low, lv.entry_high, lv.sl, lv.tp1, lv.tp2, round(lv.atr, 10))})
            n += 1
            if n >= MAX_PICKS_PER_MARKET:
                break
    return out


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "_", s)


def _load(asset: Asset, fetch: Fetch, cache_dir: Path | None, memo: dict) -> pd.DataFrame | None:
    key = (asset.market, asset.symbol)
    if key in memo:
        return memo[key]
    path = cache_dir / f"{asset.market}_{_safe(asset.symbol)}_{date.today():%Y%m%d}.parquet" if cache_dir else None
    df = None
    if path is not None and path.exists():
        df = pd.read_parquet(path)
    else:
        try:
            df = fetch(asset, days=800)
        except Exception as e:  # noqa: BLE001 — satu aset gagal tidak menghentikan backtest
            log.info("Data backtest gagal: %s", type(e).__name__)
            df = None
        if df is not None and path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(path)
    memo[key] = df
    return df


def _stats(trades: list[Trade]) -> dict:
    n = len(trades)
    return {"n": n, "win_rate": round(sum(t.r > 0 for t in trades) / n, 4) if n else 0.0,
            "avg_r": round(sum(t.r for t in trades) / n, 4) if n else 0.0}


def _group(trades: list[Trade], attr: str) -> dict[str, dict]:
    g: dict[str, list[Trade]] = defaultdict(list)
    for t in trades:
        g[getattr(t, attr)].append(t)
    return {k: _stats(v) for k, v in sorted(g.items())}


def _max_drawdown(curve: list[tuple[str, float]]) -> float:
    peak, dd = 0.0, 0.0
    for _, eq in curve:
        peak = max(peak, eq)
        if peak > 0:
            dd = max(dd, (peak - eq) / peak)
    return dd


@dataclass
class _Open:
    pick: dict
    rec: RecState
    units: float
    fx: float
    bars: int = 0
    tp1_hit: bool = False
    expiry_day: pd.Timestamp | None = None


def run_backtest(rules: Rules, markets: list[Market], months: int = 18, universe_sample: int = 150, seed: int = 7,
                 *, assets: dict[str, list[Asset]] | None = None, fetch: Fetch | None = None,
                 cache_dir: Path | str | None = None, frames_memo: dict | None = None,
                 start_capital: float = SIM_START_CAPITAL,
                 exclude_styles: frozenset[str] = frozenset(),
                 benchmarks: dict[str, pd.DataFrame] | None = None) -> BacktestResult:
    """Simulasi harian `months` bulan terakhir. `assets`/`fetch` bisa diganti (tes); default dari DB dan adapter harga."""
    if fetch is None:
        from hedge.data.prices import fetch_daily as fetch
    memo = frames_memo if frames_memo is not None else {}
    cdir = Path(cache_dir) if cache_dir else None
    by_market: dict[str, list[tuple[Asset, pd.DataFrame]]] = {}
    coverage: dict[str, dict] = {}
    for m in markets:
        if assets is not None:
            universe = list(assets.get(m, []))
        else:
            from hedge.store import db
            universe = db.load_assets(m)
        universe.sort(key=lambda a: a.symbol)
        sample = random.Random(f"{seed}:{m}").sample(universe, min(universe_sample, len(universe)))
        ok, short, missing = [], [], []
        for a in sample:
            df = _load(a, fetch, cdir, memo)
            if df is None or df.empty:
                missing.append(a.symbol)
            elif len(df) < MIN_CANDLES[m]:
                short.append(a.symbol)
            else:
                ok.append((a, df.sort_index()))
        by_market[m] = ok
        coverage[m] = {"sampel": len(sample), "cukup_data": len(ok), "kurang_data": sorted(short),
                       "tanpa_data": sorted(missing), "min_candle": MIN_CANDLES[m]}

    all_days = sorted({d for items in by_market.values() for _, df in items for d in df.index})
    res = BacktestResult(coverage=coverage, rule_version=rules.version, months=months,
                         excluded_styles=sorted(exclude_styles))
    if not all_days:
        res.equity_curve = [("", float(start_capital))]
        return res
    end = all_days[-1]
    start = end - pd.DateOffset(months=months)
    days = [d for d in all_days if d > start]
    for m in markets:
        items = by_market[m]
        first = min((df.index[0] for _, df in items), default=None)
        coverage[m]["periode"] = (f"{max(start, first):%Y-%m-%d}…{end:%Y-%m-%d}" if first is not None else "-")

    equity = float(start_capital)
    peak_equity = equity
    curve: list[tuple[str, float]] = []
    open_: list[_Open] = []
    frames = {(m, a.symbol): df for m, items in by_market.items() for a, df in items}
    benches = dict(benchmarks or {})
    if "CRYPTO" not in benches and ("CRYPTO", "BTC") in frames:
        benches["CRYPTO"] = frames[("CRYPTO", "BTC")]
    if "US" not in benches and ("US", "SPY") in frames:
        benches["US"] = frames[("US", "SPY")]
    trades: list[Trade] = []
    for day in days:
        # 1. majukan rekomendasi terbuka dengan candle hari ini
        still: list[_Open] = []
        for o in open_:
            df = frames[(o.pick["market"], o.pick["symbol"])]
            if day not in df.index or pd.isna(df.at[day, "close"]):
                still.append(o)
                continue
            row = df.loc[day]
            bar = Bar(float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"]))
            rec, events = step(o.rec, bar, day.isoformat())
            o.bars += 1
            o.tp1_hit = o.tp1_hit or any(e.kind == "tp1" for e in events)
            rec = replace(rec, last_price=bar.close)
            expired = (o.bars >= EXPIRY_BARS[o.pick["style"]] if o.pick["style"] in EXPIRY_BARS
                       else day >= o.expiry_day)
            if rec.status not in FINAL_STATUSES and expired:
                rec, more = step(replace(rec, expires_at=day.isoformat()), None, day.isoformat())
                events += more
            o.rec = rec
            if rec.status in FINAL_STATUSES:
                if rec.status != "tidak_terisi":
                    exit_price = events[-1].price
                    entry = float(rec.entry_price)
                    lv = o.pick["levels"]
                    fee = ROUNDTRIP_FEE_PCT.get(o.pick["market"], 0.0)
                    r = realized_r(entry=entry, sl=lv[2], tp1_hit=o.tp1_hit, tp1=lv[3], exit_price=exit_price,
                                   fee_pct=fee)
                    pnl = r * o.units * (entry - lv[2]) * o.fx
                    equity += pnl
                    peak_equity = max(peak_equity, equity)
                    trades.append(Trade(o.pick["market"], o.pick["symbol"], o.pick["tier"], o.pick["style"],
                                        f"{o.pick['day']:%Y-%m-%d}", f"{day:%Y-%m-%d}", entry, exit_price, rec.status,
                                        round(r, 6), round(pnl, 2)))
            else:
                still.append(o)
        open_ = still
        curve.append((f"{day:%Y-%m-%d}", round(equity, 2)))

        # 2. pilihan baru dari close hari ini (terisi paling cepat candle berikutnya)
        keys = {(o.pick["market"], o.pick["symbol"]) for o in open_}
        dd_scale = drawdown_scale(equity, peak_equity)
        open_risk = sum(max(0.0, ((o.rec.entry_price or ((o.rec.entry_low + o.rec.entry_high) / 2)) - o.rec.stop_current)
                            * o.units * o.fx) for o in open_)
        max_risk_room = MAX_TOTAL_RISK_PCT * equity - open_risk
        for p in day_picks(by_market, day, rules, keys, benchmarks=benches or None):
            if p["style"] in exclude_styles:
                continue  # mis. harian: butuh candle per jam, di candle harian TP tidak mungkin tercapai
            res.decisions.append(p)
            if max_risk_room <= 1e-9:
                continue
            el, eh, sl, tp1, tp2, a = p["levels"]
            fx = USD_IDR if p["market"] == "US" else 1.0
            try:
                s = size_position(equity, p["market"], p["tier"], FULL_CONVICTION, (el + eh) / 2, sl, fx, rules,
                                  risk_scale=dd_scale)
            except ValueError:
                continue
            if s.units <= 0:
                continue
            pick_risk = s.risk_pct * equity
            if pick_risk > max_risk_room:
                continue
            max_risk_room -= pick_risk
            rec = RecState(status="menunggu", entry_low=el, entry_high=eh, sl=sl, tp1=tp1, tp2=tp2, atr=a,
                           trail_mult=rules.sl_atr_mult[p["style"]], high_since=eh, stop_current=sl, expires_at=FAR)
            exp = day + pd.Timedelta(days=INVESTASI_DAYS) if p["style"] not in EXPIRY_BARS else None
            open_.append(_Open(pick=p, rec=rec, units=s.units, fx=fx, expiry_day=exp))

    for m in markets:
        coverage[m]["terbuka_di_akhir"] = sum(1 for o in open_ if o.pick["market"] == m)
    res.trades = trades
    res.n_trades = len(trades)
    st = _stats(trades)
    res.win_rate, res.avg_r = st["win_rate"], st["avg_r"]
    res.equity_curve = curve or [("", float(start_capital))]
    res.max_drawdown = round(_max_drawdown(res.equity_curve), 6)
    res.by_market, res.by_tier, res.by_style = (_group(trades, "market"), _group(trades, "tier"),
                                                _group(trades, "style"))
    return res


DD_TOLERANCE = 1.2


def _halves_avg_r(res: BacktestResult, mid: str) -> tuple[float | None, float | None]:
    """Rata-rata R transaksi yang dibuka sebelum dan sesudah tanggal `mid`."""
    a = [t.r for t in res.trades if t.opened < mid]
    b = [t.r for t in res.trades if t.opened >= mid]
    return (sum(a) / len(a) if a else None, sum(b) / len(b) if b else None)


def compare_results(current: BacktestResult, proposed: BacktestResult) -> Comparison:
    """Lebih baik = rata-rata R per transaksi lebih tinggi DAN max drawdown ≤ 1,2× aturan sekarang DAN tidak lebih
    buruk di paruh awal maupun paruh akhir periode (cek konsistensi waktu, menahan overfitting)."""
    reasons = []
    if proposed.n_trades == 0:
        reasons.append("usulan tidak menghasilkan transaksi")
    if proposed.avg_r <= current.avg_r:
        reasons.append("rata-rata R tidak lebih baik")
    if proposed.max_drawdown > DD_TOLERANCE * current.max_drawdown + 1e-12:
        reasons.append("max drawdown lebih buruk dari 1,2× aturan sekarang")
    days = [d for d, _ in current.equity_curve if d]
    halves = {}
    if days and current.trades and proposed.trades:
        mid = days[len(days) // 2]
        (c1, c2), (p1, p2) = _halves_avg_r(current, mid), _halves_avg_r(proposed, mid)
        halves = {"tengah": mid, "sekarang": [c1, c2], "usulan": [p1, p2]}
        if any(c is not None and (p is None or p < c) for c, p in ((c1, p1), (c2, p2))):
            reasons.append("tidak konsisten: lebih buruk di salah satu paruh periode (indikasi overfitting)")
    return Comparison(better=not reasons, details={
        "sekarang": {"n": current.n_trades, "avg_r": round(current.avg_r, 4), "win_rate": round(current.win_rate, 4),
                     "max_drawdown": round(current.max_drawdown, 4)},
        "usulan": {"n": proposed.n_trades, "avg_r": round(proposed.avg_r, 4), "win_rate": round(proposed.win_rate, 4),
                   "max_drawdown": round(proposed.max_drawdown, 4)},
        "alasan_tolak": reasons,
        "paruh_periode": halves,
        "gaya_dikecualikan": sorted(set(current.excluded_styles) | set(proposed.excluded_styles))})


def compare(current: Rules, proposed: Rules, *, markets: list[Market] | None = None, **kw) -> Comparison:
    """Backtest kedua aturan dengan sampel dan data yang sama (data diambil sekali)."""
    markets = markets or ["IDX", "US", "CRYPTO"]
    memo = kw.pop("frames_memo", None) or {}
    cur = run_backtest(current, markets, frames_memo=memo, **kw)
    prop = run_backtest(proposed, markets, frames_memo=memo, **kw)
    c = compare_results(cur, prop)
    c.details["backtest_sekarang"] = cur.summary()
    c.details["backtest_usulan"] = prop.summary()
    return c


__all__ = ["BacktestResult", "Comparison", "Trade", "asdict", "compare", "compare_results", "day_picks",
           "realized_r", "run_backtest"]
