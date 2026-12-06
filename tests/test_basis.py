"""Tes pembedahan dasar setup (kode, Rp0) sebelum memanggil AI."""
from hedge.analysis import basis


def _summary(*, trend=True, breakout=False, overext=False, vol=1.0):
    return {
        "close_di_atas_ema20": trend,
        "ema20_di_atas_ema50": trend,
        "breakout_high_20h": breakout,
        "overextended": overext,
        "rasio_volume": vol,
    }


def test_harian_never_includes_fundamental_or_tokenomics():
    b = basis.classify("IDX", "harian", _summary(trend=True, vol=2.0), fund_metrics={"roe": 0.25, "per": 10})
    assert b == ["teknikal", "arus"]
    assert not basis.needs_fundamental("IDX", "harian", b)
    assert not basis.needs_tokenomics("CRYPTO", "harian")


def test_swing_only_includes_active_dimensions():
    # Teknikal saja (fundamental tidak sehat)
    b1 = basis.classify("US", "swing", _summary(trend=True), fund_metrics={"roe": 0.02})
    assert b1 == ["teknikal"]
    assert not basis.needs_fundamental("US", "swing", b1)

    # Teknikal + fundamental + arus (ROE bagus + asing net beli)
    b2 = basis.classify("IDX", "swing", _summary(trend=True), whale={"asing_net_5h": 5e9},
                        fund_metrics={"roe": 0.2, "per": 14})
    assert b2 == ["teknikal", "fundamental", "arus"]
    assert basis.needs_fundamental("IDX", "swing", b2)


def test_investasi_always_requires_fundamental_and_tokenomics():
    b = basis.classify("IDX", "investasi", _summary(trend=False), fund_metrics={})
    assert "fundamental" in b
    assert basis.needs_fundamental("IDX", "investasi", b)
    assert basis.needs_tokenomics("CRYPTO", "investasi")
    assert basis.needs_tokenomics("CRYPTO", "swing")


def test_overextended_without_flow_or_fund_gives_empty_basis():
    b = basis.classify("IDX", "swing", _summary(trend=True, overext=True, vol=0.8), fund_metrics={"roe": 0.05})
    assert b == []


def test_flow_direction_detects_distribution():
    assert basis.flow_direction("IDX", {"asing_net_5h": -2e9}) == -1
    assert basis.flow_direction("US", {"form4_90h": {"bersih_usd": -500_000}}) == -1
    assert basis.flow_direction("CRYPTO", {"sinyal_onchain_7h": ["whale ke exchange"]}) == -1
    assert basis.flow_direction("CRYPTO", {"smart_money_beli_7h": 2}) == 1


def test_fundamental_ok_allows_high_der_for_financial_sector():
    bank = {"sektor": "Financial Services", "roe": 0.19, "per": 15.0, "der": 680.0, "pertumbuhan_laba": 0.12}
    non_bank = {"sektor": "Industrials", "roe": 0.19, "per": 15.0, "der": 680.0, "pertumbuhan_laba": 0.12}
    assert basis.fundamental_ok(bank) is True
    assert basis.fundamental_ok(non_bank) is False


def test_fundamental_ok_peg_growth_and_fcf_quality():
    growth = {"sektor": "Technology", "roe": 0.25, "per": 38.0, "pertumbuhan_laba": 0.35, "arus_kas_bebas": 1e9}
    expensive_slow = {"sektor": "Technology", "roe": 0.25, "per": 38.0, "pertumbuhan_laba": 0.05}
    bad_fcf = {"sektor": "Consumer Cyclical", "roe": 0.18, "per": 12.0, "laba_bersih": 1e9, "arus_kas_bebas": -5e8}
    assert basis.fundamental_ok(growth) is True
    assert basis.fundamental_ok(expensive_slow) is False
    assert basis.fundamental_ok(bad_fcf) is False
