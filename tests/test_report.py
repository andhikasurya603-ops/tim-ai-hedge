import httpx
import pytest

from hedge.models import Asset, Levels, Pick, Sizing
from hedge.notify import telegram
from hedge.notify.telegram import split_message
from hedge.report.format import fmt_price, fmt_rr, format_morning, format_pick


def pick(symbol="BBCA", market="IDX", tier="L1", thesis="Laba naik", venues=None):
    a = Asset(symbol=symbol, market=market, tier=tier, name="Bank", venues=venues or ["aplikasi sekuritas"])
    lv = Levels(entry_low=9400, entry_high=9500, sl=9000, tp1=9900, tp2=10700, rr=2.4, atr=200)
    return Pick(asset=a, style="swing", levels=lv, conviction=8, risk_pct=0.02, thesis=thesis, bull="Tren naik",
                bear="Valuasi mahal", sources=["Yahoo Finance (delay ±15 mnt)"])


def sizing(flag=None, lots=2, units=200):
    return Sizing(risk_pct=0.02, units=units, lots=lots, value=units * 9450, flag=flag)


def test_split_keeps_order_and_limit():
    lines = [f"baris {i} " + "x" * (i % 97) for i in range(400)]
    text = "\n".join(lines)
    assert len(text) > 10_000
    parts = split_message(text)
    assert all(len(p) <= 4096 for p in parts)
    assert "\n".join(parts) == text


def test_split_hard_cuts_long_line():
    text = "a" * 9000
    parts = split_message(text)
    assert [len(p) for p in parts] == [4096, 4096, 808]
    assert "".join(parts) == text


def test_empty_market_says_hari_ini_tidak_ada():
    text = format_morning("normal", {"IDX": [(pick(), sizing())], "US": [], "CRYPTO": []}, [], 10_000_000, True)
    assert text.count("hari ini tidak ada") == 2
    assert "BBCA" in text


def test_ai_down_message():
    text = format_morning("normal", {}, [], 10_000_000, False)
    assert "Analisis AI tidak tersedia hari ini, jadi tidak ada rekomendasi." in text


def test_idr_format():
    assert fmt_price(9500, "IDR") == "Rp9.500"
    assert fmt_price(1_234_567.0, "IDR") == "Rp1.234.567"
    assert fmt_price(12.34, "USD") == "US$12,34"
    assert fmt_price(0.0621, "IDR") == "Rp0,0621"
    assert fmt_rr(2.4) == "1:2,4"


def test_pick_lines_in_order():
    text = format_pick(pick(), sizing())
    order = ["BBCA", "Zona masuk", "TP1", "TP2", "SL", "1:2,4", "Keyakinan", "Porsi", "Tesis", "Bull", "Bear", "Sumber"]
    pos = [text.index(k) for k in order]
    assert pos == sorted(pos)
    assert "Rp9.400–Rp9.500" in text
    assert "2 lot" in text


def test_lot_flag_rendered():
    text = format_pick(pick(), sizing(flag="lot_melebihi_risiko", lots=0, units=0))
    assert "1 lot melebihi batas risiko" in text


def test_thesis_with_lt_amp_is_escaped():
    text = format_pick(pick(thesis="PER < 10 & DER > 1"), sizing())
    assert "PER &lt; 10 &amp; DER &gt; 1" in text
    assert "PER < 10" not in text


def test_morning_lists_failures_and_equity():
    text = format_morning("bertahan", {"IDX": [], "US": [], "CRYPTO": []}, ["Crypto: data gagal"], 10_500_000, True)
    assert "Crypto: data gagal" in text
    assert "Rp10.500.000" in text
    assert "bertahan" in text


def test_send_posts_each_chunk(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    sent = []

    def handler(req):
        import json
        sent.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    telegram.send("a\n" * 5000, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert len(sent) == 3
    assert all(s["chat_id"] == "42" and s["parse_mode"] == "HTML" for s in sent)


def test_send_raises_on_telegram_error(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"ok": False})))
    with pytest.raises(RuntimeError):
        telegram.send("halo", client=c)
