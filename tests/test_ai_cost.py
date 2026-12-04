"""Biaya DeepSeek: tarif jam sibuk/sepi, batas bulanan rupiah, dan urutan provider per job."""
import json
from datetime import datetime, timezone

import httpx
import pytest
from pydantic import BaseModel

from hedge.agents import ai_cost, llm

THU_PEAK = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)  # Kamis 09.00 WIB
THU_OFF = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)  # Kamis 12.00 WIB
SAT = datetime(2026, 12, 5, 2, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("at,peak", [
    (THU_PEAK, True), (THU_OFF, False), (datetime(2026, 12, 3, 6, 0, tzinfo=timezone.utc), True),
    (datetime(2026, 12, 3, 9, 59, tzinfo=timezone.utc), True), (datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc), False),
    (datetime(2026, 12, 3, 0, 59, tzinfo=timezone.utc), False), (SAT, False),
])
def test_peak_hours(at, peak):
    assert ai_cost.is_peak(at) is peak


def test_cost_peak_and_off_peak():
    usage = {"prompt_cache_hit_tokens": 1_000_000, "prompt_cache_miss_tokens": 1_000_000, "completion_tokens": 1_000_000}
    assert ai_cost.cost_usd("deepseek-flash", usage, THU_PEAK) == pytest.approx(0.006 + 0.30 + 1.20)
    assert ai_cost.cost_usd("deepseek-flash", usage, THU_OFF) == pytest.approx((0.006 + 0.30 + 1.20) / 2)
    # tanpa rincian cache: semua prompt dihitung cache miss; model tak dikenal dihitung tarif pro (lebih mahal)
    assert ai_cost.cost_usd("model-baru", {"prompt_tokens": 1_000_000, "completion_tokens": 0}, THU_PEAK) == \
        pytest.approx(1.32)


@pytest.fixture
def store(monkeypatch):
    data: dict = {}
    sent: list[str] = []
    monkeypatch.setenv("SUPABASE_URL", "http://db.test")
    monkeypatch.setattr(ai_cost, "_get", lambda k: data.get(k))
    monkeypatch.setattr(ai_cost, "_set", lambda k, v: data.__setitem__(k, v))
    monkeypatch.setattr(ai_cost, "_kurs", lambda: 16_000.0)
    monkeypatch.setattr(ai_cost, "_send", sent.append)
    data["sent"] = sent
    return data


def test_mode_by_job_time_and_spend(store):
    assert ai_cost.mode("morning", THU_PEAK) == "utama"
    assert ai_cost.mode("intel", THU_PEAK) == "cadangan"  # jam sibuk: intel pakai gratis dulu
    assert ai_cost.mode("intel", THU_OFF) == "utama"
    store["deepseek_spend"] = {"bulan": "2026-12", "rp": 75_000}
    assert ai_cost.mode("morning", THU_OFF) == "cadangan"
    assert ai_cost.mode("cek", THU_PEAK) == "utama"  # /cek tetap DeepSeek sampai batas maksimum
    store["deepseek_spend"] = {"bulan": "2026-12", "rp": 100_000}
    assert ai_cost.mode("cek", THU_OFF) == "mati"
    store["deepseek_spend"] = {"bulan": "2026-11", "rp": 100_000}  # bulan baru: hitungan mulai dari nol
    assert ai_cost.mode("cek", THU_OFF) == "utama"


def test_cap_from_settings(store):
    store["deepseek_cap"] = {"target_rp": 10_000, "maks_rp": 20_000}
    store["deepseek_spend"] = {"bulan": "2026-12", "rp": 15_000}
    assert ai_cost.mode("cek", THU_OFF) == "utama" and ai_cost.mode("morning", THU_OFF) == "cadangan"


def test_record_accumulates_and_notifies_once(store):
    usage = {"prompt_cache_miss_tokens": 0, "completion_tokens": 1_000_000}  # US$0,6 off-peak = Rp9.600
    for _ in range(8):
        ai_cost.record("deepseek-flash", usage, THU_OFF)
    spend = store["deepseek_spend"]
    assert spend["bulan"] == "2026-12" and spend["rp"] == pytest.approx(76_800)
    assert len(store["sent"]) == 1 and "Rp76.800" in store["sent"][0] and "Rp75.000" in store["sent"][0]
    for _ in range(3):
        ai_cost.record("deepseek-flash", usage, THU_OFF)
    assert len(store["sent"]) == 2 and "Rp100.000" in store["sent"][1]


class Out(BaseModel):
    score: int


def _client(order):
    seen = []

    def h(req):
        host = req.url.host
        p = "gemini" if "generativelanguage" in host else "deepseek" if "deepseek" in host else "groq"
        seen.append(p)
        if p == "gemini":
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"score": 1}'}]}}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"score": 2}'}}],
                                         "usage": {"prompt_cache_miss_tokens": 1000, "completion_tokens": 100,
                                                   "total_tokens": 1100}})
    c = httpx.Client(transport=httpx.MockTransport(h))
    c.seen = seen
    return c


@pytest.fixture
def keys(monkeypatch):
    for k in ("DEEPSEEK_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.setenv(k, "x")


def test_ask_json_uses_free_first_in_cadangan_mode(keys, monkeypatch):
    monkeypatch.setattr(ai_cost, "mode", lambda job, now=None: "cadangan")
    c = _client(None)
    assert llm.ask_json("s", "u", Out, client=c).score == 1
    assert c.seen == ["gemini"]


def test_ask_json_skips_deepseek_when_cap_reached(keys, monkeypatch):
    monkeypatch.setattr(ai_cost, "mode", lambda job, now=None: "mati")
    monkeypatch.delenv("GEMINI_API_KEY")
    c = _client(None)
    assert llm.ask_json("s", "u", Out, client=c).score == 2
    assert c.seen == ["groq"]


def test_deepseek_call_records_cost(keys, monkeypatch):
    got = []
    monkeypatch.setattr(ai_cost, "record", lambda model, usage, at=None: got.append((model, usage["completion_tokens"])))
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-flash")
    c = _client(None)
    assert llm.ask_json("s", "u", Out, client=c).score == 2
    assert c.seen == ["deepseek"] and got == [("deepseek-flash", 100)]
