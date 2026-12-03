import httpx
import pytest

from hedge.onchain import contracts, labels

PEPE = {"id": "pepe", "symbol": "pepe", "platforms": {"ethereum": "0x6982508145454Ce325dDbE47a25d4ec3d2311933"},
        "detail_platforms": {"ethereum": {"decimal_place": 18,
                                          "contract_address": "0x6982508145454Ce325dDbE47a25d4ec3d2311933"}}}
MULTI = {"id": "multi", "symbol": "mlt",
         "platforms": {"ethereum": "0xAAA", "tron": "TXYZ", "avalanche": "0xBBB", "solana": "So1Mint",
                       "binance-smart-chain": "0xCCC"},
         "detail_platforms": {"ethereum": {"decimal_place": 6}, "solana": {"decimal_place": 9},
                              "binance-smart-chain": {"decimal_place": 18}}}
NATIVE = {"id": "ethereum", "symbol": "eth", "platforms": {"": ""}, "detail_platforms": {"": {}}}


@pytest.fixture
def cg(monkeypatch):
    data = {"PEPE": PEPE, "MLT": MULTI, "ETH": NATIVE, "BTC": {"id": "bitcoin", "platforms": {}}}
    monkeypatch.setattr(contracts, "_coin", lambda symbol: data.get(symbol))
    saved = []
    monkeypatch.setattr(contracts.db, "save_contracts", lambda rows: saved.extend(rows))
    return saved


def test_native_coins_not_mapped(cg):
    out = contracts.refresh_contracts(["ETH", "BTC", "SOL", "PEPE"])
    assert [(c.symbol, c.chain) for c in out] == [("PEPE", "ethereum")]
    assert out[0].address == "0x6982508145454ce325ddbe47a25d4ec3d2311933"  # EVM dinormalkan huruf kecil
    assert out[0].decimals == 18 and out[0].chain_id == 1


def test_unsupported_chain_skipped(cg):
    out = contracts.refresh_contracts(["MLT"])
    assert sorted((c.chain, c.address) for c in out) == [("binance-smart-chain", "0xccc"), ("ethereum", "0xaaa"),
                                                          ("solana", "So1Mint")]  # solana: huruf asli
    assert {c.chain for c in out}.isdisjoint({"tron", "avalanche"})
    assert len(cg) == 3


def test_burn_and_exchange_excluded(monkeypatch, tmp_path):
    ex = tmp_path / "ex.csv"
    ex.write_text("chain,address,exchange\nethereum,0x28C6c06298d514Db089934071355E5743bf21d60,Binance\n")
    team = tmp_path / "team.csv"
    team.write_text("chain,address,symbol,notes\nethereum,0xTEAM,PEPE,deployer\n")
    monkeypatch.setattr(labels, "EXCHANGE_CSV", ex)
    monkeypatch.setattr(labels, "TEAM_CSV", team)
    monkeypatch.setattr(labels.db, "wallet_labels", lambda: {("ethereum", "0xpool"): "pool",
                                                             ("ethereum", "0xsmart"): "smart_money"})
    labels.reset_cache()
    assert labels.label_of("ethereum", "0x28c6c06298d514db089934071355e5743bf21d60") == "exchange"
    assert labels.label_of("ethereum", "0x000000000000000000000000000000000000dEaD") == "burn"
    assert labels.label_of("ethereum", "0x0000000000000000000000000000000000000000") == "burn"
    assert labels.label_of("solana", "1nc1nerator11111111111111111111111111111111") == "burn"
    assert labels.label_of("ethereum", "0xPOOL") == "pool"
    assert labels.label_of("ethereum", "0xteam") == "tim"
    assert labels.label_of("ethereum", "0xrandom") is None
    for a in ("0x28c6c06298d514db089934071355e5743bf21d60", "0x000000000000000000000000000000000000dead", "0xpool"):
        assert labels.is_excluded("ethereum", a), a
    assert not labels.is_excluded("ethereum", "0xsmart") and not labels.is_excluded("ethereum", "0xteam")


def test_discover_pools_saved_as_pool(monkeypatch):
    saved = []
    monkeypatch.setattr(labels.db, "upsert_wallet", lambda chain, address, label, **k: saved.append((chain, address,
                                                                                                    label)))
    monkeypatch.setattr(labels.db, "wallet_labels", lambda: {})
    labels.reset_cache()

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith("/latest/dex/tokens/0xabc")
        return httpx.Response(200, json={"pairs": [
            {"chainId": "ethereum", "pairAddress": "0xPAIR1", "dexId": "uniswap"},
            {"chainId": "bsc", "pairAddress": "0xPAIR2", "dexId": "pancakeswap"},
            {"chainId": "ethereum", "pairAddress": "0xPAIR1", "dexId": "uniswap"}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    pools = labels.discover_pools("ethereum", "0xabc", client=client)
    assert pools == ["0xpair1"]
    assert saved == [("ethereum", "0xpair1", "pool")]
    assert labels.is_excluded("ethereum", "0xPAIR1")
