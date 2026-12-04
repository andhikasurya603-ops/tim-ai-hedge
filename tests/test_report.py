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


def test_morning_listing_micin_and_whale_sections():
    from hedge.report.format import format_listing_micin, format_whale

    lst = format_listing_micin(
        [{"symbol": "NEWC", "exchanges": ["Tokocrypto", "Pintu"], "status": "aktif", "source_url": "https://x/n"},
         {"symbol": "BADC", "exchanges": ["Triv"], "status": "diumumkan", "source_url": None},
         {"symbol": "UNKC", "exchanges": ["FLOQ"], "status": "aktif", "source_url": None}],
        {"NEWC": {"ok": True, "reasons": []}, "BADC": {"ok": False, "reasons": ["token honeypot"]}},
        ["PEPE"])
    text = "\n".join(lst)
    assert "NEWC" in text and "Tokocrypto, Pintu" in text and "lolos cek kesehatan" in text
    assert "BADC" in text and "tidak lolos" in text and "token honeypot" in text
    assert "UNKC" in text and "belum dicek" in text
    assert "Micin terpilih: PEPE" in text
    assert format_listing_micin([], {}, []) == []

    wh = format_whale([{"title": "NEWC: akumulasi berulang", "url": "https://etherscan.io/a", "strength": 0.9}],
                      buys=[("BBCA", 4.5e11)], sells=[("TLKM", -1.2e11)], day="2026-12-03")
    wtext = "\n".join(wh)
    assert "akumulasi berulang" in wtext and "etherscan.io" in wtext
    assert "BBCA +Rp450 M" in wtext and "TLKM −Rp120 M" in wtext and "3 Des" in wtext
    assert format_whale([], buys=[], sells=[], day=None) == []

    full = format_morning("normal", {"IDX": [], "US": [], "CRYPTO": []}, [], 10_000_000, True,
                          listings=lst, whale=wh)
    assert full.index("Listing &amp; Micin") < full.index("Whale") < full.index("Portofolio simulasi")


def test_send_reply_markup_on_last_chunk_only(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    sent = []

    def handler(req):
        import json
        sent.append(json.loads(req.content))
        return httpx.Response(200, json={"ok": True})

    kb = {"inline_keyboard": [[{"text": "Setuju", "callback_data": "rp:x:ok"}]]}
    telegram.send("a\n" * 5000, client=httpx.Client(transport=httpx.MockTransport(handler)), reply_markup=kb)
    assert [("reply_markup" in s) for s in sent] == [False, False, True]
    assert sent[-1]["reply_markup"] == kb


def test_send_photo_multipart(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    seen = {}

    def handler(req):
        seen["url"] = str(req.url)
        seen["body"] = req.content
        return httpx.Response(200, json={"ok": True})

    telegram.send_photo(b"\x89PNGdata", "Kurva <b>12</b> minggu",
                        client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert seen["url"].endswith("/sendPhoto")
    assert b"\x89PNGdata" in seen["body"] and b"Kurva <b>12</b> minggu" in seen["body"] and b"42" in seen["body"]


def test_send_photo_raises_on_error(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "T")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    c = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(400, json={"ok": False})))
    with pytest.raises(RuntimeError):
        telegram.send_photo(b"x", "c", client=c)


def test_min_rr_text_follows_rules():
    from hedge.report.format import min_rr_text
    from hedge.rules import Rules, default_params

    assert min_rr_text(Rules(1, default_params())) == "1:2, micin 1:3"
    assert min_rr_text(Rules(2, {**default_params(), "MIN_RR": {"default": 2.5, "MICIN": 3.0}})) == "1:2,5, micin 1:3"
