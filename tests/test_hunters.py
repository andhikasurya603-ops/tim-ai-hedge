"""Tes TDD untuk IDX Momentum Hunters (ARA, ARB Intraday/Besok, Volume, Breakout, Foreign) & Custom Rule Engine."""
from datetime import date

import numpy as np
import pandas as pd

from hedge.analysis import hunters
from hedge.models import Asset


def _mk_df(closes, *, opens=None, highs=None, lows=None, vols=None, start="2025-06-01"):
    n = len(closes)
    c = np.array(closes, dtype=float)
    o = np.array(opens, dtype=float) if opens is not None else np.concatenate([[c[0]], c[:-1]])
    h = np.array(highs, dtype=float) if highs is not None else np.maximum(o, c) * 1.01
    l = np.array(lows, dtype=float) if lows is not None else np.minimum(o, c) * 0.99
    v = np.array(vols, dtype=float) if vols is not None else np.full(n, 5e6)
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v}, index=idx)


def test_bei_ara_and_arb_tick_rounding():
    # Aturan ARB sementara 7% sampai 31 Des 2026
    assert hunters.arb_price(1000.0, at=date(2026, 12, 7)) == 930.0
    # Harga 1010 * 0.93 = 939.3 -> dibulatkan ke atas ke tick 5 -> 940
    assert hunters.arb_price(1010.0, at=date(2026, 12, 7)) == 940.0
    # Setelah 2026: band 25% untuk 200..5000
    assert hunters.arb_price(1000.0, at=date(2027, 1, 4)) == 750.0
    # ARA untuk harga 1000 (band <=5000 = +25%) -> 1250
    assert hunters.ara_price(1000.0) == 1250.0
    # ARA untuk harga <=200 (+35%): 100 -> 135
    assert hunters.ara_price(100.0) == 135.0
    # ARA untuk harga >5000 (+20%): 6000 -> 7200
    assert hunters.ara_price(6000.0) == 7200.0


def test_ara_hunter_catches_overextended_ara_momentum_without_blocking():
    # Saham sudah reli 4 hari berturut-turut (> 2.5 ATR dari EMA20) dan hari ini melonjak +22% mendekati ARA + RVOL 3x
    base = [1000.0 + i * 2.0 for i in range(60)]
    closes = base + [1140.0, 1210.0, 1320.0, 1610.0]
    opens = [base[0]] + closes[:-1]
    highs = [c + 5.0 for c in base] + [1145.0, 1215.0, 1325.0, 1620.0]
    lows = [c - 5.0 for c in base] + [1110.0, 1140.0, 1210.0, 1320.0]
    vols = [2e6] * 60 + [3e6, 4e6, 4.5e6, 9e6]
    df = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols)

    asset = Asset("BREN", "IDX", "L1", "Barito Renewables")
    hits = hunters.run_hunters([asset], {asset.key: df}, as_of=date(2026, 12, 7))
    ids = {h.hunter_id for h in hits}
    assert "ara_hunter" in ids
    assert "volume_hunter" in ids


def test_arb_intraday_and_arb_besok_hunters():
    # Saham uptrend di atas MA200, hari ini sempat sentuh ARB 7% (prev=1000 -> low=930), lalu mantul tutup di 975 dengan CMF/asing positif
    base = [850.0 + i * 0.7 for i in range(210)]  # naik pelan ke ~996
    closes = base + [1000.0, 975.0]
    opens = [base[0]] + closes[:-1]
    highs = [c + 5.0 for c in base] + [1005.0, 980.0]
    lows = [c - 5.0 for c in base] + [990.0, 930.0]  # low=930 tepat di ARB 7% dari 1000
    vols = [3e6] * 210 + [3e6, 6e6]
    df = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols)

    asset = Asset("BBRI", "IDX", "L1", "Bank Rakyat Indonesia")
    foreign = {
        "BBRI": {"net_1d": 25e9, "net_5d": 40e9, "net_20d": 80e9, "streak": 2},
    }
    hits = hunters.run_hunters([asset], {asset.key: df}, foreign_stats=foreign, as_of=date(2026, 12, 7))
    ids = {h.hunter_id for h in hits}
    assert "arb_intraday" in ids

    # Skenario ARB besok: ditutup turun tajam -6.8% di 932 (dekat ARB) tapi di atas MA200 + akumulasi asing positif
    closes2 = base + [1000.0, 932.0]
    opens2 = [base[0]] + closes2[:-1]
    highs2 = [c + 5.0 for c in base] + [1005.0, 990.0]
    lows2 = [c - 5.0 for c in base] + [990.0, 930.0]
    df2 = _mk_df(closes2, opens=opens2, highs=highs2, lows=lows2, vols=vols)
    hits2 = hunters.run_hunters([asset], {asset.key: df2}, foreign_stats=foreign, as_of=date(2026, 12, 7))
    assert "arb_besok" in {h.hunter_id for h in hits2}


