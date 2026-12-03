from datetime import datetime, timezone

import numpy as np
import pandas as pd

from hedge.onchain import labels
from hedge.risk import health
from hedge.risk.levels import compute_levels_intraday

NOW = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)
BINANCE = "0xf977814e90da44bfa03b6295a0616a897441acec"  # Binance 8 (data/exchange_wallets.csv)


def hourly(n, start=100.0, step=0.2, vol=1_000_000.0):
    idx = pd.date_range("2026-11-01", periods=n, freq="h")
    close = np.array([start + step * i + (1.5 if i % 2 else -1.5) for i in range(n)])
    return pd.DataFrame({"open": close - 0.5, "high": close + 2.0, "low": close - 2.0, "close": close,
                         "volume": vol}, index=idx)


def goplus(**flags):
    base = {k: "0" for k in ("is_honeypot", "is_mintable", "can_take_back_ownership", "hidden_owner",
                             "is_blacklisted", "transfer_pausable", "cannot_sell_all", "cannot_buy")}
    base.update(flags)
    base.setdefault("owner_address", "0x1111111111111111111111111111111111111111")
    base.setdefault("holders", [{"address": f"0x{i:040x}", "percent": "0.02"} for i in range(1, 15)])
    return base


class Db:
    def __init__(self, contracts=None, cats=None):
        self.contracts = contracts if contracts is not None else [
            {"symbol": "NEWC", "chain": "ethereum", "address": "0xabc", "decimals": 18}]
        self.cats = cats or []

    def contracts_for(self, symbols):
        return [c for c in self.contracts if c["symbol"] in symbols]

    def catalysts_between(self, d1, d2, keys=None):
        return self.cats

    def wallet_labels(self):
        return {}


def setup(monkeypatch, sec, db=None, df=None):
    monkeypatch.setattr(health, "db", db or Db())
    monkeypatch.setattr(labels, "db", db or Db())
    labels.reset_cache()
    monkeypatch.setattr(health, "_goplus", lambda chain, address, client=None: sec)
    monkeypatch.setattr(health, "_pools", lambda chain, address: [])
    monkeypatch.setattr(health.prices, "fetch_hourly", lambda asset, hours=48: hourly(48) if df is None else df)


def test_honeypot_flag_fails_health(monkeypatch):
    setup(monkeypatch, goplus(is_honeypot="1"))
    h = health.check_health("NEWC", now=NOW)
    assert not h.ok and h.security_flags["is_honeypot"] is True
    assert any("honeypot" in r for r in h.reasons)


def test_owner_dependent_flag_ignored_when_ownership_renounced(monkeypatch):
    setup(monkeypatch, goplus(is_blacklisted="1", transfer_pausable="1",
                              owner_address="0x0000000000000000000000000000000000000000"))
    h = health.check_health("NEWC", now=NOW)
    assert h.ok, h.reasons
    assert h.security_flags["is_blacklisted"] is True  # tetap dicatat, tapi tidak memblokir


def test_exchange_wallets_excluded_from_top10(monkeypatch):
    holders = [{"address": BINANCE, "percent": "0.60"}] + \
              [{"address": f"0x{i:040x}", "percent": "0.03"} for i in range(1, 15)]
    setup(monkeypatch, goplus(holders=holders))
    h = health.check_health("NEWC", now=NOW)
    assert abs(h.top10_pct - 0.30) < 1e-9 and h.ok


def test_concentrated_holders_fail(monkeypatch):
    holders = [{"address": f"0x{i:040x}", "percent": "0.08"} for i in range(1, 12)]
    setup(monkeypatch, goplus(holders=holders))
    h = health.check_health("NEWC", now=NOW)
    assert not h.ok and any("10 holder teratas" in r for r in h.reasons)


def test_unknown_unlock_noted_but_not_failing(monkeypatch):
    db = Db(cats=[{"date": "2026-12-20", "market": "CRYPTO", "symbol": "NEWC", "kind": "unlock",
                   "data": {"pct_circ": None}}])
    setup(monkeypatch, goplus(), db=db)
    h = health.check_health("NEWC", now=NOW)
    assert h.ok and h.unlock_30d_pct is None and any("tidak diketahui" in r for r in h.reasons)


def test_big_unlock_and_low_volume_fail(monkeypatch):
    db = Db(cats=[{"date": "2026-12-20", "market": "CRYPTO", "symbol": "NEWC", "kind": "unlock",
                   "data": {"pct_circ": 7.5}}])
    setup(monkeypatch, goplus(), db=db, df=hourly(48, vol=1.0))
    h = health.check_health("NEWC", now=NOW)
    assert not h.ok and h.unlock_30d_pct == 0.075
    assert any("unlock" in r for r in h.reasons) and any("volume" in r.lower() for r in h.reasons)


def test_native_coin_without_contract_uses_volume_and_unlock(monkeypatch):
    setup(monkeypatch, None, db=Db(contracts=[]))
    monkeypatch.setattr(health, "_coin_contracts", lambda symbol: [])
    h = health.check_health("NEWC", now=NOW)
    assert h.ok and h.top10_pct is None and h.security_flags == {}


def test_goplus_down_fails_closed(monkeypatch):
    setup(monkeypatch, None)

    def down(chain, address, client=None):
        raise RuntimeError("GoPlus mati")

    monkeypatch.setattr(health, "_goplus", down)
    h = health.check_health("NEWC", now=NOW)
    assert not h.ok and any("keamanan kontrak" in r for r in h.reasons)


def test_intraday_levels_need_48_candles():
    assert compute_levels_intraday(hourly(47), "CRYPTO", "MICIN") is None
    df = hourly(120)
    df.loc[df.index[-30], "high"] = 400.0  # resistance jauh di atas → RR ≥ 1:3
    lv = compute_levels_intraday(df, "CRYPTO", "MICIN")
    assert lv is not None and lv.rr >= 3.0 and lv.sl < lv.entry_low < lv.entry_high < lv.tp1 < lv.tp2
