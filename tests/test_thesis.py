from datetime import datetime, timezone

import pytest

from hedge.agents import thesis as th

NOW = datetime(2026, 12, 4, 3, tzinfo=timezone.utc)


class FakeDb:
    def __init__(self):
        self.theses = {}
        self.history = []
        self.saved = []
        self.cats = []
        self.intel = []
        self.recs = []
        self.positions = []
        self.settings = {}

    def get_setting(self, k):
        return self.settings.get(k)

    def set_setting(self, k, v):
        self.settings[k] = v

    def user_positions(self):
        return self.positions

    def get_thesis(self, m, s):
        return self.theses.get((m, s))

    def save_thesis(self, m, s, body, invalidation, reason, sources):
        cur = self.theses.get((m, s))
        v = cur["version"] + 1 if cur else 1
        self.theses[(m, s)] = {"market": m, "symbol": s, "version": v, "body": body, "invalidation": invalidation}
        self.saved.append((m, s, body, invalidation, reason, sources))
        return v

    def open_keys(self):
        return {(r["market"], r["symbol"]) for r in self.recs}

    def user_position_keys(self):
        return {(p["market"], p["symbol"]) for p in self.positions}

    def open_recommendations(self):
        return self.recs

    def catalysts_between(self, d1, d2, keys=None):
        return [c for c in self.cats if keys is None or (c["market"], c["symbol"]) in keys]

    def intel_for(self, m, s, days=7):
        return self.intel

    def thesis_triggered(self, m, s, version, reason):
        return any(h[:4] == (m, s, version, reason) for h in self.history)

    def log_thesis_trigger(self, m, s, version, body, reason, detail):
        self.history.append((m, s, version, reason, detail))


@pytest.fixture
def fdb(monkeypatch):
    d = FakeDb()
    monkeypatch.setattr(th, "db", d)
    return d


def ai_thesis(**over):
    base = {"story": "Bank besar dengan pertumbuhan kredit stabil.", "catalysts": ["Dividen interim"],
            "risks": ["NIM menyempit"],
            "invalidation": [{"kind": "harga_tutup_di_bawah", "description": "Tutup di bawah SL",
                              "params": {"level_from": "sl"}},
                             {"kind": "lainnya", "description": "Manajemen berganti mendadak", "params": {}}],
            "sources": ["https://halusinasi.example.com/x", "https://idx.co.id/a"]}
    base.update(over)
    return base


def test_thesis_saved_with_version_and_sources(fdb, monkeypatch):
    from hedge.agents import budget

    jobs = []

    def fake_ask(system, user, schema, client=None):
        jobs.append(budget.current_job())
        return schema(**ai_thesis())

    monkeypatch.setattr(th, "ask_json", fake_ask)
    inputs = th.ThesisInputs(tech={"kualitas": 7}, intel=[{"judul": "Dividen", "url": "https://idx.co.id/a",
                                                           "label": "fakta_resmi"}],
                             catalysts=[{"tanggal": "2026-12-10", "jenis": "dividen", "url": "https://idx.co.id/c"}])
    t = th.update_thesis("IDX", "BBCA", inputs, job="cek")
    assert jobs == ["cek"]
    assert t.sources == ["https://idx.co.id/a", "https://idx.co.id/c"]  # sumber karangan AI dibuang
    m, s, body, inv, reason, sources = fdb.saved[0]
    assert (m, s) == ("IDX", "BBCA") and body["story"].startswith("Bank besar")
    assert inv[0] == {"kind": "harga_tutup_di_bawah", "description": "Tutup di bawah SL", "params": {"level_from": "sl"}}
    assert sources == t.sources and reason
    th.update_thesis("IDX", "BBCA", inputs, job="cek", reason="intel baru")
    assert fdb.theses[("IDX", "BBCA")]["version"] == 2
    assert fdb.saved[1][4] == "intel baru"


def test_ai_cannot_set_price_levels():
    banned = ("price", "harga", "entry", "tp1", "tp2", "stop", "target")
    for model in (th.Thesis, th.Rule, th.RuleParams):
        for name in model.model_fields:
            assert not any(b in name.lower() for b in banned), (model.__name__, name)
    r = th.Rule(kind="harga_tutup_di_bawah", description="x", params={"price": 9000, "sl": 8000, "level_from": "sl"})
    assert r.params.model_dump(exclude_none=True) == {"level_from": "sl"}
    with pytest.raises(ValueError):
        th.Rule(kind="harga_tutup_di_bawah", description="x", params={"level_from": "9000"})


