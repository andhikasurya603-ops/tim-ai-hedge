"""Metrik fundamental saham dari yfinance (gratis) dengan cache 7 hari di DB. Gagal → dict kosong."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

import pandas as pd

log = logging.getLogger(__name__)

CACHE_KEY = "fundamental_cache"
CACHE_TTL = timedelta(days=7)
CACHE_MAX = 400

FIELDS = {
    "laba_bersih": "netIncomeToCommon",
    "eps": "trailingEps",
    "pertumbuhan_pendapatan": "revenueGrowth",
    "pertumbuhan_laba": "earningsGrowth",
    "der": "debtToEquity",
    "per": "trailingPE",
    "pbv": "priceToBook",
    "roe": "returnOnEquity",
    "margin_laba": "profitMargins",
    "arus_kas_bebas": "freeCashflow",
    "dividen_yield": "dividendYield",
    "sektor": "sector",
}


def _db_get(key: str):
    if not os.environ.get("SUPABASE_URL"):
        return None
    try:
        from hedge.store import db

        return db.get_setting(key)
    except Exception as e:  # noqa: BLE001
        log.debug("Baca cache fundamental gagal: %s", type(e).__name__)
        return None


def _db_set(key: str, value) -> None:
    if not os.environ.get("SUPABASE_URL"):
        return
    try:
        from hedge.store import db

        db.set_setting(key, value)
    except Exception as e:  # noqa: BLE001
        log.debug("Simpan cache fundamental gagal: %s", type(e).__name__)


def _fresh(entry: object, now: datetime) -> dict | None:
    if not isinstance(entry, dict) or not isinstance(entry.get("data"), dict):
        return None
    ts = entry.get("ts")
    if not ts:
        return None
    try:
        at = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return entry["data"] if now - at <= CACHE_TTL else None


def _prune(cache: dict, now: datetime) -> dict:
    fresh = {k: v for k, v in cache.items() if _fresh(v, now) is not None}
    if len(fresh) <= CACHE_MAX:
        return fresh
    ordered = sorted(fresh.items(), key=lambda kv: str(kv[1].get("ts", "")), reverse=True)[:CACHE_MAX]
    return dict(ordered)


def _pick_row(df, names: tuple[str, ...]) -> pd.Series | None:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return None
    for n in names:
        if n in df.index:
            s = pd.to_numeric(df.loc[n], errors="coerce").dropna()
            if not s.empty:
                return s
    return None


def _pair(s: pd.Series | None) -> tuple[float, float] | None:
    if s is None or len(s) < 2:
        return None
    return float(s.iloc[0]), float(s.iloc[1])


def _is_fin_sector(sector: object) -> bool:
    sec = str(sector or "").strip().lower()
    return sec in {"financial services", "financial", "banks", "insurance"} or "bank" in sec or "financ" in sec


def statement_scores(
    inc: pd.DataFrame | None,
    bal: pd.DataFrame | None,
    cf: pd.DataFrame | None,
    *,
    quarterly_inc: pd.DataFrame | None = None,
    mcap: float | None = None,
    sector: str | None = None,
) -> dict:
    """Hitung Piotroski F-Score (0–9), Altman Z-Score, kualitas akrual, dan sinyal PEAD kuartalan."""
    out: dict = {}
    ni = _pick_row(inc, ("Net Income", "Net Income Common Stockholders", "Net Income Continuous Operations"))
    rev = _pick_row(inc, ("Total Revenue", "Operating Revenue", "Revenue"))
    gp = _pick_row(inc, ("Gross Profit",))
    ebit = _pick_row(inc, ("EBIT", "Operating Income"))
    assets = _pick_row(bal, ("Total Assets",))
    cur_a = _pick_row(bal, ("Current Assets", "Total Current Assets"))
    cur_l = _pick_row(bal, ("Current Liabilities", "Total Current Liabilities"))
    lt_debt = _pick_row(bal, ("Long Term Debt", "Long Term Debt And Capital Lease Obligation", "Total Debt"))
    tot_liab = _pick_row(bal, ("Total Liabilities Net Minority Interest", "Total Liabilities"))
    ret_earn = _pick_row(bal, ("Retained Earnings",))
    equity = _pick_row(bal, ("Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"))
    shares = _pick_row(bal, ("Ordinary Shares Number", "Share Issued", "Diluted Average Shares"))
    ocf = _pick_row(cf, ("Operating Cash Flow", "Cash Flow From Continuing Operating Activities"))

    ni_p, assets_p, ocf_p = _pair(ni), _pair(assets), _pair(ocf)
    if ni_p and assets_p and ocf_p and assets_p[0] > 0 and assets_p[1] > 0:
        try:
            from financetoolkit.models import get_piotroski_score

            roa0, roa1 = ni_p[0] / assets_p[0], ni_p[1] / assets_p[1]
            cfo0 = ocf_p[0]
            lev_p = _pair(lt_debt)
            lev0 = (lev_p[0] / assets_p[0]) if lev_p else 0.0
            lev1 = (lev_p[1] / assets_p[1]) if lev_p else 0.0
            ca_p, cl_p = _pair(cur_a), _pair(cur_l)
            cr0 = (ca_p[0] / cl_p[0]) if (ca_p and cl_p and cl_p[0] > 0) else 1.0
            cr1 = (ca_p[1] / cl_p[1]) if (ca_p and cl_p and cl_p[1] > 0) else 1.0
            sh_p = _pair(shares)
            sh0, sh1 = sh_p if sh_p else (1.0, 1.0)
            rev_p, gp_p = _pair(rev), _pair(gp)
            gm0 = (gp_p[0] / rev_p[0]) if (gp_p and rev_p and rev_p[0] > 0) else 0.0
            gm1 = (gp_p[1] / rev_p[1]) if (gp_p and rev_p and rev_p[1] > 0) else 0.0
            at0 = (rev_p[0] / assets_p[0]) if rev_p else 0.0
            at1 = (rev_p[1] / assets_p[1]) if rev_p else 0.0

            def _df(val: float) -> pd.DataFrame:
                return pd.DataFrame({"c": [bool(val)]})

            f_df = get_piotroski_score(
                _df(roa0 > 0),
                _df(cfo0 > 0),
                _df(roa0 > roa1),
                _df(cfo0 > ni_p[0]),
                _df(lev0 <= lev1),
                _df(cr0 > cr1),
                _df(sh0 <= sh1),
                _df(gm0 > gm1),
                _df(at0 > at1),
            )
            out["piotroski_f"] = int(f_df.iloc[0, 0])
            out["kualitas_akrual"] = round((cfo0 - ni_p[0]) / assets_p[0], 4)
        except Exception as e:  # noqa: BLE001
            log.debug("Piotroski gagal: %s", type(e).__name__)

    if not _is_fin_sector(sector) and assets is not None and float(assets.iloc[0]) > 0:
        a0 = float(assets.iloc[0])
        if cur_a is not None and cur_l is not None and ret_earn is not None and ebit is not None and tot_liab is not None and rev is not None:
            tl0 = float(tot_liab.iloc[0])
            eq_val = float(mcap) if (mcap and mcap > 0) else (float(equity.iloc[0]) if equity is not None else 0.0)
            if tl0 > 0 and eq_val > 0:
                try:
                    from financetoolkit.models import get_altman_z_score

                    wc = (float(cur_a.iloc[0]) - float(cur_l.iloc[0])) / a0
                    re_a = float(ret_earn.iloc[0]) / a0
                    ebit_a = float(ebit.iloc[0]) / a0
                    eq_tl = eq_val / tl0
                    s_a = float(rev.iloc[0]) / a0
                    z = get_altman_z_score(wc, re_a, ebit_a, eq_tl, s_a)
                    out["altman_z"] = round(float(z), 2)
                except Exception as e:  # noqa: BLE001
                    log.debug("Altman Z gagal: %s", type(e).__name__)

    if quarterly_inc is not None and isinstance(quarterly_inc, pd.DataFrame) and not quarterly_inc.empty:
        try:
            from hedge.intel.earnings_result import compute_metrics

            qm = compute_metrics(quarterly_inc)
            if qm:
                if qm.get("rev_yoy_pct") is not None:
                    out["rev_yoy_pct"] = qm["rev_yoy_pct"]
                if qm.get("laba_yoy_pct") is not None:
                    out["laba_yoy_pct"] = qm["laba_yoy_pct"]
                m_now, m_prev = qm.get("margin_bersih_pct"), qm.get("margin_sebelumnya_pct")
                rev_yoy = qm.get("rev_yoy_pct") or 0.0
                ni_yoy = qm.get("laba_yoy_pct") or 0.0
                ni_qoq = qm.get("laba_qoq_pct") or 0.0
                margin_up = m_now is not None and m_prev is not None and m_now > m_prev
                out["pead_kuat"] = bool(ni_yoy >= 15.0 and rev_yoy >= 5.0 and (ni_qoq > 0 or margin_up))
        except Exception as e:  # noqa: BLE001
            log.debug("PEAD kuartalan gagal: %s", type(e).__name__)
    return out


def _edgar_us_enrich(symbol: str, out: dict) -> None:
    """Lengkapi metrik fundamental saham US dari SEC EDGAR XBRL (`edgartools`) bila SEC_USER_AGENT tersedia."""
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if "@" not in ua:
        return
    try:
        from edgar import Company, set_identity

        set_identity(ua)
        comp = Company(symbol)
        facts = comp.get_facts()
        if facts is None:
            return
        if "piotroski_f" not in out:
            inc = facts.income_statement(periods=2, annual=True) if hasattr(facts, "income_statement") else None
            bal = facts.balance_sheet(periods=2, annual=True) if hasattr(facts, "balance_sheet") else None
            cf = facts.cashflow_statement(periods=2, annual=True) if hasattr(facts, "cashflow_statement") else None
            if any(x is not None for x in (inc, bal, cf)):
                to_df = lambda f: f.to_dataframe() if hasattr(f, "to_dataframe") else None  # noqa: E731
                extra = statement_scores(to_df(inc), to_df(bal), to_df(cf), sector=out.get("sektor"))
                for k, v in extra.items():
                    out.setdefault(k, v)
    except Exception as e:  # noqa: BLE001
        log.debug("edgartools enrich gagal: %s", type(e).__name__)


def metrics(symbol: str, market: str, *, use_cache: bool = True, now: datetime | None = None) -> dict:
    import yfinance as yf

    now = now or datetime.now(timezone.utc)
    ckey = f"{market.upper()}:{symbol.upper()}"
    cache: dict = {}
    if use_cache:
        raw = _db_get(CACHE_KEY)
        if isinstance(raw, dict):
            cache = raw
            hit = _fresh(cache.get(ckey), now)
            if hit is not None:
                return dict(hit)

    ticker = f"{symbol}.JK" if market == "IDX" else symbol
    try:
        tk = yf.Ticker(ticker)
        info = tk.info or {}
    except Exception as e:  # noqa: BLE001
        log.warning("Fundamental satu aset gagal: %s", type(e).__name__)
        return {}
    out = {k: info.get(v) for k, v in FIELDS.items() if info.get(v) is not None}
    try:
        inc = getattr(tk, "income_stmt", None)
        bal = getattr(tk, "balance_sheet", None)
        cf = getattr(tk, "cashflow", None)
        q_inc = getattr(tk, "quarterly_income_stmt", None)
        if any(isinstance(x, pd.DataFrame) and not x.empty for x in (inc, bal, cf, q_inc)):
            out.update(statement_scores(
                inc, bal, cf, quarterly_inc=q_inc, mcap=info.get("marketCap"), sector=out.get("sektor"),
            ))
    except Exception as e:  # noqa: BLE001
        log.debug("Hitung skor laporan keuangan gagal: %s", type(e).__name__)
    if market == "US" and "piotroski_f" not in out:
        _edgar_us_enrich(symbol, out)
    if use_cache and out:
        nxt = _prune({**cache, ckey: {"ts": now.isoformat(), "data": out}}, now)
        _db_set(CACHE_KEY, nxt)
    return out
