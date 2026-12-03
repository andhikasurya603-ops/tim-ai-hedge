"""Anggaran kuota AI harian (settings.ai_budget), dihitung atomik di Postgres (take_budget).

Nama job disalurkan lewat contextvar: pipeline membungkus kerjanya dengan `with budget.job("morning"):`
dan `ask_json` mengambil satu jatah per percobaan panggilan (retry ikut dihitung).
"""
from __future__ import annotations

import contextvars
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager

log = logging.getLogger(__name__)

_JOB: contextvars.ContextVar[str | None] = contextvars.ContextVar("ai_job", default=None)

# Di dalam job "morning", CIO memakai cadangan terpisah supaya tetap bisa memutuskan.
RESERVED = {"morning": "morning_cio"}


class BudgetExhausted(RuntimeError):
    """Kuota AI harian untuk job ini habis. Sengaja BUKAN subclass LLMUnavailable."""

    def __init__(self, job: str):
        super().__init__(f"Kuota AI harian untuk {job} habis")
        self.job = job


@contextmanager
def job(name: str) -> Iterator[None]:
    token = _JOB.set(name)
    try:
        yield
    finally:
        _JOB.reset(token)


def current_job() -> str | None:
    return _JOB.get()


def take(job: str, n: int = 1) -> bool:
    """True kalau jatah tersedia (dan sudah dipotong). Tanpa Supabase (uji lokal) selalu True."""
    if not os.environ.get("SUPABASE_URL"):
        return True
    from hedge.store import db

    try:
        return bool(db.client().rpc("take_budget", {"job": job, "n": n}).execute().data)
    except Exception as e:  # noqa: BLE001 - DB sesaat gagal: jangan matikan analisis
        log.warning("Cek kuota AI gagal (%s), panggilan tetap diizinkan", type(e).__name__)
        return True


def add_tokens(provider: str, tokens: int) -> None:
    if not tokens or not os.environ.get("SUPABASE_URL"):
        return
    from hedge.store import db

    try:
        db.client().rpc("add_ai_tokens", {"provider": provider, "tokens": int(tokens)}).execute()
    except Exception as e:  # noqa: BLE001
        log.warning("Catat token AI gagal: %s", type(e).__name__)
