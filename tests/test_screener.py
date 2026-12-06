"""Tes TDD screener multi-strategi (IDX, US, CRYPTO) dan kurasi Kepala Tim (CIO)."""
import numpy as np
import pandas as pd

from hedge.agents import roles
from hedge.analysis import screener
from hedge.models import Asset


def _mk_df(closes, *, highs=None, lows=None, vols=None, start="2025-01-01"):
    n = len(closes)
    c = np.array(closes, dtype=float)
    o = np.concatenate([[c[0]], c[:-1]])
    h = np.array(highs, dtype=float) if highs is not None else np.maximum(o, c) * 1.01
    l = np.array(lows, dtype=float) if lows is not None else np.minimum(o, c) * 0.99
    v = np.array(vols, dtype=float) if vols is not None else np.full(n, 1e7)
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v}, index=idx)


def test_pullback_strategy_finds_healthy_dip_in_uptrend_with_room_to_resistance():
    # Uptrend kuat 205 bar sampai 151, cetak puncak 158 (resistance jauh untuk RR >= 2.0),
    # lalu pullback tenang di atas EMA50 dan bar terakhir mantul dekat high (CLV >= 0.7).
    up = [100 + i * 0.25 for i in range(205)]
    peak = [152.0, 158.0, 157.0, 154.0, 151.5, 149.5, 148.0, 147.0, 146.5, 148.5]
    closes = up + peak
    vols = [1e7] * 205 + [1.2e7, 1.3e7, 8e6, 6e6, 5e6, 4.5e6, 4e6, 4e6, 4e6, 1.1e7]
    highs = [c + 0.6 for c in closes]
    lows = [c - 0.6 for c in closes]
    highs[-1] = 148.7
    lows[-1] = 146.3
    df = _mk_df(closes, highs=highs, lows=lows, vols=vols)
    bench = _mk_df([100 + i * 0.1 for i in range(len(closes))])

    asset = Asset("BBCA", "IDX", "L1", "Bank Central Asia")
    out = screener.screen([asset], {asset.key: df}, "pullback", benchmarks={"IDX": bench})
    assert len(out) == 1
    assert out[0].strategy == "pullback"
    assert out[0].style == "swing"
    assert out[0].levels.rr >= 2.0


def test_breakout_strategy_differentiates_crypto_volume_threshold():
    # Crypto butuh volume breakout >= 2.0x, sedangkan US cukup >= 1.5x
    base = [100.0 + i * 0.1 for i in range(210)]
    # 5 bar terakhir konsolidasi sempit lalu breakout dengan volume 1.65x
    closes = base + [121.0, 121.1, 121.2, 121.1, 123.5]
    highs = [c + 2.0 for c in base] + [121.4, 121.4, 121.4, 121.4, 123.7]
    lows = [c - 2.0 for c in base] + [120.7, 120.8, 120.9, 120.8, 121.2]
    vols = [1e7] * 214 + [1.65e7]
    df = _mk_df(closes, highs=highs, lows=lows, vols=vols)
    bench = _mk_df([100.0 + i * 0.05 for i in range(len(closes))])

    us_asset = Asset("NVDA", "US", "L1", "Nvidia")
    cr_asset = Asset("SOL", "CRYPTO", "MAJOR", "Solana")
    us_out = screener.screen([us_asset], {us_asset.key: df}, "breakout", benchmarks={"US": bench})
    cr_out = screener.screen([cr_asset], {cr_asset.key: df}, "breakout", benchmarks={"CRYPTO": bench})
    assert len(us_out) == 1
    assert len(cr_out) == 0  # 1.65x belum cukup untuk crypto (butuh >= 2.0x)


