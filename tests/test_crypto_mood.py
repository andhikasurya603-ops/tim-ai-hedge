"""Suasana pasar crypto: Fear & Greed (alternative.me), funding BTC (Gate), pasokan stablecoin (DefiLlama)."""
from hedge.analysis import crypto_mood
from hedge.analysis.crypto_mood import CryptoMood
from hedge.report.format import format_crypto_mood

DAY = 86400


def _fake_get(fng=None, funding=None, stables=None):
    def get(url, params=None, **k):
        if "alternative.me" in url:
            if fng is None:
                raise RuntimeError("mati")
            return fng
        if "gateio" in url:
            if funding is None:
                raise RuntimeError("mati")
            return funding
        if "stablecoins.llama.fi" in url:
            if stables is None:
                raise RuntimeError("mati")
            return stables
        raise AssertionError(url)
    return get


def _stables(values):
    t0 = 1_796_000_000
    return [{"date": str(t0 + i * DAY), "totalCirculatingUSD": {"peggedUSD": v}} for i, v in enumerate(values)]


FNG = {"data": [{"value": "72", "value_classification": "Greed"}] +
       [{"value": "60", "value_classification": "Greed"}] * 6 +
       [{"value": "40", "value_classification": "Fear"}]}


def test_snapshot_reads_all_three(monkeypatch):
    stables = _stables([100e9] * 3 + [200e9] + [200e9] * 6 + [204e9])
    monkeypatch.setattr(crypto_mood.relay, "get_json",
                        _fake_get(FNG, [{"r": "0.0001", "t": 1}], stables))
    m = crypto_mood.snapshot()
    assert (m.fng, m.fng_label, m.fng_week_ago) == (72, "serakah", 40)
    assert m.funding_pct == 0.01  # 0,0001 per 8 jam = 0,01%
    assert m.stable_usd == 204e9
    assert round(m.stable_chg_7d_pct, 2) == 2.0  # dibanding 7 hari sebelumnya (200e9)
    assert m.failures == []


def test_snapshot_fails_soft_per_source(monkeypatch):
    monkeypatch.setattr(crypto_mood.relay, "get_json", _fake_get(fng=FNG))
    m = crypto_mood.snapshot()
    assert m.fng == 72
    assert m.funding_pct is None and m.stable_usd is None
    assert m.failures == ["Funding rate BTC (Gate)", "Pasokan stablecoin (DefiLlama)"]


def test_as_dict_for_ai_has_no_none_noise():
    m = CryptoMood(fng=72, fng_label="serakah", fng_week_ago=40, funding_pct=None,
                   stable_usd=None, stable_chg_7d_pct=None)
    assert crypto_mood.as_dict(m) == {"fear_greed": 72, "fear_greed_label": "serakah",
                                      "fear_greed_7h_lalu": 40}
    assert crypto_mood.as_dict(None) is None


def test_format_with_attribution_and_indonesian_numbers():
    m = CryptoMood(fng=72, fng_label="serakah", fng_week_ago=40, funding_pct=0.0123,
                   stable_usd=204.5e9, stable_chg_7d_pct=1.234)
    text = "\n".join(format_crypto_mood(m))
    assert "Fear &amp; Greed: 72 (serakah), seminggu lalu 40" in text
    assert "alternative.me" in text
    assert "+0,0123% per 8 jam" in text
    assert "US$204,5 M" in text and "+1,2% dalam 7 hari" in text


def test_format_flags_hot_and_negative_funding():
    hot = CryptoMood(fng=None, fng_label=None, fng_week_ago=None, funding_pct=0.05,
                     stable_usd=None, stable_chg_7d_pct=None)
    assert "terlalu panas" in "\n".join(format_crypto_mood(hot))
    neg = CryptoMood(fng=None, fng_label=None, fng_week_ago=None, funding_pct=-0.01,
                     stable_usd=None, stable_chg_7d_pct=None)
    assert "short" in "\n".join(format_crypto_mood(neg))


def test_format_empty_when_nothing():
    assert format_crypto_mood(None) == []
    empty = CryptoMood(fng=None, fng_label=None, fng_week_ago=None, funding_pct=None,
                       stable_usd=None, stable_chg_7d_pct=None)
    assert format_crypto_mood(empty) == []


def test_morning_report_has_mood_section():
    from hedge.report.format import format_morning

    m = CryptoMood(fng=20, fng_label="sangat takut", fng_week_ago=None, funding_pct=None,
                   stable_usd=None, stable_chg_7d_pct=None)
    text = format_morning("normal", {}, [], 10_000_000, True, crypto_mood=m)
    assert "<b>🌡️ Suasana pasar crypto</b>" in text
    assert "Fear &amp; Greed: 20 (sangat takut)" in text
    assert "🌡️" not in format_morning("normal", {}, [], 10_000_000, True)
