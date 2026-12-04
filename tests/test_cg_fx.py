"""Kunci Demo CoinGecko opsional dan kurs USD/IDR cadangan."""
from pathlib import Path

import pandas as pd
import pytest

from hedge.data import coingecko, prices

ROOT = Path(__file__).resolve().parents[1]


def test_headers_only_with_key(monkeypatch):
    monkeypatch.delenv("COINGECKO_API_KEY", raising=False)
    assert coingecko.headers() == {}
    monkeypatch.setenv("COINGECKO_API_KEY", "CG-abc")
    assert coingecko.headers() == {"x-cg-demo-api-key": "CG-abc"}


def test_all_coingecko_calls_go_through_helper():
    """Semua panggilan CoinGecko memakai coingecko.BASE + headers() supaya kunci Demo berlaku di mana-mana."""
    offenders = [str(p.relative_to(ROOT)) for p in (ROOT / "hedge").rglob("*.py")
                 if p.name != "coingecko.py" and "api.coingecko.com" in p.read_text(encoding="utf-8")]
    assert offenders == []


def test_workflows_pass_coingecko_key():
    for name in ("morning", "intel", "onchain", "listing", "cek", "weekly", "evening"):
        text = (ROOT / ".github" / "workflows" / f"{name}.yml").read_text(encoding="utf-8")
        assert "COINGECKO_API_KEY: ${{ secrets.COINGECKO_API_KEY }}" in text, name


def test_usd_idr_falls_back_to_spot_when_yahoo_fails(monkeypatch):
    def boom(days):
        raise RuntimeError("kurs USD/IDR (IDR=X) kosong")

    monkeypatch.setattr(prices, "_usd_idr_series", boom)
    monkeypatch.setattr(prices, "_usd_idr_spot", lambda: 18400.0)
    assert prices._usd_idr_last() == 18400.0


def test_usd_idr_spot_tries_sources_in_order(monkeypatch):
    seen = []

    def fake(url, params=None, **k):
        seen.append(url)
        if "er-api" in url:
            raise RuntimeError("mati")
        return {"rates": {"IDR": 18405}}

    monkeypatch.setattr(prices.relay, "get_json", fake)
    assert prices._usd_idr_spot() == 18405.0
    assert ["er-api" in u for u in seen] == [True, False]


def test_macro_fx_falls_back(monkeypatch):
    from hedge.analysis import macro

    monkeypatch.setattr(macro, "_changes", lambda t: None)
    monkeypatch.setattr(macro, "_btc_dominance", lambda: None)
    monkeypatch.setattr(macro.prices, "_usd_idr_spot", lambda: 18400.0)
    assert macro.snapshot()["fx_to_idr"] == 18400.0


def test_modules_using_helper_import_it():
    """Uji asap 4 Desember: rotation.py memakai coingecko.BASE tanpa import (NameError)."""
    import re

    pat = re.compile(r"^from hedge\.data import .*\bcoingecko\b", re.M)
    missing = [str(p.relative_to(ROOT)) for p in (ROOT / "hedge").rglob("*.py")
               if "coingecko.BASE" in (t := p.read_text(encoding="utf-8")) and not pat.search(t)]
    assert missing == []
