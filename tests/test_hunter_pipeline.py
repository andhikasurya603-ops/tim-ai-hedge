"""Tes TDD untuk pipeline auto-alert IDX Hunter (dedup harian, tombol Telegram, snapshot, jam bursa)."""
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from hedge.models import Asset
from hedge.pipeline import hunter


def _mk_df(closes, *, opens=None, highs=None, lows=None, vols=None, start="2025-06-01"):
    n = len(closes)
    c = np.array(closes, dtype=float)
    o = np.array(opens, dtype=float) if opens is not None else np.concatenate([[c[0]], c[:-1]])
    h = np.array(highs, dtype=float) if highs is not None else np.maximum(o, c) * 1.01
    l = np.array(lows, dtype=float) if lows is not None else np.minimum(o, c) * 0.99
    v = np.array(vols, dtype=float) if vols is not None else np.full(n, 4e6)
    idx = pd.bdate_range(start, periods=n)
    return pd.DataFrame({"open": o, "high": h, "low": l, "close": c, "volume": v}, index=idx)


def test_run_hunter_sends_alert_once_per_day_and_saves_snapshot(monkeypatch):
    base = [1000.0 + i * 2.0 for i in range(60)]
    closes = base + [1140.0, 1210.0, 1320.0, 1610.0]
    opens = [base[0]] + closes[:-1]
    highs = [c + 5.0 for c in base] + [1145.0, 1215.0, 1325.0, 1620.0]
    lows = [c - 5.0 for c in base] + [1110.0, 1140.0, 1210.0, 1320.0]
    vols = [2e6] * 60 + [3e6, 4e6, 4.5e6, 9e6]
    df = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols)
    asset = Asset("BREN", "IDX", "L1", "Barito Renewables")

    settings: dict = {}
    sent: list[tuple[str, dict | None]] = []

    monkeypatch.setattr(hunter.db, "load_assets", lambda m: [asset] if m == "IDX" else [])
    monkeypatch.setattr(hunter.db, "get_setting", lambda k: settings.get(k))
    monkeypatch.setattr(hunter.db, "set_setting", lambda k, v: settings.__setitem__(k, v))
    monkeypatch.setattr(hunter.prices, "fetch_many", lambda assets, days=260: ({asset.key: df}, []))
    monkeypatch.setattr(hunter.prices, "fetch_idx_benchmark", lambda days=260: None)
    monkeypatch.setattr(hunter.fundamentals, "metrics", lambda sym, mkt: {})
    monkeypatch.setattr(hunter, "_collect_foreign_stats", lambda now, save: {})
    monkeypatch.setattr(hunter.telegram, "send", lambda text, **kw: sent.append((text, kw.get("reply_markup"))))

    # Senin 10.00 WIB = 03.00 UTC
    now = datetime(2026, 12, 7, 3, 0, tzinfo=timezone.utc)
    res1 = hunter.run_hunter(now=now, dry_run=False, force=False)
    assert len(res1["hits"]) >= 1
    assert len(sent) >= 1
    assert "BREN" in sent[0][0]
    assert sent[0][1] is not None  # punya tombol Cek & Berita
    assert "hunter_snapshot" in settings
    assert len(settings["hunter_snapshot"]["hits"]) >= 1

    # Jalan kedua di hari yang sama -> tidak spam Telegram lagi untuk (hunter_id, BREN) yang sama
    sent.clear()
    res2 = hunter.run_hunter(now=now, dry_run=False, force=False)
    assert len(res2["hits"]) >= 1
    assert res2["alerts_sent"] == 0
    assert sent == []


def test_idx_market_hours_gate():
    # Senin 10.00 WIB -> buka
    assert hunter.is_idx_window(datetime(2026, 12, 7, 3, 0, tzinfo=timezone.utc)) is True
    # Senin 18.00 WIB -> tutup
    assert hunter.is_idx_window(datetime(2026, 12, 7, 11, 0, tzinfo=timezone.utc)) is False
    # Minggu 10.00 WIB -> tutup
    assert hunter.is_idx_window(datetime(2026, 12, 6, 3, 0, tzinfo=timezone.utc)) is False


def test_run_hunter_skips_outside_idx_hours_and_auto_promotes_high_score_when_open(monkeypatch):
    # Di luar jam bursa IDX tanpa --force -> dilewati agar hanya jalan saat jam bursa IDX
    closed_now = datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc)  # Minggu 22.00 WIB
    res_closed = hunter.run_hunter(now=closed_now, dry_run=True, force=False)
    assert res_closed["skipped"] is True

    # Saham breakout kuat dengan skor >= 0.80 saat jam bursa IDX buka -> langsung alert & auto-promosi ke Rekomendasi
    base = [1000.0 + i * 2.0 for i in range(90)]
    closes = base + [1230.0]
    opens = [base[0]] + closes[:-1]
    highs = [c + 6.0 for c in base] + [1235.0]
    lows = [c - 6.0 for c in base] + [1185.0]
    vols = [3e6] * 90 + [7.5e6]
    df = _mk_df(closes, opens=opens, highs=highs, lows=lows, vols=vols)
    bench = _mk_df([1000.0 + i * 0.2 for i in range(91)])
    asset = Asset("ANTM", "IDX", "L1", "Aneka Tambang")

    settings: dict = {"capital": 50_000_000}
    sent: list[tuple[str, dict | None]] = []
    inserted_recs: list[dict] = []

    monkeypatch.setattr(hunter.db, "load_assets", lambda m: [asset] if m == "IDX" else [])
    monkeypatch.setattr(hunter.db, "get_setting", lambda k: settings.get(k))
    monkeypatch.setattr(hunter.db, "set_setting", lambda k, v: settings.__setitem__(k, v))
    monkeypatch.setattr(hunter.db, "open_keys", lambda: set())
    monkeypatch.setattr(hunter.db, "user_position_keys", lambda: set())
    monkeypatch.setattr(hunter.db, "user_positions", lambda: [])

    def fake_insert(pick, sizing, *, fx_at_entry, expires_at, price_source, origin="morning"):
        inserted_recs.append({"symbol": pick.asset.symbol, "origin": origin, "conviction": pick.conviction,
                              "rr": pick.levels.rr, "price_source": price_source})
        return "rec-hunter-1"

    monkeypatch.setattr(hunter.db, "insert_recommendation", fake_insert)
    monkeypatch.setattr(hunter.prices, "fetch_many", lambda assets, days=260: ({asset.key: df}, []))
    monkeypatch.setattr(hunter.prices, "fetch_idx_benchmark", lambda days=260: bench)
    monkeypatch.setattr(hunter.fundamentals, "metrics", lambda sym, mkt: {})
    monkeypatch.setattr(hunter, "_collect_foreign_stats", lambda now, save: {
        "ANTM": {"net_1d": 25e9, "net_5d": 40e9, "net_20d": 60e9, "streak": 3},
    })
    monkeypatch.setattr(hunter.telegram, "send", lambda text, **kw: sent.append((text, kw.get("reply_markup"))))

    # Senin 10.30 WIB = 03.30 UTC (jam bursa IDX buka)
    now = datetime(2026, 12, 7, 3, 30, tzinfo=timezone.utc)
    res = hunter.run_hunter(now=now, dry_run=False, force=False)
    assert res["skipped"] is False
    assert res["market_open"] is True
    assert len(inserted_recs) == 1
    assert inserted_recs[0]["symbol"] == "ANTM"
    assert inserted_recs[0]["origin"] == "screen"
    assert any("Rekomendasi Otomatis" in msg for msg, _ in sent)