def test_breakout_foreign_and_custom_screener_rules():
    base = [1000.0 + i * 2.0 for i in range(90)]
    closes = base + [1230.0]
    opens = [base[0]] + closes[:-1]
    highs = [c + 6.0 for c in base] + [1235.0]
    lows = [c - 6.0 for c in base] + [1185.0]
    vols = [3e6] * 90 + [6.5e6]
    df_leader = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols)

    # Saham pembanding lemah agar leader dapat RS rank tinggi
    laggard_closes = [1000.0 - i * 1.0 for i in range(91)]
    df_lag = _mk_df(laggard_closes)
    bench = _mk_df([1000.0 + i * 0.2 for i in range(91)])

    a1 = Asset("ANTM", "IDX", "L1")
    a2 = Asset("LAGG", "IDX", "L2")
    foreign = {"ANTM": {"net_1d": 15e9, "net_5d": 30e9, "net_20d": 50e9, "streak": 3}}

    custom = [
        {
            "id": "custom_mom",
            "name": "Momentum Asing Kuat",
            "enabled": True,
            "alert_telegram": True,
            "rules": [
                {"metric": "rvol", "op": ">=", "value": 1.8},
                {"metric": "foreign_net_1d", "op": ">=", "value": 1e9},
                {"metric": "close", "op": ">", "value_metric": "ema20"},
            ],
        },
        {
            "id": "disabled_scr",
            "name": "Nonaktif",
            "enabled": False,
            "alert_telegram": False,
            "rules": [{"metric": "close", "op": ">", "value": 1}],
        },
    ]

    hits = hunters.run_hunters(
        [a1, a2],
        {a1.key: df_leader, a2.key: df_lag},
        benchmark=bench,
        foreign_stats=foreign,
        custom_screeners=custom,
        as_of=date(2026, 12, 7),
    )
    a1_ids = {h.hunter_id for h in hits if h.asset.symbol == "ANTM"}
    assert {"breakout_hunter", "foreign_hunter", "custom:custom_mom"}.issubset(a1_ids)
    assert all(h.hunter_id != "custom:disabled_scr" for h in hits)


def test_bsjp_open_low_and_pocket_pivot_hunters():
    # Uptrend stabil 60 hari, 10 hari terakhir ada 1 hari merah besar (vol 4e6),
    # lalu hari terakhir buka tepat di low (Open=Low), naik +5.5%, CLV 0.90, vol 5.5e6 (> max down-vol 10H & RVOL > 2x)
    base = [1000.0 + i * 1.5 for i in range(55)]
    # 5 hari base sebelum hari terakhir: turun ringan hari ke -3 dengan volume 4e6
    tail_c = [1082.0, 1076.0, 1070.0, 1075.0, 1080.0, 1140.0]
    closes = base + tail_c
    opens = [base[0]] + closes[:-1]
    opens[-1] = 1080.0  # Open == Low hari terakhir
    highs = [c + 4.0 for c in base] + [1086.0, 1082.0, 1078.0, 1078.0, 1083.0, 1145.0]
    lows = [c - 4.0 for c in base] + [1078.0, 1074.0, 1068.0, 1070.0, 1074.0, 1080.0]
    vols = [2e6] * 55 + [2e6, 2.2e6, 4.0e6, 1.8e6, 1.9e6, 5.5e6]
    df = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols)

    asset = Asset("AKRA", "IDX", "L2", "AKR Corporindo")
    hits = hunters.run_hunters([asset], {asset.key: df}, as_of=date(2026, 12, 7))
    ids = {h.hunter_id for h in hits}
    assert "bsjp_hunter" in ids
    assert "open_low_hunter" in ids
    assert "pocket_pivot" in ids


