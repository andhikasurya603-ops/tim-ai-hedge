import json

import httpx
import pytest
from pydantic import BaseModel

from hedge.agents import budget, llm


class Out(BaseModel):
    x: int


def test_ask_json_raises_budget_exhausted(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setattr(budget, "take", lambda job, n=1: False)
    calls = []
    c = httpx.Client(transport=httpx.MockTransport(lambda r: (calls.append(1), httpx.Response(200, json={}))[1]))
    with budget.job("cek"), pytest.raises(budget.BudgetExhausted):
        llm.ask_json("s", "u", Out, client=c)
    assert calls == []
    assert not issubclass(budget.BudgetExhausted, llm.LLMUnavailable)


def test_ask_json_takes_budget_per_attempt(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("GROQ_API_KEY", "q")
    taken = []
    monkeypatch.setattr(budget, "take", lambda job, n=1: (taken.append(job), True)[1])
    bodies = iter([{"candidates": [{"content": {"parts": [{"text": "rusak"}]}}]},
                   {"candidates": [{"content": {"parts": [{"text": json.dumps({"x": 1})}]}}]}])
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=next(bodies))))
    with budget.job("intel"):
        assert llm.ask_json("s", "u", Out, client=c).x == 1
    assert taken == ["intel", "intel"]


def test_no_job_context_no_budget(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setattr(budget, "take", lambda job, n=1: pytest.fail("tidak boleh dipanggil"))
    c = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"x": 2}'}]}}]})))
    assert llm.ask_json("s", "u", Out, client=c).x == 2


def test_job_contextvar_nesting():
    assert budget.current_job() is None
    with budget.job("morning"):
        assert budget.current_job() == "morning"
        with budget.job("morning_cio"):
            assert budget.current_job() == "morning_cio"
        assert budget.current_job() == "morning"
    assert budget.current_job() is None


def test_cio_uses_reserved_budget_inside_morning(monkeypatch):
    from hedge.agents import roles

    seen = []

    def fake_ask(system, user, schema, client=None):
        seen.append(budget.current_job())
        return schema(picks=[])

    monkeypatch.setattr(roles, "ask_json", fake_ask)
    with budget.job("morning"):
        roles.cio_decide("IDX", "normal", [{"symbol": "BBCA"}])
        assert budget.current_job() == "morning"
    with budget.job("cek"):
        roles.cio_decide("IDX", "normal", [{"symbol": "BBCA"}])
    assert seen == ["morning_cio", "cek"]
