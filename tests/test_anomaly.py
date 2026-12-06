from datetime import datetime, timedelta, timezone

import pytest

from hedge.onchain import anomaly, quota
from hedge.onchain.quota import Transfer
from hedge.pipeline import onchain

NOW = datetime(2026, 12, 4, 3, 0, tzinfo=timezone.utc)
POOL = "0x" + "a" * 40
EXCH = "0xf977814e90da44bfa03b6295a0616a897441acec"  # Binance 8
TEAM = "0x" + "7" * 40
LBL = {POOL: "pool", EXCH: "exchange", TEAM: "tim"}


def label(chain, addr):
    return LBL.get(addr)


def addr(i):
    return f"0x{i:040x}"


def tr(frm, to, amount, minutes_ago=0, tx=None):
    return Transfer(chain="ethereum", tx_hash=tx or f"0x{abs(hash((frm, to, amount, minutes_ago))):x}",
                    from_addr=frm, to_addr=to, amount=amount, at=NOW - timedelta(minutes=minutes_ago))


def test_classify_directions_from_labels():
    acts = anomaly.classify([tr(POOL, addr(1), 10), tr(addr(2), POOL, 5), tr(addr(3), EXCH, 7),
                             tr(EXCH, addr(4), 3), tr(addr(5), addr(6), 1)], label, symbol="NEWC")
    got = {(a.address, a.direction) for a in acts}
    assert got == {(addr(1), "beli"), (addr(2), "jual"), (addr(3), "ke_exchange"), (addr(4), "dari_exchange"),
                   (addr(5), "transfer")}
    assert all(a.symbol == "NEWC" for a in acts)


def test_repeat_buys_detected():
    acts = anomaly.classify([tr(POOL, addr(1), 400, m) for m in (10, 200, 600)], label, symbol="NEWC")
    sig = anomaly.detect("NEWC", acts, volume_24h=100_000, circulating=1e9, now=NOW, labels=label)
    (s,) = [x for x in sig if x.kind == "akumulasi_berulang"]
    assert s.addresses == [addr(1)] and abs(s.strength - 0.012) < 1e-9
    small = anomaly.classify([tr(POOL, addr(1), 10, m) for m in (10, 200, 600)], label, symbol="NEWC")
    assert not anomaly.detect("NEWC", small, volume_24h=100_000, circulating=1e9, now=NOW, labels=label)


def test_pool_and_exchange_not_counted_as_buyers():
    acts = anomaly.classify([tr(EXCH, POOL, 500, m) for m in (10, 20, 30)] +
                            [tr(POOL, EXCH, 500, m) for m in (11, 21, 31)], label, symbol="NEWC")
    assert all(a.address not in (POOL, EXCH) for a in acts)
    assert anomaly.detect("NEWC", acts, volume_24h=1000, circulating=1e9, now=NOW, labels=label) == []


def test_fresh_wallet_cluster_detected():
    acts = anomaly.classify([tr(POOL, addr(i), 5, i) for i in range(1, 7)], label, symbol="NEWC")
    young = {addr(i) for i in range(1, 6)}

    def age(chain, a):
        return timedelta(days=1) if a in young else timedelta(days=400)

    sig = anomaly.detect("NEWC", acts, volume_24h=1e9, circulating=1e9, now=NOW, labels=label, wallet_age=age)
    (s,) = [x for x in sig if x.kind == "dompet_baru_serempak"]
    assert sorted(s.addresses) == sorted(young)
    sig2 = anomaly.detect("NEWC", acts, volume_24h=1e9, circulating=1e9, now=NOW, labels=label,
                          wallet_age=lambda c, a: timedelta(days=1) if a in list(young)[:4] else None)
    assert not [x for x in sig2 if x.kind == "dompet_baru_serempak"]


def test_team_wallet_moving_and_whale_to_exchange():
    acts = anomaly.classify([tr(TEAM, addr(9), 1000), tr(addr(8), EXCH, 6_000_000)], label, symbol="NEWC")
    kinds = {s.kind for s in anomaly.detect("NEWC", acts, volume_24h=1e9, circulating=1e9, now=NOW, labels=label)}
    assert kinds == {"dompet_tim_bergerak", "whale_ke_exchange"}
    acts2 = anomaly.classify([tr(addr(8), EXCH, 1_000)], label, symbol="NEWC")
    assert anomaly.detect("NEWC", acts2, volume_24h=1e9, circulating=1e9, now=NOW, labels=label) == []
    assert anomaly.detect("NEWC", acts, volume_24h=1e9, circulating=None, now=NOW, labels=label)[0].kind == \
        "dompet_tim_bergerak"  # suplai beredar tidak diketahui → whale_ke_exchange tidak dinilai


