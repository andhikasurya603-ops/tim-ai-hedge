from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from hedge.data import listings
from hedge.onchain import smartmoney
from hedge.onchain.anomaly import Activity
from hedge.pipeline import onchain
from tests.test_anomaly import EXCH, NOW, POOL, Db, addr, job, label, tr  # noqa: F401  (fixture)

T0 = datetime(2026, 9, 1, tzinfo=timezone.utc)


def act(a, sym, d, amount, day):
    return Activity(chain="ethereum", address=a, symbol=sym, direction=d, amount=amount, tx_hash=f"{a}{sym}{day}{d}",
                    at=T0 + timedelta(days=day))


def prices_for(seq):
    idx = pd.date_range(T0.date(), periods=len(seq), freq="D")
    return pd.Series(seq, index=idx)


def test_fifo_pairs_and_return():
    px = {"AAA": prices_for([100, 100, 150, 200, 50, 100])}
    acts = [act(addr(1), "AAA", "beli", 10, 0), act(addr(1), "AAA", "beli", 10, 2),  # 10@100, 10@150
            act(addr(1), "AAA", "jual", 15, 3),  # FIFO: 10@100 + 5@150 → jual @200
            act(addr(1), "AAA", "jual", 5, 4)]  # sisa 5@150 → jual @50
    (w,) = smartmoney.score_wallets(acts, px, min_trades=1)
    assert w.trades == 2 and w.win_rate == 0.5
    cost = 10 * 100 + 5 * 150 + 5 * 150
    pnl = (15 * 200 - (10 * 100 + 5 * 150)) + (5 * 50 - 5 * 150)
    assert abs(w.realized_return - pnl / cost) < 1e-9


def test_min_5_trades_required():
    px = {"AAA": prices_for([100 + i for i in range(30)])}
    acts = []
    for k in range(4):
        acts += [act(addr(2), "AAA", "beli", 1, 2 * k), act(addr(2), "AAA", "jual", 1, 2 * k + 1)]
    assert smartmoney.score_wallets(acts, px) == []
    acts += [act(addr(2), "AAA", "beli", 1, 20), act(addr(2), "AAA", "jual", 1, 21)]
    (w,) = smartmoney.score_wallets(acts, px)
    assert w.trades == 5 and w.win_rate == 1.0 and w.realized_return > 0


class SmDb:
    def __init__(self, labels):
        self.labels = dict(labels)
        self.settings = {}
        self.upserts = []

    def get_setting(self, k):
        return self.settings.get(k)

    def set_setting(self, k, v):
        self.settings[k] = v

    def wallet_labels(self):
        return dict(self.labels)

    def upsert_wallet(self, chain, address, label, *, score=None, first_seen=None, notes=None):
        self.labels[(chain, address)] = label
        self.upserts.append((address, label, score))

    def activity_since(self, since):
        return []


def test_label_removed_when_score_drops(monkeypatch):
    db = SmDb({("ethereum", addr(5)): "smart_money", ("ethereum", EXCH): "exchange"})
    monkeypatch.setattr(smartmoney, "db", db)
    good = smartmoney.WalletScore("ethereum", addr(6), trades=6, win_rate=0.8, realized_return=0.4)
    bad = smartmoney.WalletScore("ethereum", addr(5), trades=6, win_rate=0.3, realized_return=-0.1)
    exch = smartmoney.WalletScore("ethereum", EXCH, trades=9, win_rate=0.9, realized_return=0.9)
    monkeypatch.setattr(smartmoney, "_scores", lambda now: [good, bad, exch])
    r = smartmoney.refresh_smart_money(NOW)
    assert db.labels[("ethereum", addr(6))] == "smart_money"
    assert db.labels[("ethereum", addr(5))] == "lainnya"
    assert db.labels[("ethereum", EXCH)] == "exchange"  # label exchange tidak pernah ditimpa
    assert r == (1, 1)
    assert smartmoney.refresh_smart_money(NOW + timedelta(days=1)) is None  # sekali per minggu


def test_smart_money_alert_only_for_listed_coins(job, monkeypatch):  # noqa: F811
    db, sent, calls = job
    sm = addr(77)
    LBL = {POOL: "pool", EXCH: "exchange", sm: "smart_money"}
    monkeypatch.setattr(onchain.labels, "label_of", lambda c, a: LBL.get(a))
    monkeypatch.setattr(onchain.evm, "evm_transfers", lambda chain_id, contract, since_block, *, client=None,
                        allow_near=False: ([tr(POOL, sm, 50, tx="0xsm")], since_block + 1))
    monkeypatch.setattr(onchain, "refresh_smart_money", lambda now: None)
    monkeypatch.setattr(listings, "crypto_listings", lambda *a, **k: listings.CryptoListings(by_symbol={}, live={}))
    onchain.run_onchain(NOW)
    assert not [s for s in sent if s.startswith("🧠")]
    monkeypatch.setattr(listings, "crypto_listings", lambda *a, **k: listings.CryptoListings(
        by_symbol={"NEWC": ["Tokocrypto"]}, live={"Tokocrypto": True}))
    db.intel.clear()
    onchain.run_onchain(NOW + timedelta(minutes=15))
    (msg,) = [s for s in sent if s.startswith("🧠")]
    assert "Smart money membeli" in msg and "NEWC" in msg and "Tokocrypto" in msg
