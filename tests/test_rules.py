import json
import os
import re
from pathlib import Path

import pytest

from hedge import config, rules
from hedge.risk.levels import compute_levels

MIGRATION = Path(__file__).resolve().parents[1] / "supabase" / "migrations" / "0006_learning.sql"


def _seed_params() -> dict:
    sql = MIGRATION.read_text(encoding="utf-8")
    m = re.search(r"insert into rules \(version, params, created_by, note\)\s+values \(1, '(\{.*?\})'::jsonb", sql, re.S)
    assert m, "baris versi 1 tidak ditemukan di 0006_learning.sql"
    return json.loads(m.group(1))


def test_v1_equals_config_defaults():
    assert _seed_params() == rules.default_params()
    r = rules.load_rules(1)
    assert r.version == 1
    assert r.sl_atr_mult == config.SL_ATR_MULT
    assert {t: r.min_rr(t) for t in config.MIN_RR} == config.MIN_RR
    assert r.health["top10_max"] == config.HEALTH["top10_max"]
    assert r.health["volume_24h_min_idr"] == config.HEALTH["volume_24h_min_idr"]
    assert r.anomaly == config.ANOMALY
    assert r.scanner_weights == config.SCANNER_WEIGHTS
    assert r.credibility_weights == config.CREDIBILITY_WEIGHTS
    assert r.risk_pct == config.RISK_PCT


def test_tunable_bounds_enforced():
    base = rules.default_params()
    # amandemen: batas bawah MIN_RR mengikuti spec §11
    assert rules.TUNABLE["MIN_RR.default"][0] == 2.0 and rules.TUNABLE["MIN_RR.MICIN"][0] == 3.0
    for bad in ({"MIN_RR.default": 1.8}, {"MIN_RR.MICIN": 2.5}, {"SL_ATR_MULT.swing": 3.5},
                {"SL_ATR_MULT.harian": 0.4}, {"HEALTH.top10_max": 0.8}, {"ANOMALY.repeat_buys": 7},
                {"ANOMALY.repeat_buys": 3.5}, {"SCANNER_WEIGHTS.trend": 1.2}, {"HEALTH.unlock_30d_max": 0.1},
                {"EXPIRY.swing": 5}):
        with pytest.raises(ValueError):
            rules.apply_diff(base, bad)
    out = rules.apply_diff(base, {"SL_ATR_MULT.swing": 2.0, "HEALTH.top10_max": 0.6, "ANOMALY.repeat_buys": 4})
    assert out["SL_ATR_MULT"]["swing"] == 2.0 and out["HEALTH"]["top10_max"] == 0.6
    assert out["ANOMALY"]["repeat_buys"] == 4 and isinstance(out["ANOMALY"]["repeat_buys"], int)
    assert base["SL_ATR_MULT"]["swing"] == 1.5  # params lama tidak berubah
    # bobot pemindai dinormalkan; bobot kredibilitas berjumlah 1
    w = rules.apply_diff(base, {"SCANNER_WEIGHTS.trend": 1.0})["SCANNER_WEIGHTS"]
    assert sum(w.values()) == pytest.approx(1.0) and w["trend"] == pytest.approx(1.0 / 1.75)
    c = rules.apply_diff(base, {"CREDIBILITY_WEIGHTS.source_rep": 0.5})["CREDIBILITY_WEIGHTS"]
    assert sum(c.values()) == pytest.approx(1.0)
    # params yang tersimpan dengan nilai di luar batas ditolak saat dimuat
    broken = json.loads(json.dumps(base))
    broken["MIN_RR"]["default"] = 1.0
    assert rules.validate_params(broken)
    with pytest.raises(ValueError):
        rules.Rules.from_row({"version": 9, "params": broken})


def test_risk_pct_not_tunable():
    assert not any(k.startswith("RISK_PCT") for k in rules.TUNABLE)
    with pytest.raises(ValueError):
        rules.apply_diff(rules.default_params(), {"RISK_PCT.L1": 0.05})
    params = {**rules.default_params(), "RISK_PCT": {"L1": 0.1}}
    assert rules.Rules(version=5, params=params).risk_pct == config.RISK_PCT


def test_open_rec_uses_its_own_version(monkeypatch, mkdf):
    v2 = rules.apply_diff(rules.default_params(), {"SL_ATR_MULT.swing": 2.0})
    rows = {1: {"version": 1, "params": rules.default_params()}, 2: {"version": 2, "params": v2}}
    monkeypatch.setattr(rules, "_fetch", lambda version: rows[max(rows) if version is None else version])
    rules.clear_cache()
    latest, own = rules.load_rules(), rules.load_rules(1)
    assert latest.version == 2 and own.version == 1
    assert own.sl_atr_mult["swing"] == 1.5 and latest.sl_atr_mult["swing"] == 2.0
    df = mkdf([100 + i for i in range(80)])
    a = compute_levels(df, "US", "L1", "swing", rules=own)
    b = compute_levels(df, "US", "L1", "swing", rules=latest)
    assert a is not None and b is not None and b.sl < a.sl
    assert compute_levels(df, "US", "L1", "swing") == b  # tanpa rules = versi terbaru
    with pytest.raises(LookupError):
        monkeypatch.setattr(rules, "_fetch", lambda version: None)
        rules.clear_cache()
        rules.load_rules(3)


@pytest.mark.skipif(not os.environ.get("SUPABASE_URL"), reason="SUPABASE_URL tidak di-set")
def test_open_rec_keeps_version_in_db(monkeypatch):
    """Rekomendasi menyimpan rule_version; versi baru tidak mengubah rekomendasi yang masih terbuka."""
    from datetime import datetime, timedelta, timezone

    import psycopg

    from hedge.store import db as store
    from tests.test_db import DB_URL, make_pick, make_sizing

    monkeypatch.setattr(rules, "_fetch", rules._fetch_db)
    rules.clear_cache()
    with psycopg.connect(DB_URL, autocommit=True) as conn:
        conn.execute("truncate events, positions, recommendations restart identity cascade")
        conn.execute("delete from rules where version > 1")
        assert rules.load_rules().params == rules.default_params()
        rec_id = store.insert_recommendation(make_pick(), make_sizing(), fx_at_entry=1,
                                             expires_at=datetime.now(timezone.utc) + timedelta(days=14),
                                             price_source="Yahoo Finance")
        v2 = rules.apply_diff(rules.default_params(), {"SL_ATR_MULT.swing": 2.0})
        conn.execute("insert into rules (version, params, created_by, note) values (2, %s, 'andhika', 'tes')",
                     (json.dumps(v2),))
        try:
            rules.clear_cache()
            row = store.client().table("recommendations").select("rule_version,trail_mult").eq("id", rec_id) \
                .execute().data[0]
            assert row["rule_version"] == 1 and row["trail_mult"] == 1.5
            assert rules.load_rules().version == 2
            assert rules.load_rules(row["rule_version"]).sl_atr_mult["swing"] == 1.5
        finally:
            conn.execute("truncate events, positions, recommendations restart identity cascade")
            conn.execute("delete from rules where version > 1")
            rules.clear_cache()
