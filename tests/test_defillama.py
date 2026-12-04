"""TVL, fee, dan pendapatan protokol/jaringan dari DefiLlama (gratis) untuk agent Tokenomics."""
import pytest

from hedge.data import defillama
from hedge.data.defillama import fundamentals as real_fundamentals  # conftest mengganti defillama.fundamentals

PROTOCOLS = [
    {"name": "Aave V3", "geckoId": None, "parentProtocol": "parent#aave", "tvl": 30e9, "tvlPrevWeek": 25e9,
     "category": "Lending"},
    {"name": "Aave V2", "geckoId": "aave", "parentProtocol": "parent#aave", "tvl": 10e9, "tvlPrevWeek": 13e9,
     "category": "Lending"},
    {"name": "Aave Lama", "geckoId": None, "parentProtocol": "parent#aave", "tvl": 5e9, "tvlPrevWeek": 5e9,
     "category": "Lending", "excludeTvlFromParent": True},
    {"name": "Jupiter Perps", "geckoId": "jupiter", "tvl": 2e9, "tvlPrevWeek": None, "category": "Dexs"},
]
PARENTS = [{"id": "parent#aave", "gecko_id": "aave"}]
CHAINS = [{"name": "Solana", "gecko_id": "solana", "tvl": 4.4e9}]


@pytest.fixture
def llama(monkeypatch):
    asked = []
    monkeypatch.setattr(defillama, "_protocols", lambda: PROTOCOLS)
    monkeypatch.setattr(defillama, "_parents", lambda: PARENTS)
    monkeypatch.setattr(defillama, "_chains", lambda: CHAINS)

    def fees(kind, name, data_type):
        asked.append((kind, name, data_type))
        return {"dailyFees": {"total24h": 6e6, "total30d": 50e6},
                "dailyRevenue": {"total24h": 1e6, "total30d": 10e6}}[data_type]

    monkeypatch.setattr(defillama, "_fees", fees)
    return asked


def test_protocol_sums_children_and_uses_parent_for_fees(llama):
    d = real_fundamentals("aave")
    assert d["jenis"] == "protokol" and d["kategori"] == "Lending"
    assert d["tvl_usd"] == 40e9
    assert d["tvl_chg_7h_pct"] == pytest.approx(5.263, rel=1e-3)  # 40 vs 38 miliar; anak 'exclude' tidak dihitung
    assert d["fee_30h_usd"] == 50e6 and d["pendapatan_30h_usd"] == 10e6
    assert ("protocol", "aave", "dailyFees") in llama


def test_chain(llama):
    d = real_fundamentals("solana")
    assert d["jenis"] == "jaringan" and d["tvl_usd"] == 4.4e9 and d["fee_24j_usd"] == 6e6
    assert ("chain", "solana", "dailyFees") in llama


def test_standalone_protocol_fee_slug_from_name(llama):
    real_fundamentals("jupiter")
    assert ("protocol", "jupiter-perps", "dailyFees") in llama


def test_unknown_coin_none(llama):
    assert real_fundamentals("pepe") is None


def test_fees_failure_keeps_tvl(llama, monkeypatch):
    def boom(kind, name, data_type):
        raise RuntimeError("x")

    monkeypatch.setattr(defillama, "_fees", boom)
    d = real_fundamentals("jupiter")
    assert d["tvl_usd"] == 2e9 and "fee_30h_usd" not in d and "tvl_chg_7h_pct" not in d


def test_lines_indonesian_format():
    text = "\n".join(defillama.lines({"jenis": "protokol", "tvl_usd": 40e9, "tvl_chg_7h_pct": 5.0,
                                      "fee_30h_usd": 50e6, "pendapatan_30h_usd": 10e6}))
    assert "TVL US$40 M (+5% dalam 7 hari)" in text
    assert "Fee 30 hari US$50 jt · pendapatan protokol US$10 jt" in text
    assert "DefiLlama" in text


def test_tokenomics_view_carries_fresh_defillama(monkeypatch):
    from datetime import datetime, timedelta, timezone

    from hedge.agents import tokenomics as tk

    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    cache = {}
    payloads = []
    monkeypatch.setattr(tk, "coingecko_id", lambda s: "aave")
    monkeypatch.setattr(tk, "coin_data", lambda cid: {"name": "Aave", "links": {}})
    monkeypatch.setattr(tk, "whitepaper_text", lambda url: ("isi whitepaper " * 5, True))
    monkeypatch.setattr(tk, "cache_get", lambda s: cache.get(s))
    monkeypatch.setattr(tk, "cache_put", lambda s, v: cache.__setitem__(s, (v.model_dump(mode="json"), now)))
    monkeypatch.setattr(tk, "ask_json", lambda s, u, schema, client=None: (payloads.append(u), schema())[1])
    monkeypatch.setattr(defillama, "fundamentals", lambda cid: {"jenis": "protokol", "tvl_usd": 1e9})
    v = tk.tokenomics_view("AAVE", job="cek", now=now)
    assert v.defillama == {"jenis": "protokol", "tvl_usd": 1e9}
    assert '"data_defillama"' in payloads[0]
    monkeypatch.setattr(defillama, "fundamentals", lambda cid: {"jenis": "protokol", "tvl_usd": 2e9})
    cache["AAVE"] = (cache["AAVE"][0], now - timedelta(days=3))
    v2 = tk.tokenomics_view("AAVE", job="cek", now=now)
    assert len(payloads) == 1 and v2.defillama["tvl_usd"] == 2e9  # cache AI, angka DefiLlama tetap segar


def test_check_tokenomics_section_shows_tvl():
    from hedge.agents.tokenomics import TokenomicsView
    from hedge.pipeline import check

    tok = TokenomicsView(utility="tata kelola", score=7, defillama={"jenis": "protokol", "tvl_usd": 40e9})
    assert "TVL US$40 M · sumber: DefiLlama" in "\n".join(check._tokenomics_lines(tok))