def thesis_row(rules, version=2):
    return {"market": "CRYPTO", "symbol": "APT", "version": version, "body": {"story": "x"}, "invalidation": rules}


def test_unlock_rule_triggers_once(fdb):
    fdb.recs = [{"market": "CRYPTO", "symbol": "APT", "tier": "ALT", "sl": 5.0, "entry_low": 6, "entry_high": 6.2}]
    fdb.theses[("CRYPTO", "APT")] = thesis_row([{"kind": "unlock_besar", "description": "Unlock > 2% suplai",
                                                "params": {"pct_circ_min": 2}}])
    fdb.cats = [{"date": "2026-12-11", "market": "CRYPTO", "symbol": "APT", "kind": "unlock",
                 "data": {"amount": 11_000_000, "pct_circ": 5.1}}]
    sent = []
    trig = th.check_invalidations(NOW, send=sent.append)
    assert [(t.symbol, t.kind) for t in trig] == [("APT", "unlock_besar")]
    assert len(sent) == 1 and "APT" in sent[0] and "gugur" in sent[0].lower()
    assert th.check_invalidations(NOW, send=sent.append) == []
    assert len(sent) == 1
    assert fdb.history[0][3] == "gugur:unlock_besar"


def test_unlock_unknown_pct_not_triggered(fdb):
    fdb.recs = [{"market": "CRYPTO", "symbol": "APT", "tier": "ALT", "sl": 5.0}]
    fdb.theses[("CRYPTO", "APT")] = thesis_row([{"kind": "unlock_besar", "description": "u", "params": {}}])
    fdb.cats = [{"date": "2026-12-11", "market": "CRYPTO", "symbol": "APT", "kind": "unlock",
                 "data": {"amount": 1, "pct_circ": None}}]
    assert th.check_invalidations(NOW, send=lambda t: None) == []


def test_lainnya_rule_not_evaluated(fdb, monkeypatch):
    fdb.recs = [{"market": "CRYPTO", "symbol": "APT", "tier": "ALT", "sl": 5.0}]
    fdb.theses[("CRYPTO", "APT")] = thesis_row([{"kind": "lainnya", "description": "Tim pergi", "params": {}}])
    called = []
    monkeypatch.setitem(th.EVALUATORS, "lainnya", lambda *a: called.append(1) or (True, "x"))
    assert th.check_invalidations(NOW, send=lambda t: None) == []
    assert called == []


def test_close_below_uses_recommendation_level(fdb, monkeypatch):
    from tests.conftest import make_df

    fdb.recs = [{"market": "IDX", "symbol": "BBCA", "tier": "L1", "sl": 9000.0, "entry_low": 9400}]
    fdb.theses[("IDX", "BBCA")] = {"market": "IDX", "symbol": "BBCA", "version": 1, "body": {},
                                   "invalidation": [{"kind": "harga_tutup_di_bawah", "description": "d",
                                                     "params": {"level_from": "sl"}}]}
    monkeypatch.setattr(th.prices, "fetch_daily", lambda asset, days=30: make_df([9100.0] * 20 + [8950.0]))
    trig = th.check_invalidations(NOW, send=lambda t: None)
    assert [t.kind for t in trig] == ["harga_tutup_di_bawah"]
    fdb.history.clear()
    monkeypatch.setattr(th.prices, "fetch_daily", lambda asset, days=30: make_df([9100.0] * 21))
    assert th.check_invalidations(NOW, send=lambda t: None) == []


def test_negative_official_intel_triggers(fdb):
    from hedge.intel.normalize import IntelItem

    fdb.recs = [{"market": "IDX", "symbol": "BBCA", "tier": "L1", "sl": 9000.0}]
    fdb.theses[("IDX", "BBCA")] = {"market": "IDX", "symbol": "BBCA", "version": 1, "body": {},
                                   "invalidation": [{"kind": "intel_negatif_resmi", "description": "d", "params": {}}]}
    fdb.intel = [IntelItem(kind="fakta_resmi", source="bei", source_url="https://idx.co.id/z", title="Suspensi",
                           importance="tinggi", direction="negatif")]
    trig = th.check_invalidations(NOW, send=lambda t: None)
    assert [t.kind for t in trig] == ["intel_negatif_resmi"] and "idx.co.id/z" in trig[0].detail