# ---------- job ----------

class Db:
    def __init__(self):
        self.settings = {"shortlist_today": [["CRYPTO", "NEWC"]], "flash_enabled": False}
        self.intel, self.activity_rows, self.cursors = [], [], {}
        self.recs, self.positions = [], set()

    def get_setting(self, k):
        return self.settings.get(k)

    def set_setting(self, k, v):
        self.settings[k] = v

    def open_recommendations(self):
        return self.recs

    def user_position_keys(self):
        return set(self.positions)

    def all_listings(self):
        return []

    def contracts_for(self, symbols):
        return [{"symbol": s, "chain": "ethereum", "address": "0xabc", "decimals": 18, "monitored": True}
                for s in symbols if s == "NEWC"]

    def get_cursor(self, chain, key):
        return self.cursors.get((chain, key))

    def set_cursor(self, chain, key, value):
        self.cursors[(chain, key)] = value

    def insert_activity(self, rows):
        self.activity_rows += rows
        return len(rows)

    def activity(self, symbol, since):
        return []

    def upsert_intel(self, items):
        have = {i.hash for i in self.intel}
        new = [i for i in items if i.hash not in have]
        self.intel += new
        return new

    def set_contract_monitored(self, *a):
        pass


@pytest.fixture
def job(monkeypatch):
    db, sent = Db(), []
    monkeypatch.setenv("ETHERSCAN_API_KEY", "kunci-tes")
    monkeypatch.setattr(onchain, "db", db)
    monkeypatch.setattr(quota, "db", db)
    monkeypatch.setattr(onchain.telegram, "send", lambda text, **k: sent.append(text))
    monkeypatch.setattr(onchain.labels, "label_of", label)
    monkeypatch.setattr(onchain.labels, "is_excluded", lambda c, a: label(c, a) in ("pool", "exchange", "burn"))
    monkeypatch.setattr(onchain, "_ensure_pools", lambda c, now: None)
    monkeypatch.setattr(onchain, "_market", lambda sym: (1_000.0, 100_000.0, 1e9))  # harga IDR, volume, suplai
    monkeypatch.setattr(onchain, "_wallet_age", lambda chain, a, now: None)
    monkeypatch.setattr(onchain, "refresh_smart_money", lambda now: None)
    calls = {"evm": 0}

    def evm(chain_id, contract, since_block, *, client=None, allow_near=False):
        calls["evm"] += 1
        calls["allow_near"] = allow_near
        return [tr(addr(8), EXCH, 6_000_000, tx="0xwhale")], since_block + 10

    monkeypatch.setattr(onchain.evm, "evm_transfers", evm)
    monkeypatch.setattr(onchain.evm, "initial_block", lambda chain_id, now, client=None: 100)
    monkeypatch.setattr(quota, "_active", lambda: True)
    db.settings["onchain_budget"] = {"etherscan": 100, "helius": 100}
    db.settings["onchain_used"] = {}
    return db, sent, calls


def test_whale_to_exchange_emergency_only_for_held_or_open(job):
    db, sent, calls = job
    r = onchain.run_onchain(NOW)
    assert r.signals == 1 and [i.kind for i in db.intel] == ["onchain"]
    assert not [s for s in sent if s.startswith("🚨")]  # hanya shortlist: intel saja
    db.positions = {("CRYPTO", "NEWC")}
    db.intel.clear()
    onchain.run_onchain(NOW + timedelta(minutes=15))
    assert [s for s in sent if s.startswith("🚨") and "NEWC" in s]
    assert db.activity_rows and db.cursors[("ethereum", "0xabc")] == "120"  # 2 run: 100 → 110 → 120


def test_quota_near_reduces_frequency_and_warns_once(job):
    db, sent, calls = job
    db.settings["onchain_used"] = {"etherscan": 85, "day": datetime.now(quota.WIB).strftime("%Y-%m-%d")}
    r1 = onchain.run_onchain(NOW.replace(minute=0))
    assert not r1.skipped and calls["evm"] == 1 and calls["allow_near"] is True
    r2 = onchain.run_onchain(NOW.replace(minute=15))
    assert r2.skipped and calls["evm"] == 1
    onchain.run_onchain(NOW.replace(minute=0) + timedelta(hours=1))
    warns = [s for s in sent if "hampir habis" in s]
    assert len(warns) == 1 and "60 menit" in warns[0]


