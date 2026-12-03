"""Tes perbaikan review akhir Fase 3."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest

from hedge.listing import watcher
from hedge.onchain import labels, quota, solana
from hedge.pipeline import onchain
from tests.test_anomaly import EXCH, NOW, addr, job, tr  # noqa: F401  (fixture)

WIB = ZoneInfo("Asia/Jakarta")


# ---------- C1: listing seed tidak masuk daftar pantau on-chain ----------

def test_seeded_listings_not_watched(job, monkeypatch):  # noqa: F811
    db, sent, calls = job
    live = (NOW - timedelta(hours=1)).isoformat()
    monkeypatch.setattr(db, "all_listings", lambda: [
        {"exchange": "Pintu", "symbol": "SEED1", "status": "aktif", "live_at": live, "seeded": True},
        {"exchange": "Pintu", "symbol": "BARU", "status": "aktif", "live_at": live, "seeded": False}])
    watched, important = onchain._watch(NOW)
    assert "BARU" in watched and "SEED1" not in watched


# ---------- I2: penghitung kuota basi dianggap nol ----------

def test_stale_quota_counter_resets(monkeypatch):
    monkeypatch.setattr(quota, "_active", lambda: True)
    today = datetime.now(WIB)
    yesterday = (today - timedelta(days=1)).strftime("%Y-%m-%d")
    last_month = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    st = {"onchain_budget": {"etherscan": 100, "helius": 100}}
    monkeypatch.setattr(quota.db, "get_setting", lambda k: st.get(k))
    st["onchain_used"] = {"etherscan": 100, "day": yesterday, "helius": 100, "month": last_month}
    assert quota.usage_ratio("etherscan") == 0.0 and quota.usage_ratio("helius") == 0.0
    quota.check("etherscan")  # tidak raise QuotaExhausted
    st["onchain_used"] = {"etherscan": 100, "day": today.strftime("%Y-%m-%d"), "helius": 90,
                          "month": today.strftime("%Y-%m")}
    assert quota.usage_ratio("etherscan") == 1.0 and quota.usage_ratio("helius") == 0.9
    with pytest.raises(quota.QuotaExhausted):
        quota.check("etherscan")


# ---------- I3: PDA Solana dan router DEX bukan pembeli ----------

P = 2**255 - 19
D = (-121665 * pow(121666, P - 2, P)) % P


def _b58(raw: bytes) -> str:
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    n = int.from_bytes(raw, "big")
    s = ""
    while n:
        n, r = divmod(n, 58)
        s = alphabet[r] + s
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + s


def _point(y: int) -> str:
    return _b58(y.to_bytes(32, "little"))


def _off_curve_y() -> int:
    y = 2
    while True:
        x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
        if x2 and pow(x2, (P - 1) // 2, P) != 1:
            return y
        y += 1


def test_is_on_curve():
    base_y = 4 * pow(5, P - 2, P) % P  # titik dasar ed25519
    assert solana.is_on_curve(_point(base_y))
    assert not solana.is_on_curve(_point(_off_curve_y()))
    assert not solana.is_on_curve("5Q544fKrFoe6tsEbD7S8EmxGTJYAKtTVhAW5Q5pge4j1")  # otoritas AMM Raydium (PDA)
    assert not solana.is_on_curve("bukan-base58!")


def test_solana_pda_owner_skipped(monkeypatch):
    monkeypatch.setattr(solana, "check", lambda *a, **k: None)
    wallet = _point(4 * pow(5, P - 2, P) % P)
    pda = _point(_off_curve_y())
    snaps = iter([{"acc1": {"owner": wallet, "amount": 100.0}, "acc2": {"owner": pda, "amount": 100.0}},
                  {"acc1": {"owner": wallet, "amount": 300.0}, "acc2": {"owner": pda, "amount": 900.0}}])
    monkeypatch.setattr(solana, "snapshot", lambda mint, client: next(snaps))
    _, cur = solana.solana_transfers("MINT", None, client=httpx.Client())
    out, _ = solana.solana_transfers("MINT", cur, client=httpx.Client())
    assert [t.to_addr for t in out] == [wallet]


def test_dex_routers_labeled_pool(monkeypatch):
    monkeypatch.setattr(labels.db, "wallet_labels", lambda: {})
    labels.reset_cache()
    try:
        assert labels.label_of("ethereum", "0x111111125421cA6dc452d289314280a0f8842A65") == "pool"  # 1inch v6
        assert labels.label_of("ethereum", "0x000000000004444c5dc75cB358380D2e3dE08A90") == "pool"  # Uniswap v4
    finally:
        labels.reset_cache()


# ---------- I4 + M14: nama jaringan CSV dan prioritas label CSV ----------

def test_csv_chain_alias_and_csv_beats_db(tmp_path, monkeypatch):
    ex = tmp_path / "ex.csv"
    ex.write_text("chain,address,exchange\nbsc,0xAAA,Indodax\narbitrum,0xBBB,Tokocrypto\nethereum,0xCCC,Pintu\n")
    team = tmp_path / "team.csv"
    team.write_text("chain,address,symbol,notes\npolygon,0xDDD,X,deployer\n")
    monkeypatch.setattr(labels, "EXCHANGE_CSV", ex)
    monkeypatch.setattr(labels, "TEAM_CSV", team)
    monkeypatch.setattr(labels.db, "wallet_labels", lambda: {("ethereum", "0xccc"): "smart_money",
                                                             ("polygon-pos", "0xddd"): "lainnya",
                                                             ("ethereum", "0xeee"): "pool"})
    labels.reset_cache()
    try:
        assert labels.label_of("binance-smart-chain", "0xaaa") == "exchange"
        assert labels.label_of("arbitrum-one", "0xbbb") == "exchange"
        assert labels.label_of("ethereum", "0xccc") == "exchange"  # CSV exchange menang atas label DB
        assert labels.label_of("polygon-pos", "0xddd") == "tim"
        assert labels.label_of("ethereum", "0xeee") == "pool"
    finally:
        labels.reset_cache()


# ---------- I8: daftar koin terpotong tidak memicu delist massal ----------

def test_mass_vanish_treated_as_scrape_fault():
    prev = {("Pintu", f"C{i}"): {"status": "aktif", "missing_runs": 0} for i in range(100)}
    suspect: set[str] = set()
    ch = watcher.diff_listings(prev, {"Pintu": {f"C{i}" for i in range(50)}}, {"Pintu": True}, {}, suspect=suspect)
    assert ch == [] and suspect == {"Pintu"}
    few: set[str] = set()
    ch2 = watcher.diff_listings(prev, {"Pintu": {f"C{i}" for i in range(99)}}, {"Pintu": True}, {}, suspect=few)
    assert [c.symbol for c in ch2] == ["C99"] and ch2[0].missing_runs == 1 and few == set()


def test_listing_job_warns_on_suspect_exchange(monkeypatch):
    from hedge.data import listings
    from hedge.pipeline import listing

    sent, st = [], {}
    prev = [{"exchange": "Pintu", "symbol": f"C{i}", "status": "aktif", "missing_runs": 0} for i in range(100)]
    monkeypatch.setattr(listing.db, "all_listings", lambda: prev)
    monkeypatch.setattr(listing.db, "get_setting", lambda k: st.get(k))
    monkeypatch.setattr(listing.db, "set_setting", lambda k, v: st.__setitem__(k, v))
    monkeypatch.setattr(listing.db, "upsert_listings", lambda rows: pytest.fail("tidak boleh menulis"))
    monkeypatch.setattr(listing.telegram, "send", lambda text, **k: sent.append(text))
    monkeypatch.setattr(listing, "announcements", lambda now: {})
    monkeypatch.setattr(listings, "crypto_listings", lambda *a, **k: listings.CryptoListings(
        by_symbol={f"C{i}": ["Pintu"] for i in range(40)}, live={"Pintu": True}))
    listing.run_listing(NOW)
    listing.run_listing(NOW + timedelta(minutes=10))
    warns = [s for s in sent if "Pintu" in s and "gangguan" in s]
    assert len(warns) == 1


# ---------- M10: kursor tidak maju kalau aktivitas gagal disimpan ----------

def test_cursor_not_advanced_when_insert_fails(job, monkeypatch):  # noqa: F811
    db, sent, calls = job

    def boom(rows):
        raise RuntimeError("db putus")

    monkeypatch.setattr(db, "insert_activity", boom)
    r = onchain.run_onchain(NOW)
    assert r.failures and ("ethereum", "0xabc") not in db.cursors
    monkeypatch.setattr(db, "insert_activity", lambda rows: len(rows))
    onchain.run_onchain(NOW + timedelta(minutes=15))
    assert db.cursors[("ethereum", "0xabc")] == "110"


# ---------- M12b: tanpa ETHERSCAN_API_KEY diberi tahu sekali sehari ----------

def test_missing_etherscan_key_warns_once(job, monkeypatch):  # noqa: F811
    db, sent, calls = job
    monkeypatch.delenv("ETHERSCAN_API_KEY")
    monkeypatch.setattr(onchain.evm, "rpc_transfers", lambda chain, contract, since_block, decimals=None, client=None:
                        ([], since_block))
    monkeypatch.setattr(onchain.evm, "rpc_initial_block", lambda chain, now, client=None: 100)
    onchain.run_onchain(NOW)
    onchain.run_onchain(NOW + timedelta(minutes=15))
    warns = [s for s in sent if "ETHERSCAN_API_KEY" in s]
    assert len(warns) == 1 and "RPC publik" in warns[0]


# ---------- M13: tanggal intel memakai WIB ----------

def test_intel_url_date_is_wib(job):  # noqa: F811
    db, sent, calls = job
    late = datetime(2026, 12, 3, 18, 0, tzinfo=timezone.utc)  # 4 Des 01.00 WIB
    onchain.run_onchain(late)
    assert db.intel and "tgl=20261204" in db.intel[0].source_url


# ---------- M15: alasan rapat kilat on-chain berbahasa Indonesia ----------

def test_onchain_flash_reason_indonesian(monkeypatch):
    from hedge.listing import flash
    from hedge.onchain import anomaly

    st = {"flash_enabled": True}
    monkeypatch.setattr(onchain.db, "get_setting", lambda k: st.get(k))
    monkeypatch.setattr(onchain.db, "set_setting", lambda k, v: st.__setitem__(k, v))
    got = []
    monkeypatch.setattr(flash, "run_flash", lambda market, symbol, reason, **k: got.append(reason))
    sig = anomaly.Signal("akumulasi_berulang", [addr(1)], "x", 0.5, "ethereum")
    onchain._maybe_flash([("NEWC", sig)], {"NEWC": True}, NOW)
    assert got == ["akumulasi on-chain + smart money"]


# ---------- I6: rapat kilat tidak membuat rekomendasi ganda ----------

def test_flash_skips_when_recommendation_open(monkeypatch):
    from hedge.listing import flash

    sent = []
    monkeypatch.setattr(flash.db, "open_keys", lambda: {("CRYPTO", "NEWC")})
    monkeypatch.setattr(flash.db, "insert_recommendation", lambda *a, **k: pytest.fail("rekomendasi ganda"))
    monkeypatch.setattr(flash.health, "check_health", lambda *a, **k: pytest.fail("tidak perlu dicek"))
    monkeypatch.setattr(flash, "_asset", lambda m, s: object())
    monkeypatch.setattr(flash.telegram, "send", lambda text, **k: sent.append(text))
    msg = flash.run_flash("CRYPTO", "NEWC", "listing baru di Pintu", now=NOW)
    assert msg and "sudah punya rekomendasi terbuka" in msg and sent == [msg]


# ---------- I7: kegagalan BEI tidak diulang ratusan kali ----------

def test_bei_failure_not_retried_within_run(monkeypatch):
    from datetime import date

    from hedge.intel import official
    from hedge.whale import stocks

    stocks._MEM.clear()
    stocks._FAILED_AT = None
    monkeypatch.setattr(stocks.db, "get_setting", lambda k: None)
    n = {"calls": 0}

    def blocked(client, path, params):
        n["calls"] += 1
        raise httpx.ConnectError("diblokir")

    monkeypatch.setattr(official, "_idx_get", blocked)
    try:
        for i in range(5):
            assert stocks.idx_foreign_flow(date(2026, 12, 1) - timedelta(days=i)) == {}
        stocks.idx_whale_view("BBCA", now=NOW)
        stocks.idx_whale_view("TLKM", now=NOW)
        assert n["calls"] == 1
    finally:
        stocks._FAILED_AT = None


# ---------- M17: upsert listing per kelompok kolom, bukan per baris ----------

def test_upsert_listings_batched(monkeypatch):
    from hedge.store import db

    calls = []

    class T:
        def upsert(self, rows, **k):
            calls.append([dict(r) for r in rows])
            return self

        def execute(self):
            return self

    class C:
        def table(self, name):
            assert name == "listings"
            return T()

    monkeypatch.setattr(db, "client", lambda: C())
    rows = [{"exchange": "Pintu", "symbol": f"C{i}", "status": "aktif", "missing_runs": 0, "seeded": True,
             "live_at": NOW} for i in range(1200)]
    rows.append({"exchange": "Pintu", "symbol": "X", "status": "aktif", "missing_runs": 1, "seeded": False})
    db.upsert_listings(rows)
    assert len(calls) == 4  # 1200 baris → 3 batch (500), 1 baris dengan kolom berbeda → batch sendiri
    assert all(len({frozenset(r) for r in batch}) == 1 for batch in calls)
    assert sum(len(b) for b in calls) == 1201
