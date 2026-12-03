from hedge import config


def test_risk_table_matches_spec():
    assert config.RISK_PCT == {
        "L1": 0.02, "MAJOR": 0.02, "L2": 0.015, "ALT": 0.015, "L3": 0.01, "MICIN": 0.005,
    }
    assert all(config.MIN_RR[t] == 2.0 for t in ("L1", "L2", "L3", "MAJOR", "ALT"))
    assert config.MAX_PICKS_PER_MARKET == 3
    assert config.SIM_START_CAPITAL == 10_000_000
    assert config.MIN_CONVICTION == 5
    assert config.FULL_CONVICTION == 7
    assert config.MICIN_MAX_EXPOSURE == 0.10
    assert config.MAX_POSITION_VALUE == 0.20
    assert config.SL_ATR_MULT == {"harian": 1.0, "swing": 1.5, "investasi": 2.5}
    assert config.RESISTANCE_LOOKBACK == {"harian": 20, "swing": 60, "investasi": 250}
    assert config.US_MIN_PRICE == 1.0


def test_micin_rr_is_three():
    assert config.MIN_RR["MICIN"] == 3.0


def test_asset_has_quote_ccy():
    from hedge.models import Asset

    a = Asset(symbol="BBCA", market="IDX", tier="L1", name="BCA", venues=["sekuritas"], mcap=1e15, quote_ccy="IDR")
    assert a.quote_ccy == "IDR"
