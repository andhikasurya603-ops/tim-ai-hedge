import json
from datetime import datetime, timezone

import httpx
import pytest

from hedge.onchain import evm, quota, solana


@pytest.fixture
def q(monkeypatch):
    now = datetime.now(quota.WIB)  # penghitung berlaku untuk periode WIB berjalan
    st = {"taken": [], "used": {"day": now.strftime("%Y-%m-%d"), "month": now.strftime("%Y-%m")},
          "budget": {"etherscan": 100, "helius": 1000}, "ok": True}

    def take(provider, n=1):
        st["taken"].append((provider, n))
        st["used"][provider] = st["used"].get(provider, 0) + n
        return st["ok"]

    monkeypatch.setattr(quota.db, "take_onchain", take)
    monkeypatch.setattr(quota.db, "get_setting", lambda k: {"onchain_used": st["used"],
                                                            "onchain_budget": st["budget"]}.get(k))
    monkeypatch.setenv("SUPABASE_URL", "http://x")
    monkeypatch.setenv("ETHERSCAN_API_KEY", "k")
    monkeypatch.setenv("HELIUS_API_KEY", "h")
    monkeypatch.setattr(evm, "_sleep", lambda s: None)
    return st


def tx(i, block):
    return {"blockNumber": str(block), "timeStamp": str(1764738000 + i), "hash": f"0xh{i}", "from": "0xA",
            "to": "0xB", "value": str(5 * 10**18), "tokenDecimal": "18", "logIndex": str(i)}


def test_evm_paging_and_cursor(q, monkeypatch):
    monkeypatch.setattr(evm, "PAGE_SIZE", 2)
    pages = {1: [tx(1, 100), tx(2, 101)], 2: [tx(3, 105)]}
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        p = dict(req.url.params)
        seen.append(p)
        assert p["chainid"] == "1" and p["action"] == "tokentx" and p["contractaddress"] == "0xc"
        assert p["startblock"] == "100" and p["apikey"] == "k"
        return httpx.Response(200, json={"status": "1", "message": "OK", "result": pages[int(p["page"])]})

    out, last = evm.evm_transfers(1, "0xc", 100, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert [t.tx_hash for t in out] == ["0xh1", "0xh2", "0xh3"]
    assert out[0].from_addr == "0xa" and out[0].to_addr == "0xb" and out[0].amount == 5.0
    assert out[0].chain == "ethereum" and out[0].at == datetime.fromtimestamp(1764738001, tz=timezone.utc)
    assert last == 106  # blok berikutnya setelah blok terakhir yang dibaca
    assert len(seen) == 2 and q["taken"] == [("etherscan", 1), ("etherscan", 1)]


def test_evm_no_transactions_keeps_cursor(q):
    def handler(req):
        return httpx.Response(200, json={"status": "0", "message": "No transactions found", "result": []})

    out, last = evm.evm_transfers(1, "0xc", 500, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert out == [] and last == 500


def test_free_tier_unsupported_chain_flagged(q):
    def handler(req):
        return httpx.Response(200, json={"status": "0", "message": "NOTOK", "result":
                                         "Free API access is not supported for this chain. Please upgrade your api "
                                         "plan for full chain coverage. https://etherscan.io/apis"})

    with pytest.raises(evm.UnsupportedChain):
        evm.evm_transfers(56, "0xc", 1, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_quota_near_raised_at_80pct(q):
    q["used"]["etherscan"] = 79
    quota.check("etherscan")  # 79% belum dekat
    q["used"]["etherscan"] = 80
    with pytest.raises(quota.QuotaNear):
        quota.check("etherscan")
    quota.check("etherscan", allow_near=True)  # pemanggil sudah menurunkan frekuensi
    q["ok"] = False
    with pytest.raises(quota.QuotaExhausted):
        quota.take("etherscan")


def test_daily_limit_message_is_exhausted(q):
    def handler(req):
        return httpx.Response(200, json={"status": "0", "message": "NOTOK",
                                         "result": "Max daily rate limit reached. 100000/day"})

    with pytest.raises(quota.QuotaExhausted):
        evm.evm_transfers(1, "0xc", 1, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_rpc_logs_fallback_parses_transfer(q):
    topic = evm.TRANSFER_TOPIC
    calls = []

    def handler(req):
        body = json.loads(req.content)
        calls.append(body["method"])
        if body["method"] == "eth_blockNumber":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": hex(1200)})
        if body["method"] == "eth_getBlockByNumber":
            n = int(body["params"][0], 16)
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1,
                                             "result": {"timestamp": hex(1764738000 + (n - 1000) * 3)}})
        assert body["method"] == "eth_getLogs"
        p = body["params"][0]
        assert p["address"] == "0xc" and p["topics"] == [topic]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": [
            {"blockNumber": hex(1100), "transactionHash": "0xrpc1", "logIndex": "0x0",
             "topics": [topic, "0x" + "0" * 24 + "a" * 40, "0x" + "0" * 24 + "b" * 40],
             "data": hex(3 * 10**18)}]})

    out, last = evm.rpc_transfers("binance-smart-chain", "0xc", 1000, decimals=18,
                                  client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert len(out) == 1 and out[0].from_addr == "0x" + "a" * 40 and out[0].to_addr == "0x" + "b" * 40
    assert out[0].amount == 3.0 and out[0].tx_hash == "0xrpc1"
    assert out[0].at == datetime.fromtimestamp(1764738000 + 300, tz=timezone.utc)
    assert last == 1201
    assert q["taken"] == []  # RPC publik tidak memakai kuota Etherscan


# dompet biasa (titik ed25519 sah); PDA/vault program dilewati adapter
OWN_A = "6x5SYnLroiN7WYq8NQYU9KHcH4YjpBbwpUfVu3EB7ieH"
OWN_B = "CiDwVBFgWV9E5MvXWoLgnEgn2hK7rJikbvfWavzAQz3"


def test_helius_credit_counter_persisted(q):
    def handler(req):
        body = json.loads(req.content)
        if body["method"] == "getTokenLargestAccounts":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"value": [
                {"address": "Acc1", "uiAmount": 900.0}, {"address": "Acc2", "uiAmount": 50.0}]}})
        assert body["method"] == "getMultipleAccounts"
        def acc(owner, amt):
            return {"data": {"parsed": {"info": {"owner": owner, "tokenAmount": {"uiAmount": amt}}}}}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"value": [acc(OWN_A, 900.0),
                                                                                          acc(OWN_B, 50.0)]}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    prev = json.dumps({"Acc1": {"owner": OWN_A, "amount": 1000.0}, "Acc2": {"owner": OWN_B, "amount": 10.0}})
    now = datetime(2026, 12, 3, 5, tzinfo=timezone.utc)
    out, cursor = solana.solana_transfers("Mint1", prev, client=client, now=now)
    assert sorted((t.from_addr, t.to_addr, t.amount, t.via) for t in out) == [
        ("", OWN_B, 40.0, "saldo"), (OWN_A, "", 100.0, "saldo")]
    assert json.loads(cursor)["Acc1"] == {"owner": OWN_A, "amount": 900.0}
    assert q["taken"] == [("helius", solana.CREDITS["getTokenLargestAccounts"]),
                          ("helius", solana.CREDITS["getMultipleAccounts"])]
    # run pertama: hanya snapshot, tidak ada transfer
    out, _ = solana.solana_transfers("Mint1", None, client=client, now=now)
    assert out == []


