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
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    llm.CALLS.clear()


def client(responses):
    """responses: list of (provider, status, body). Dipakai berurutan."""
    seen = []

    def handler(request: httpx.Request):
        host = request.url.host
        provider = "gemini" if "generativelanguage" in host else "deepseek" if "deepseek" in host else "groq"
        c.requests.append(request)
        exp_provider, status, body = responses[len(seen)]
        seen.append(provider)
        assert provider == exp_provider, f"panggilan ke {provider}, diharapkan {exp_provider}"
        return httpx.Response(status, json=body)

    c = httpx.Client(transport=httpx.MockTransport(handler))
    c.seen = seen
    c.requests = []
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


# ---------- DeepSeek (berbayar kecil, utama kalau kuncinya ada) ----------

@pytest.fixture
def deepseek(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "d")
    monkeypatch.setenv("DEEPSEEK_MODEL", "ds-test")
    monkeypatch.setattr(llm, "_notify_deepseek_balance", lambda: None)


def test_deepseek_first_when_key_set(deepseek):
    c = client([("deepseek", 200, groq_body(json.dumps({"stance": "normal", "score": 8})))])
    assert llm.ask_json("sys", "user", Out, client=c).score == 8
    assert c.seen == ["deepseek"]
    req = c.requests[0]
    assert str(req.url) == "https://api.deepseek.com/chat/completions"
    assert req.headers["Authorization"] == "Bearer d"
    body = json.loads(req.content)
    assert body["model"] == "ds-test" and body["response_format"] == {"type": "json_object"}
    assert llm.CALLS["deepseek"] == 1


def test_deepseek_default_model(deepseek, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_MODEL")
    c = client([("deepseek", 200, groq_body(json.dumps({"stance": "normal", "score": 8})))])
    llm.ask_json("sys", "user", Out, client=c)
    assert json.loads(c.requests[0].content)["model"] == llm.DEFAULT_DEEPSEEK_MODEL == "deepseek-flash"


def test_deepseek_down_falls_back_to_gemini(deepseek):
    c = client([("deepseek", 503, {}),
                ("gemini", 200, gemini_body(json.dumps({"stance": "normal", "score": 4})))])
    assert llm.ask_json("sys", "user", Out, client=c).score == 4
    assert c.seen == ["deepseek", "gemini"]


def test_deepseek_balance_empty_alerts_and_falls_back(deepseek, monkeypatch):
    alerts = []
    monkeypatch.setattr(llm, "_notify_deepseek_balance", lambda: alerts.append(1))
    c = client([("deepseek", 402, {"error": {"message": "Insufficient Balance"}}),
                ("gemini", 200, gemini_body(json.dumps({"stance": "normal", "score": 4})))])
    assert llm.ask_json("sys", "user", Out, client=c).score == 4
    assert alerts == [1]


def test_balance_alert_once_per_day(monkeypatch):
    from hedge.notify import telegram
    from hedge.store import db

    store, sent = {}, []
    monkeypatch.setattr(db, "get_setting", lambda k: store.get(k))
    monkeypatch.setattr(db, "set_setting", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(telegram, "send", lambda text, **k: sent.append(text))
    monkeypatch.setenv("SUPABASE_URL", "http://x")
    llm._notify_deepseek_balance()
    llm._notify_deepseek_balance()
    assert len(sent) == 1 and "Saldo DeepSeek habis" in sent[0]


def test_workflows_pass_deepseek_key():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    for name in ("morning", "intel", "onchain", "listing", "cek", "weekly", "evening"):
        text = (root / f"{name}.yml").read_text(encoding="utf-8")
        assert "DEEPSEEK_API_KEY: ${{ secrets.DEEPSEEK_API_KEY }}" in text, name
        assert "DEEPSEEK_MODEL: ${{ vars.DEEPSEEK_MODEL }}" in text, name
