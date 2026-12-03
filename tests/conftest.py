import numpy as np
import pandas as pd
import pytest


def make_df(closes, highs=None, lows=None, opens=None, volumes=None, start="2026-01-01"):
    closes = list(map(float, closes))
    n = len(closes)
    highs = list(map(float, highs)) if highs is not None else [c + 1 for c in closes]
    lows = list(map(float, lows)) if lows is not None else [c - 1 for c in closes]
    opens = list(map(float, opens)) if opens is not None else closes
    volumes = list(map(float, volumes)) if volumes is not None else [1000.0] * n
    idx = pd.date_range(start, periods=n, freq="D")
    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": volumes}, index=idx)


@pytest.fixture
def mkdf():
    return make_df
