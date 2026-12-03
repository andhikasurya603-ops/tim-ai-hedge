import json
from pathlib import Path

import pytest

from hedge.models import Sizing
from hedge.risk.sizing import apply_micin_cap, size_position

CASES = json.loads((Path(__file__).parent / "fixtures" / "sizing_cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_sizing_fixture_cases(case):
    s = size_position(**case["input"])
    exp = case["expected"]
    assert s.risk_pct == pytest.approx(exp["risk_pct"], abs=1e-9)
    assert s.units == pytest.approx(exp["units"], rel=1e-6, abs=1e-6)
    assert s.lots == exp["lots"]
    assert s.value == pytest.approx(exp["value"], rel=1e-6, abs=1e-6)
    assert s.flag == exp["flag"]


def test_every_case_has_fx():
    assert all("fx_to_idr" in c["input"] for c in CASES)
    assert any(c["input"]["fx_to_idr"] == 16000 for c in CASES)


def test_idx_lot_zero_flagged():
    s = size_position(1_000_000, "IDX", "L3", 6, 9500, 9000)
    assert s.lots == 0
    assert s.units == 0
    assert s.flag == "lot_melebihi_risiko"


def test_micin_cap_trims_second_pick():
    capital = 10_000_000
    a = Sizing(risk_pct=0.005, units=1_000_000, lots=None, value=700_000, flag=None)
    b = Sizing(risk_pct=0.005, units=1_000_000, lots=None, value=700_000, flag=None)
    out = apply_micin_cap([a, b], ["MICIN", "MICIN"], capital, existing_micin_value=0)
    assert out[0].value == pytest.approx(700_000)
    assert out[1].value == pytest.approx(300_000)
    assert out[1].units == pytest.approx(1_000_000 * 300_000 / 700_000)
    assert sum(s.value for s in out) <= 0.10 * capital + 1e-6


def test_micin_cap_zeroes_when_full_and_ignores_non_micin():
    capital = 10_000_000
    big = Sizing(risk_pct=0.02, units=1, lots=None, value=2_000_000, flag=None)
    m = Sizing(risk_pct=0.005, units=10, lots=None, value=100_000, flag=None)
    out = apply_micin_cap([big, m], ["MAJOR", "MICIN"], capital, existing_micin_value=1_000_000)
    assert out[0].value == 2_000_000
    assert out[1].units == 0 and out[1].value == 0
    assert out[1].flag == "batas_micin"
