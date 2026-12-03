import pandas as pd

from hedge.intel import rotation


def series(start, daily_pct, n=25):
    vals = [start]
    for _ in range(n - 1):
        vals.append(vals[-1] * (1 + daily_pct))
    return pd.Series(vals)


def test_rotation_ranks_by_relative_strength():
    closes = {"BENCH": series(100, 0.0), "A": series(100, 0.01), "B": series(100, -0.01), "C": series(100, 0.003)}
    rows = rotation.rank(closes, "BENCH", names={"A": "Teknologi", "B": "Energi", "C": "Keuangan"})
    assert [r.name for r in rows] == ["Teknologi", "Keuangan", "Energi"]
    assert rows[0].rel5 > 0 and rows[-1].rel20 < 0
    assert abs(rows[0].ret5 - ((1.01 ** 5) - 1) * 100) < 1e-6


def test_rotation_skips_short_series():
    closes = {"BENCH": series(100, 0.0), "A": series(100, 0.01, n=3)}
    assert rotation.rank(closes, "BENCH", names={"A": "x"}) == []


def test_crypto_narratives_from_history():
    hist = {"2026-11-29": {"ai": 100.0, "meme": 100.0}, "2026-12-04": {"ai": 120.0, "meme": 90.0}}
    rows = rotation.crypto_rank(hist, names={"ai": "AI", "meme": "Meme"}, today="2026-12-04")
    assert [r.name for r in rows] == ["AI", "Meme"]
    assert round(rows[0].ret5, 1) == 20.0


def test_idx_index_summary_parsed():
    data = {"data": [{"Date": "2026-12-03T00:00:00", "IndexCode": "COMPOSITE", "Close": 5413.1},
                     {"Date": "2026-12-03T00:00:00", "IndexCode": "IDXENERGY", "Close": 3000.0},
                     {"Date": "2026-12-03T00:00:00", "IndexCode": "LQ45", "Close": 563.1}]}
    day, closes = rotation.parse_index_summary(data)
    assert day == "2026-12-03" and closes == {"COMPOSITE": 5413.1, "IDXENERGY": 3000.0}
