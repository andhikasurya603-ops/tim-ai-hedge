import json

import httpx
import pytest
from pydantic import BaseModel

from hedge.agents import llm


class Out(BaseModel):
    stance: str
    score: int


def gemini_body(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def groq_body(text):
    return {"choices": [{"message": {"content": text}}]}


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g")
    monkeypatch.setenv("GROQ_API_KEY", "q")
    monkeypatch.setenv("GEMINI_MODEL", "gem-test")
    monkeypatch.setenv("GROQ_MODEL", "groq-test")
    llm.CALLS.clear()


def client(responses):
    """responses: list of (provider, status, body). Dipakai berurutan."""
    seen = []

    def handler(request: httpx.Request):
        provider = "gemini" if "generativelanguage" in request.url.host else "groq"
        exp_provider, status, body = responses[len(seen)]
        seen.append(provider)
        assert provider == exp_provider, f"panggilan ke {provider}, diharapkan {exp_provider}"
        return httpx.Response(status, json=body)

    c = httpx.Client(transport=httpx.MockTransport(handler))
    c.seen = seen
    return c


def test_valid_json_from_gemini():
    c = client([("gemini", 200, gemini_body(json.dumps({"stance": "normal", "score": 7})))])
    out = llm.ask_json("sys", "user", Out, client=c)
    assert out == Out(stance="normal", score=7)
    assert c.seen == ["gemini"]
    assert llm.CALLS["gemini"] == 1


def test_invalid_json_retries_once_then_groq():
    c = client([
        ("gemini", 200, gemini_body("bukan json")),
        ("gemini", 200, gemini_body('{"stance": "x"}')),
        ("groq", 200, groq_body(json.dumps({"stance": "bertahan", "score": 3}))),
    ])
    out = llm.ask_json("sys", "user", Out, client=c)
    assert out.stance == "bertahan"
    assert c.seen == ["gemini", "gemini", "groq"]


def test_429_switches_to_groq():
    c = client([
        ("gemini", 429, {"error": "quota"}),
        ("groq", 200, groq_body(json.dumps({"stance": "agresif", "score": 9}))),
    ])
    assert llm.ask_json("sys", "user", Out, client=c).score == 9
    assert c.seen == ["gemini", "groq"]


def test_all_fail_raises_llm_unavailable():
    c = client([
        ("gemini", 500, {}),
        ("groq", 429, {}),
    ])
    with pytest.raises(llm.LLMUnavailable):
        llm.ask_json("sys", "user", Out, client=c)


def test_markdown_fenced_json_accepted():
    c = client([("gemini", 200, gemini_body('```json\n{"stance": "normal", "score": 5}\n```'))])
    assert llm.ask_json("sys", "user", Out, client=c).score == 5


def test_missing_key_skips_provider(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    c = client([("groq", 200, groq_body(json.dumps({"stance": "normal", "score": 6})))])
    assert llm.ask_json("sys", "user", Out, client=c).score == 6