def test_minervini_vcp_canslim_and_ratio_scale_rules():
    # Uptrend panjang 230 hari (MA50 > MA150 > MA200 naik), lalu volatilitas menyempit 10 hari terakhir (ATR5 < 0.85 * ATR20)
    trend = [500.0 + i * 2.5 for i in range(215)]
    # Konsolidasi ketat dekat 52W high (range < 3%) dengan wick harian mengecil
    tight = [1038.0 + (i % 2) * 1.5 for i in range(15)]
    closes = trend + tight
    opens = [trend[0]] + closes[:-1]
    highs = [c + 12.0 for c in trend] + [c + 2.0 for c in tight]
    lows = [c - 12.0 for c in trend] + [c - 2.0 for c in tight]
    vols = [3e6] * len(trend) + [2.5e6] * 14 + [3.5e6]
    df_leader = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols, start="2025-01-01")
    df_lag = _mk_df([1000.0 - i * 1.5 for i in range(len(closes))], start="2025-01-01")
    bench = _mk_df([1000.0 + i * 0.2 for i in range(len(closes))], start="2025-01-01")

    bank = Asset("BBCA", "IDX", "L1")
    lag = Asset("LAGG", "IDX", "L2")

    def fake_fund(sym, mkt):
        if sym == "BBCA":
            return {"sektor": "Financial Services", "roe": 0.22, "pertumbuhan_laba": 0.18,
                    "pertumbuhan_pendapatan": 0.12, "der": 610.0, "piotroski_f": 7}
        return {"sektor": "Retail", "roe": 0.04, "pertumbuhan_laba": -0.10, "der": 220.0, "piotroski_f": 3}

    custom = [{
        "id": "vcp_scale",
        "name": "Contraction Scale",
        "enabled": True,
        "alert_telegram": False,
        "rules": [
            {"metric": "atr5", "op": "<", "value_metric": "atr20", "scale": 0.85},
            {"metric": "close", "op": ">=", "value_metric": "low_52w", "scale": 1.25},
        ],
    }]

    hits = hunters.run_hunters(
        [bank, lag],
        {bank.key: df_leader, lag.key: df_lag},
        benchmark=bench,
        fund_fetcher=fake_fund,
        custom_screeners=custom,
        as_of=date(2026, 12, 7),
    )
    bbca_ids = {h.hunter_id for h in hits if h.asset.symbol == "BBCA"}
    assert {"minervini_vcp", "canslim_id", "custom:vcp_scale"}.issubset(bbca_ids)
    assert "canslim_id" not in {h.hunter_id for h in hits if h.asset.symbol == "LAGG"}


def test_schedule_filtering_24h_vs_market_open():
    # Saat market tutup (is_market_open=False), hanya screener '24h' yang jalan; 'market_open' dilewati.
    base = [1000.0 + i * 2.0 for i in range(60)]
    closes = base + [1140.0, 1210.0, 1320.0, 1610.0]
    opens = [base[0]] + closes[:-1]
    highs = [c + 5.0 for c in base] + [1145.0, 1215.0, 1325.0, 1620.0]
    lows = [c - 5.0 for c in base] + [1110.0, 1140.0, 1210.0, 1320.0]
    vols = [2e6] * 60 + [3e6, 4e6, 4.5e6, 9e6]
    df = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols)
    bench = _mk_df([1000.0 + i * 0.2 for i in range(len(closes))])
    asset = Asset("BREN", "IDX", "L1")

    custom = [
        {"id": "c_open", "name": "Hanya Bursa", "enabled": True, "schedule": "market_open",
         "rules": [{"metric": "rvol", "op": ">=", "value": 1.5}]},
        {"id": "c_24h", "name": "Jalan 24 Jam", "enabled": True, "schedule": "24h",
         "rules": [{"metric": "rvol", "op": ">=", "value": 1.5}]},
    ]

    closed_hits = hunters.run_hunters(
        [asset], {asset.key: df}, benchmark=bench, custom_screeners=custom, is_market_open=False, as_of=date(2026, 12, 7),
    )
    closed_ids = {h.hunter_id for h in closed_hits}
    assert "ara_hunter" not in closed_ids  # market_open only
    assert "volume_hunter" not in closed_ids  # market_open only
    assert "custom:c_open" not in closed_ids
    assert "breakout_hunter" in closed_ids  # 24h
    assert "custom:c_24h" in closed_ids  # 24h


