"""Klien LLM: Gemini (utama) → Groq (cadangan), keluaran JSON tervalidasi pydantic.

Nama model dibaca dari env GEMINI_MODEL / GROQ_MODEL; default di bawah hanya cadangan.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections import Counter
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from hedge.agents import budget

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"  # llama-3.3-70b-versatile dicabut Groq (Des 2026)
TIMEOUT = 90

# Jumlah panggilan per provider dalam satu proses (untuk laporan kuota).
CALLS: Counter = Counter()


class LLMUnavailable(RuntimeError):
    """Semua provider gagal (kuota habis, error server, atau JSON tidak valid)."""


class _SwitchProvider(Exception):
    pass


def _extract_json(text: str) -> str:
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    return m.group(1).strip() if m else text


def _system_with_schema(system: str, schema: type[BaseModel]) -> str:
    return (f"{system}\n\nBalas HANYA dengan satu objek JSON valid (tanpa teks lain) "
            f"yang sesuai skema JSON berikut:\n{json.dumps(schema.model_json_schema(), ensure_ascii=False)}")


def _gemini(client: httpx.Client, system: str, user: str) -> tuple[str, int]:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise _SwitchProvider("GEMINI_API_KEY kosong")
    model = os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
    r = client.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key},
        json={
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
        },
        timeout=TIMEOUT,
    )
    if r.status_code != 200:
        raise _SwitchProvider(f"Gemini HTTP {r.status_code}")
    j = r.json()
    parts = j["candidates"][0]["content"]["parts"]
    tokens = int((j.get("usageMetadata") or {}).get("totalTokenCount") or 0)
    return "".join(p.get("text", "") for p in parts), tokens


def _groq(client: httpx.Client, system: str, user: str) -> tuple[str, int]:
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise _SwitchProvider("GROQ_API_KEY kosong")
    model = os.environ.get("GROQ_MODEL") or DEFAULT_GROQ_MODEL
    r = client.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
            "temperature": 0.3,
        },
        timeout=TIMEOUT,
    )
    if r.status_code != 200:
        raise _SwitchProvider(f"Groq HTTP {r.status_code}")
    j = r.json()
    tokens = int((j.get("usage") or {}).get("total_tokens") or 0)
    return j["choices"][0]["message"]["content"], tokens


PROVIDERS = (("gemini", _gemini), ("groq", _groq))
KEY_ENV = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}


def ask_json(system: str, user: str, schema: type[T], client: httpx.Client | None = None) -> T:
    """Raise BudgetExhausted kalau kuota job aktif (budget.job) habis; LLMUnavailable kalau semua provider gagal."""
    job = budget.current_job()
    own = client is None
    client = client or httpx.Client()
    sys_full = _system_with_schema(system, schema)
    errors: list[str] = []
    try:
        for name, call in PROVIDERS:
            if not os.environ.get(KEY_ENV.get(name, "")):
                errors.append(f"{name}: {KEY_ENV.get(name)} kosong")
                continue
            for attempt in range(2):  # satu retry kalau JSON tidak valid
                if job and not budget.take(job):
                    raise budget.BudgetExhausted(job)
                try:
                    CALLS[name] += 1
                    text, tokens = call(client, sys_full, user)
                    budget.add_tokens(name, tokens)
                except _SwitchProvider as e:
                    if "kosong" in str(e):
                        CALLS[name] -= 1
                    errors.append(f"{name}: {e}")
                    break
                except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
                    errors.append(f"{name}: {type(e).__name__}: {e}")
                    break
                try:
                    return schema.model_validate_json(_extract_json(text))
                except (ValidationError, ValueError) as e:
                    errors.append(f"{name}: JSON tidak valid (percobaan {attempt + 1})")
                    log.warning("%s JSON tidak valid: %s", name, str(e)[:200])
        raise LLMUnavailable("; ".join(errors) or "tidak ada provider")
    finally:
        if own:
            client.close()