def test_quota_exhausted_stops_without_crash_and_warns(job, monkeypatch):
    db, sent, calls = job

    def out(*a, **k):
        raise quota.QuotaExhausted("etherscan")

    monkeypatch.setattr(onchain.evm, "evm_transfers", out)
    monkeypatch.setattr(onchain.evm, "rpc_transfers", lambda chain, contract, since_block, decimals=None, client=None:
                        ([], since_block))
    monkeypatch.setattr(onchain.evm, "rpc_latest_block", lambda chain, client=None: 500)
    r = onchain.run_onchain(NOW)
    assert not r.failures
    assert len([s for s in sent if "habis" in s]) == 1
    onchain.run_onchain(NOW + timedelta(minutes=15))
    assert len([s for s in sent if "habis" in s]) == 1


def test_one_chain_failing_does_not_drop_other_chains(job, monkeypatch):
    import httpx

    db, sent, calls = job
    monkeypatch.setattr(db, "contracts_for", lambda symbols: [
        {"symbol": "NEWC", "chain": "ethereum", "address": "0xabc", "decimals": 18, "monitored": True},
        {"symbol": "NEWC", "chain": "arbitrum-one", "address": "0xarb", "decimals": 18, "monitored": True}])

    def evm_tr(chain_id, contract, since_block, *, client=None, allow_near=False):
        if contract == "0xarb":
            raise httpx.HTTPStatusError("403", request=httpx.Request("POST", "https://x"),
                                        response=httpx.Response(403))
        return [tr(addr(8), EXCH, 6_000_000, tx="0xwhale")], since_block + 10

    monkeypatch.setattr(onchain.evm, "evm_transfers", evm_tr)
    r = onchain.run_onchain(NOW)
    assert r.signals == 1  # transfer jaringan ethereum tetap dinilai
    assert r.failures and all("NEWC" not in f for f in r.failures)
    assert any("arbitrum-one" in f for f in r.failures)


def test_adaptive_min_value_idr_filters_small_trades():
    acts = anomaly.classify([tr(POOL, addr(1), 500, m) for m in (10, 200, 600)], label, symbol="SOL")
    # 1.500 SOL * Rp10.000 = Rp15 jt -> lolos porsi volume (1.5%), tapi jauh di bawah batas MAJOR (Rp5 M)
    small = anomaly.detect(
        "SOL", acts, volume_24h=100_000, circulating=1e9, now=NOW, labels=label,
        price_idr=10_000.0, min_value_idr=5_000_000_000.0, min_share_of_volume=0.02,
    )
    assert small == []

    # 600_000 SOL * Rp10.000 = Rp6 M dan 6% volume -> lolos
    big_acts = anomaly.classify([tr(POOL, addr(1), 200_000, m) for m in (10, 200, 600)], label, symbol="SOL")
    big = anomaly.detect(
        "SOL", big_acts, volume_24h=10_000_000, circulating=1e9, now=NOW, labels=label,
        price_idr=10_000.0, min_value_idr=5_000_000_000.0, min_share_of_volume=0.02,
    )
    assert len(big) == 1 and big[0].kind == "akumulasi_berulang" and big[0].value_idr == 6_000_000_000.0


def test_onchain_alert_cooldown_and_rolling_scan(job, monkeypatch):
    db, sent, _ = job
    # Tambah kontrak lain untuk rolling scan di luar shortlist
    monkeypatch.setattr(db, "all_contracts", lambda: [
        {"symbol": "NEWC", "chain": "ethereum", "address": "0xabc", "decimals": 18, "monitored": True},
        {"symbol": "PENDLE", "chain": "ethereum", "address": "0xpen", "decimals": 18, "monitored": True},
    ], raising=False)
    monkeypatch.setattr(db, "contracts_for", lambda symbols: [
        {"symbol": s, "chain": "ethereum", "address": "0xabc" if s == "NEWC" else "0xpen", "decimals": 18,
         "monitored": True}
        for s in sorted(symbols) if s in ("NEWC", "PENDLE")
    ])
    # Cek _watch menyertakan koin rotasi PENDLE
    all_syms, _ = onchain._watch(NOW)
    assert "PENDLE" in all_syms

    # Uji cooldown 12 jam: alert pertama terkirim, kedua dengan nilai sama dalam 2 jam ditahan,
    # ketiga dengan nilai 2.5x tetap tembus.
    assert onchain._allow_alert_cooldown("NEWC", "akumulasi", 1_000_000_000.0, NOW) is True
    assert onchain._allow_alert_cooldown("NEWC", "akumulasi", 1_100_000_000.0, NOW + timedelta(hours=2)) is False
    assert onchain._allow_alert_cooldown("NEWC", "akumulasi", 2_500_000_000.0, NOW + timedelta(hours=3)) is True