def test_idx_ara_yesterday_is_allowed_in_harian_screener():
    # Saham IDX kemarin naik tajam (+24%, ARA) dan hari ini masih kuat likuid + CLV tinggi -> tetap boleh lolos
    base = [1000.0 + i * 2.0 for i in range(60)]
    closes = base + [1120.0, 1390.0, 1450.0]  # kemarin +24.1%, hari ini lanjut kuat
    highs = [c + 10.0 for c in base] + [1125.0, 1390.0, 1460.0]
    lows = [c - 10.0 for c in base] + [1100.0, 1130.0, 1380.0]
    vols = [1e6] * 60 + [1.5e6, 3.0e6, 2.5e6]
    df = _mk_df(closes, highs=highs, lows=lows, vols=vols)

    asset = Asset("BREN", "IDX", "L1")
    out = screener.screen([asset], {asset.key: df}, "harian")
    assert len(out) == 1
    assert out[0].asset.symbol == "BREN"


def test_investasi_strategy_filters_bad_fundamental_but_keeps_bank():
    closes = [1000.0 + i * 0.5 for i in range(219)] + [1115.0]
    df = _mk_df(closes, highs=[c + 5.0 for c in closes], lows=[c - 5.0 for c in closes], vols=[1e7] * 220)
    bank = Asset("BBCA", "IDX", "L1")
    junk = Asset("JUNK", "IDX", "L2")

    def fake_fund(sym, mkt):
        if sym == "BBCA":
            return {"sektor": "Financial Services", "roe": 0.21, "per": 18.0, "der": 620.0, "pertumbuhan_laba": 0.12}
        return {"sektor": "Industrials", "roe": 0.03, "per": 60.0, "der": 350.0, "pertumbuhan_laba": -0.25}

    out = screener.screen([bank, junk], {bank.key: df, junk.key: df}, "investasi", fund_fetcher=fake_fund)
    assert [c.asset.symbol for c in out] == ["BBCA"]


def test_curate_screener_omits_fundamental_for_harian_and_validates_anti_rumor(monkeypatch):
    closes = [100 + i * 0.5 for i in range(80)]
    df = _mk_df(closes, highs=[c + 0.5 for c in closes], lows=[c - 1.5 for c in closes], vols=[1e7] * 79 + [2.5e7])
    asset = Asset("ANTM", "IDX", "L1")
    cands = screener.screen([asset], {asset.key: df}, "harian")
    assert len(cands) == 1

    captured_payloads = []

    def fake_ask(system_prompt, user_json, schema, **kwargs):
        import json
        captured_payloads.append(json.loads(user_json))
        return schema.model_validate({
            "pilihan": [
                {
                    "symbol": "ANTM",
                    "conviction": 8,
                    "tesis": "Momentum dan lonjakan volume 2,5x menjaga kelanjutan tren harian.",
                    "katalis": ["Volume breakout 20 hari"],
                    "risiko": ["Profit taking intraday"],
                    "reasons": [{"kind": "teknikal", "ref": "Breakout volume tinggi"}],
                }
            ],
            "catatan": "Fokus momentum likuid.",
        })

    monkeypatch.setattr(roles, "ask_json", fake_ask)
    curated = roles.curate_screener("IDX", "harian", "normal", cands, context={"fund": {"ANTM": {"roe": 0.2}}})
    assert len(curated.picks) == 1
    assert curated.picks[0].symbol == "ANTM"
    # Untuk strategi harian (day trade), payload ke Kepala Tim tidak menyertakan fundamental
    sent_cand = captured_payloads[0]["kandidat"][0]
    assert "fundamental" not in sent_cand
    assert "teknikal" in sent_cand["dasar_setup"]


