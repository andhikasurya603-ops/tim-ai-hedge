"""Pencatatan job di tabel `runs` dan notifikasi Telegram kalau gagal. Tidak pernah diam."""
from __future__ import annotations

import html
import logging
from contextlib import contextmanager

from hedge.notify import telegram
from hedge.store import db

log = logging.getLogger(__name__)


@contextmanager
def guard(job: str):
    run_id = None
    try:
        run_id = db.run_start(job)
    except Exception as e:  # noqa: BLE001
        log.warning("Gagal mencatat awal job %s: %s", job, e)
    try:
        yield run_id
    except BaseException as e:
        msg = str(e) or type(e).__name__
        try:
            telegram.send(f"⚠️ Job {html.escape(job, quote=False)} gagal: {html.escape(msg, quote=False)}")
        except Exception as te:  # noqa: BLE001
            log.error("Notifikasi Telegram gagal: %s", te)
        if run_id is not None:
            try:
                db.run_finish(run_id, ok=False, error=f"{type(e).__name__}: {msg}")
            except Exception as de:  # noqa: BLE001
                log.error("Gagal mencatat akhir job %s: %s", job, de)
        raise
    else:
        if run_id is not None:
            db.run_finish(run_id, ok=True)
