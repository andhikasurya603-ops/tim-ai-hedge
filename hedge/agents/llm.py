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

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

DEFAULT_GEMINI_MODEL = "gemini-flash-latest"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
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


def _gemini(client: httpx.Client, system: str, user: str) -> str:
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
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts)


def _groq(client: httpx.Client, system: str, user: str) -> str:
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
    return r.json()["choices"][0]["message"]["content"]


PROVIDERS = (("gemini", _gemini), ("groq", _groq))


def ask_json(system: str, user: str, schema: type[T], client: httpx.Client | None = None) -> T:
    own = client is None
    client = client or httpx.Client()
    sys_full = _system_with_schema(system, schema)
    errors: list[str] = []
    try:
        for name, call in PROVIDERS:
            for attempt in range(2):  # satu retry kalau JSON tidak valid
                try:
                    CALLS[name] += 1
                    text = call(client, sys_full, user)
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
