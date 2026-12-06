import json
from datetime import datetime, timezone

from hedge.agents import budget
from hedge.agents.llm import LLMUnavailable
from hedge.intel import importance
from hedge.intel.normalize import IntelItem


def items(n, title="Kabar biasa emiten"):
    return [IntelItem(kind="berita", source="s", source_url=f"https://ex.com/{i}", title=f"{title} {i}",
                      published_at=datetime(2026, 12, 3, tzinfo=timezone.utc)) for i in range(n)]


def test_assess_batches_20(monkeypatch):
    calls = []

    def fake(system, user, schema, client=None):
        import json

        payload = json.loads(user)
        calls.append((budget.current_job(), len(payload["item"])))
        return schema(items=[{"idx": x["idx"], "ringkasan": f"ringkas {x['idx']}", "importance": "sedang",
                              "direction": "positif"} for x in payload["item"]])

    monkeypatch.setattr(importance, "ask_json", fake)
    xs = items(45)
    res = importance.assess(xs)
    assert [n for _, n in calls] == [20, 20, 5]
    assert {j for j, _ in calls} == {"intel"}
    assert len(res) == 45 and res[44].hash == xs[44].hash
    assert res[0].summary_id == "ringkas 0" and res[0].importance == "sedang" and res[0].direction == "positif"


def test_assess_keyword_fallback_on_budget_exhausted(monkeypatch):
    def exhausted(*a, **k):
        raise budget.BudgetExhausted("intel")

    monkeypatch.setattr(importance, "ask_json", exhausted)
    xs = [IntelItem(kind="berita", source="s", source_url="https://ex.com/a", title="BEI suspensi saham XXXX"),
          IntelItem(kind="berita", source="s", source_url="https://ex.com/b", title="Exchange X kena hack $100 juta"),
          IntelItem(kind="berita", source="s", source_url="https://ex.com/c", title="Rencana akuisisi tambang batu bara"),
          IntelItem(kind="berita", source="s", source_url="https://ex.com/d", title="Perusahaan gagal bayar obligasi"),
          IntelItem(kind="berita", source="s", source_url="https://ex.com/e", title="Token resmi delist dari bursa"),
          IntelItem(kind="berita", source="s", source_url="https://ex.com/f", title="Direksi hadiri seminar")]
    res = importance.assess(xs)
    assert [r.importance for r in res] == ["tinggi"] * 5 + ["rendah"]
    assert res[0].summary_id == "BEI suspensi saham XXXX"
    assert res[1].direction == "negatif" and res[5].direction == "netral"


def test_assess_llm_down_also_falls_back(monkeypatch):
    def down(*a, **k):
        raise LLMUnavailable("mati")

    monkeypatch.setattr(importance, "ask_json", down)
    res = importance.assess(items(3))
    assert len(res) == 3 and all(r.importance == "rendah" for r in res)


def test_assess_missing_idx_filled_by_keywords(monkeypatch):
    monkeypatch.setattr(importance, "ask_json", lambda s, u, schema, client=None: schema(items=[]))
    res = importance.assess(items(2, "Saham kena suspensi"))
    assert [r.importance for r in res] == ["tinggi", "tinggi"]


def _form4(code, shares, price):
    return IntelItem(kind="fakta_resmi", source="sec", source_market="US", source_url=f"https://sec.gov/{code}{shares}",
                     title="AAPL: 4 Apple Inc.", assets=[("US", "AAPL")],
                     data={"form": "4", "owner": "COOK TIMOTHY D", "owner_title": "CEO",
                           "transactions": [{"code": code, "acquired_disposed": "A" if code == "P" else "D",
                                             "shares": shares, "price": price, "value": shares * price}]})


def test_large_insider_trade_rated_high_by_keywords():
    big_sell = importance.keyword_assess(_form4("S", 50_000, 200.0))
    assert (big_sell.importance, big_sell.direction) == ("tinggi", "negatif")
    big_buy = importance.keyword_assess(_form4("P", 10_000, 150.0))
    assert (big_buy.importance, big_buy.direction) == ("tinggi", "positif")
    small = importance.keyword_assess(_form4("P", 100, 150.0))
    assert small.importance == "rendah"


def test_ai_payload_includes_structured_data(monkeypatch):
    seen = {}

    def fake(system, user, schema, client=None):
        seen["p"] = json.loads(user)
        return schema(items=[{"idx": 0, "ringkasan": "x", "importance": "sedang", "direction": "netral"}])

    monkeypatch.setattr(importance, "ask_json", fake)
    out = importance.assess([_form4("S", 50_000, 200.0)])
    d = seen["p"]["item"][0]["data"]
    assert d["owner_title"] == "CEO" and d["transactions"][0]["code"] == "S"
    assert out[0].importance == "tinggi"  # aturan nilai transaksi tidak bisa diturunkan AI


def test_intel_brief_includes_data():
    from hedge.agents.thesis import intel_brief

    it = _form4("S", 50_000, 200.0)
    it.importance = "tinggi"
    assert intel_brief([it])[0]["data"]["transactions"][0]["value"] == 10_000_000.0


def test_keyword_assess_captures_indonesian_and_crypto_sentiment():
    pos = importance.keyword_assess(
        IntelItem(kind="berita", source="gnews", source_market="CRYPTO", source_url="https://ex.com/1",
                  title="Saylor beri sinyal pembelian bitcoin lagi", assets=[("CRYPTO", "BTC")])
    )
    assert pos.direction == "positif" and pos.scope == "aset_spesifik" and "BTC" in pos.impact_label

    neg = importance.keyword_assess(
        IntelItem(kind="berita", source="gnews", source_market="CRYPTO", source_url="https://ex.com/2",
                  title="Kiyosaki Jual Semua Bitcoin, Takut AI Bisa Retas Kripto")
    )
    assert neg.direction == "negatif" and neg.scope == "semua_crypto" and neg.reason


def test_assess_preserves_reason_scope_and_extra_assets(monkeypatch):
    def fake(system, user, schema, client=None):
        return schema(items=[{
            "idx": 0, "ringkasan": "Upgrade jaringan NEAR selesai.", "importance": "tinggi",
            "direction": "positif", "alasan": "Skalabilitas meningkat dan menarik developer baru.",
            "cakupan": "aset_spesifik", "dampak_teks": "Khusus NEAR", "aset_tambahan": ["NEAR"],
        }])

    monkeypatch.setattr(importance, "ask_json", fake)
    res = importance.assess([
        IntelItem(kind="berita", source="gnews", source_market="CRYPTO", source_url="https://ex.com/near",
                  title="NEAR Protocol upgrade live")
    ])
    assert res[0].direction == "positif"
    assert res[0].scope == "aset_spesifik"
    assert res[0].impact_label == "Khusus NEAR"
    assert res[0].extra_assets == ["NEAR"]
    assert "Skalabilitas" in res[0].reason