def _real_fetch(frames):
    """Meniru prices.fetch_daily: < 60 baris → None (MIN_ROWS)."""
    def fetch(asset, days=400):
        df = frames(asset)
        return None if df is None or min(days, len(df)) < 60 else df.tail(days)
    return fetch


def test_close_below_requests_enough_history(fdb, monkeypatch):
    from tests.conftest import make_df

    fdb.recs = [{"market": "IDX", "symbol": "BBCA", "tier": "L1", "sl": 9000.0}]
    fdb.theses[("IDX", "BBCA")] = {"market": "IDX", "symbol": "BBCA", "version": 1, "body": {},
                                   "invalidation": [{"kind": "harga_tutup_di_bawah", "description": "d",
                                                     "params": {"level_from": "sl"}}]}
    monkeypatch.setattr(th.prices, "fetch_daily", _real_fetch(lambda a: make_df([9100.0] * 99 + [8950.0],
                                                                                 start="2026-08-26")))
    assert [t.kind for t in th.check_invalidations(NOW, send=lambda t: None)] == ["harga_tutup_di_bawah"]


def test_close_below_ignores_unfinished_today_candle(fdb, monkeypatch):
    from tests.conftest import make_df

    fdb.recs = [{"market": "CRYPTO", "symbol": "APT", "tier": "ALT", "sl": 5.0}]
    fdb.theses[("CRYPTO", "APT")] = thesis_row([{"kind": "harga_tutup_di_bawah", "description": "d",
                                                "params": {"level_from": "sl"}}])
    # candle terakhir = hari ini (UTC, belum tutup) di bawah SL; candle kemarin masih di atas SL
    df = make_df([6.0] * 99 + [4.5], start="2026-08-27")
    assert df.index[-1].date() == NOW.date()
    monkeypatch.setattr(th.prices, "fetch_daily", _real_fetch(lambda a: df))
    assert th.check_invalidations(NOW, send=lambda t: None) == []


def test_close_below_for_user_position_without_recommendation(fdb, monkeypatch):
    from tests.conftest import make_df

    fdb.positions = [{"market": "IDX", "symbol": "TLKM", "tier": "L1", "stop_current": 3000.0, "entry_price": 3200.0}]
    fdb.theses[("IDX", "TLKM")] = {"market": "IDX", "symbol": "TLKM", "version": 1, "body": {},
                                   "invalidation": [{"kind": "harga_tutup_di_bawah", "description": "d",
                                                     "params": {"level_from": "sl"}}]}
    monkeypatch.setattr(th.prices, "fetch_daily", _real_fetch(lambda a: make_df([3100.0] * 99 + [2950.0],
                                                                                 start="2026-08-26")))
    assert [t.symbol for t in th.check_invalidations(NOW, send=lambda t: None)] == ["TLKM"]


def _unlock_setup(fdb, pct=5.1):
    fdb.recs = [{"market": "CRYPTO", "symbol": "APT", "tier": "ALT", "sl": 5.0}]
    fdb.theses[("CRYPTO", "APT")] = thesis_row([{"kind": "unlock_besar", "description": "Unlock > 2% suplai",
                                                "params": {"pct_circ_min": 2}}])
    fdb.cats = [{"date": "2026-12-11", "market": "CRYPTO", "symbol": "APT", "kind": "unlock",
                 "data": {"amount": 11_000_000, "pct_circ": pct}}]


def test_rule_not_realerted_after_thesis_rewrite(fdb):
    _unlock_setup(fdb)
    sent = []
    th.check_invalidations(NOW, send=sent.append)
    fdb.theses[("CRYPTO", "APT")]["version"] += 1  # tesis ditulis ulang, syarat sama
    th.check_invalidations(NOW, send=sent.append)
    assert len(sent) == 1


def test_rule_rearms_after_condition_clears(fdb):
    _unlock_setup(fdb)
    sent = []
    th.check_invalidations(NOW, send=sent.append)
    fdb.cats = []
    th.check_invalidations(NOW, send=sent.append)
    _unlock_setup(fdb)
    th.check_invalidations(NOW, send=sent.append)
    assert len(sent) == 2


def test_rule_alert_retried_when_send_fails(fdb):
    _unlock_setup(fdb)

    def down(text):
        raise RuntimeError("Telegram mati")

    th.check_invalidations(NOW, send=down)
    sent = []
    th.check_invalidations(NOW, send=sent.append)
    assert len(sent) == 1