def _rpc_handler(log_handler, hosts_seen):
    def handler(req):
        hosts_seen.append(req.url.host)
        body = json.loads(req.content)
        if body["method"] == "eth_blockNumber":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": hex(5000)})
        if body["method"] == "eth_getBlockByNumber":
            n = int(body["params"][0], 16)
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"timestamp": hex(1764738000 + n)}})
        return log_handler(req, body)
    return handler


def _log(block):
    return {"blockNumber": hex(block), "transactionHash": f"0x{block}", "logIndex": "0x0",
            "topics": [evm.TRANSFER_TOPIC, "0x" + "0" * 24 + "a" * 40, "0x" + "0" * 24 + "b" * 40],
            "data": hex(10**18)}


def test_rpc_falls_back_to_next_public_endpoint(q, monkeypatch):
    monkeypatch.setitem(evm.PUBLIC_RPC, "arbitrum-one", ["https://satu.test/rpc", "https://dua.test/rpc"])
    hosts = []

    def logs(req, body):
        if req.url.host == "satu.test":  # mis. publicnode: "Archive requests require a personal token"
            return httpx.Response(403, json={"jsonrpc": "2.0", "error": {"code": -32602, "message": "token"}})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": [_log(4100)]})

    out, last = evm.rpc_transfers("arbitrum-one", "0xc", 4000, decimals=18,
                                  client=httpx.Client(transport=httpx.MockTransport(_rpc_handler(logs, hosts))))
    assert [t.tx_hash for t in out] == ["0x4100"] and last == 5001
    assert "dua.test" in hosts


def test_rpc_splits_range_when_too_many_results(q, monkeypatch):
    monkeypatch.setitem(evm.PUBLIC_RPC, "base", ["https://base.test/rpc"])
    spans = []

    def logs(req, body):
        p = body["params"][0]
        a, b = int(p["fromBlock"], 16), int(p["toBlock"], 16)
        spans.append(b - a + 1)
        if b - a + 1 > 500:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {
                "code": -32602, "message": "query exceeds max results 20000, retry with the range 4000-4499"}})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": [_log(a)]})

    out, last = evm.rpc_transfers("base", "0xc", 4000, decimals=18,
                                  client=httpx.Client(transport=httpx.MockTransport(_rpc_handler(logs, []))))
    assert last == 5001 and max(spans) == 1001 and min(spans) <= 500
    blocks = sorted(int(t.tx_hash[2:]) for t in out)
    assert blocks[0] == 4000 and len(blocks) == len(set(blocks))
    covered = sum(s for s in spans if s <= 500)
    assert covered == 1001  # seluruh rentang tetap terbaca setelah dipecah