def test_screener_excludes_micin_by_default_and_enforces_5b_crypto_liquidity():
    closes = [100.0 + i * 0.4 for i in range(79)] + [132.5]
    # Turnover 132 * 5e7 = Rp6.6 M/hari (>= Rp5 M)
    df_liq = _mk_df(closes, highs=[c + 0.5 for c in closes], lows=[c - 1.5 for c in closes], vols=[5e7] * 79 + [1.2e8])
    # Turnover 132 * 1e7 = Rp1.32 M/hari (< Rp5 M untuk ALT, tapi >= Rp1 M untuk MICIN)
    df_thin = _mk_df(closes, highs=[c + 0.5 for c in closes], lows=[c - 1.5 for c in closes], vols=[1e7] * 79 + [2.5e7])
    alt_liq = Asset("LINK", "CRYPTO", "ALT")
    alt_thin = Asset("THIN", "CRYPTO", "ALT")
    micin = Asset("PEPE2", "CRYPTO", "MICIN")

    out = screener.screen(
        [alt_liq, alt_thin, micin],
        {alt_liq.key: df_liq, alt_thin.key: df_thin, micin.key: df_liq},
        "harian",
    )
    assert [c.asset.symbol for c in out] == ["LINK"]

    # Dengan include_micin=True, MICIN ikut masuk
    out_micin = screener.screen(
        [alt_liq, micin],
        {alt_liq.key: df_liq, micin.key: df_liq},
        "harian",
        include_micin=True,
    )
    assert {c.asset.symbol for c in out_micin} == {"LINK", "PEPE2"}


def test_tier_priority_l1_before_l2_before_l3_and_strict_l3_guards():
    closes = [1000.0 + i * 2.0 for i in range(79)] + [1165.0]
    # Volume ratio 2.2x, CLV tinggi (>0.75), CMF > 0, turnover = 1000 * 3e6 = Rp3 M/hari (>= Rp2 M batas L3 IDX)
    df_strong = _mk_df(closes, highs=[c + 3.0 for c in closes], lows=[c - 8.0 for c in closes],
                       vols=[3e6] * 79 + [6.6e6])
    # L3 dengan turnover Rp1,5 M/hari (lolos batas normal Rp1 M tapi di bawah batas ketat L3 Rp2 M)
    df_thin_l3 = _mk_df(closes, highs=[c + 3.0 for c in closes], lows=[c - 8.0 for c in closes],
                        vols=[1.5e6] * 79 + [3.3e6])
    # L3 dengan volume spike lemah (1.3x < 1.8x) -> ditolak oleh penjaga L3
    df_weak_l3 = _mk_df(closes, highs=[c + 3.0 for c in closes], lows=[c - 8.0 for c in closes],
                        vols=[3e6] * 79 + [4.0e6])

    l1 = Asset("BBCA", "IDX", "L1")
    l2 = Asset("AKRA", "IDX", "L2")
    l3_ok = Asset("L3OK", "IDX", "L3")
    l3_thin = Asset("L3THIN", "IDX", "L3")
    l3_weak = Asset("L3WEAK", "IDX", "L3")

    out = screener.screen(
        [l3_ok, l2, l1, l3_thin, l3_weak],
        {l1.key: df_strong, l2.key: df_strong, l3_ok.key: df_strong, l3_thin.key: df_thin_l3, l3_weak.key: df_weak_l3},
        "harian",
    )
    assert [c.asset.symbol for c in out] == ["BBCA", "AKRA", "L3OK"]

    # L3 tidak boleh masuk strategi investasi
    closes_inv = [1000.0 + i * 0.5 for i in range(219)] + [1115.0]
    df_inv = _mk_df(closes_inv, highs=[c + 5.0 for c in closes_inv], lows=[c - 5.0 for c in closes_inv],
                    vols=[5e6] * 220)
    inv_out = screener.screen(
        [l1, l3_ok], {l1.key: df_inv, l3_ok.key: df_inv}, "investasi",
        fund_fetcher=lambda s, m: {"sektor": "Financial Services", "roe": 0.2, "per": 15.0, "der": 500.0},
    )
    assert [c.asset.symbol for c in inv_out] == ["BBCA"]

    # Rezim bear -> L3 ditolak total dari shortlist_multi
    bear_bench = _mk_df([2000.0 - i * 10.0 for i in range(80)])
    sh = screener.shortlist_multi([l1, l3_ok], {l1.key: df_strong, l3_ok.key: df_strong}, set(),
                                  benchmarks={"IDX": bear_bench})
    assert "L3OK" not in {c.asset.symbol for c in sh}
