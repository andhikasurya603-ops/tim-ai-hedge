"""Siklus rekomendasi Python harus identik dengan supabase/functions/_shared/lifecycle.ts (fixture yang sama)."""
import json
from pathlib import Path

import pytest

from hedge.risk.lifecycle import Bar, RecState, step

CASES = json.loads((Path(__file__).parent / "fixtures" / "lifecycle_cases.json").read_text(encoding="utf-8"))


def test_fixture_covers_required_cases():
    names = " | ".join(c["name"] for c in CASES)
    assert len(CASES) >= 12
    for must in ("gap melewati SL", "TP1 dan SL di bar yang sama", "TP1 lalu SL di harga modal", "trailing naik",
                 "kedaluwarsa tanpa aktif", "kedaluwarsa saat aktif", "kedaluwarsa yang memotong bar"):
        assert must in names, must


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_python_matches_fixture(case):
    rec = RecState.from_dict(case["rec"])
    events = []
    for s in case["steps"]:
        bar = Bar(**s["bar"]) if s["bar"] else None
        rec, ev = step(rec, bar, s["now"])
        events += [[e.kind, e.price] for e in ev]
    exp = case["expected"]
    assert events == exp["events"]
    assert rec.status == exp["status"]
    assert rec.stop_current == pytest.approx(exp["stop_current"])
    assert rec.high_since == pytest.approx(exp["high_since"])
    assert rec.entry_price == (pytest.approx(exp["entry_price"]) if exp["entry_price"] is not None else None)
