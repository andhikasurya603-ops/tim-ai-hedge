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
