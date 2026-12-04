"""Auditor mingguan: usulan aturan dari AI, divalidasi TUNABLE, hanya yang lolos backtest dikirim."""
from datetime import datetime, timezone

import pytest

from hedge import rules
from hedge.audit import auditor
from hedge.audit.discipline import Discipline
from hedge.backtest.engine import BacktestResult

NOW = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)


def _rec(i: int, win: bool) -> dict:
    return {"id": f"r{i}", "market": "IDX", "symbol": f"S{i}", "tier": "L1", "style": "swing",
            "status": "tp2" if win else "sl", "status_at": NOW.isoformat(), "fill_price": 100.0, "sl": 90.0,
            "tp1": 110.0, "tp2": 130.0, "rule_version": 1}


class FakeDb:
    def __init__(self, n_closed: int):
        self.recs = [_rec(i, win=i % 2 == 0) for i in range(n_closed)]
        self.inserted: list[dict] = []
        self.expired = 0

    def finished_recs(self, since):
        return self.recs

    def rec_events(self, ids):
        return {r["id"]: ([("tp1", 110.0), ("tp2", 130.0)] if r["status"] == "tp2" else [("sl", 90.0)])
                for r in self.recs if r["id"] in ids}

    def opinions_for(self, ids):
        from hedge.audit.attribution import Opinion
        return {i: [Opinion("teknikal", "dukung", 8, "tren naik")] for i in ids}

    def insert_proposal(self, params_diff, rationale, backtest, base_version=None):
        self.inserted.append({"params_diff": params_diff, "rationale": rationale, "backtest": backtest,
                              "base_version": base_version})
        return f"00000000-0000-4000-8000-00000000000{len(self.inserted)}"

    def expire_proposals(self, before):
        self.expired += 1
        return 0


@pytest.fixture
def env(monkeypatch):
    calls = {"ai": 0, "sent": []}

    def setup(n_closed=6, ai_out=None, evidence=100):
        fake = FakeDb(n_closed)
        monkeypatch.setattr(auditor, "db", fake)
        monkeypatch.setattr(auditor.track_record, "evidence_n", lambda: evidence)
        monkeypatch.setattr(auditor, "discipline_report", lambda since, now=None: Discipline(n_positions=0))

        def ask(system, user, schema):
            calls["ai"] += 1
            calls["payload"] = user
            return schema.model_validate(ai_out or {"findings": [], "proposals": []})

        monkeypatch.setattr(auditor, "ask_json", ask)
        monkeypatch.setattr(auditor.telegram, "send",
                            lambda text, reply_markup=None, **k: calls["sent"].append((text, reply_markup)))
        return fake

    return setup, calls


def test_proposal_outside_tunable_rejected(env):
    setup, calls = env
    setup(ai_out={"findings": ["SL swing terlalu sempit"], "proposals": [
        {"param": "SL_ATR_MULT.swing", "proposed": 5.0, "rationale": "lebar"},     # di luar batas 1–3
        {"param": "RISK_PCT", "proposed": 0.05, "rationale": "naikkan risiko"},     # bukan tunable
        {"param": "MIN_RR.default", "proposed": 1.5, "rationale": "turunkan"},      # di bawah batas spec 2,0
        {"param": "MIN_RR.default", "proposed": 2.5, "rationale": "lebih selektif"},
    ]})
    res = auditor.audit_week(NOW, current_result=BacktestResult(n_trades=10, avg_r=0.3, max_drawdown=0.1))
    assert calls["ai"] == 1
    assert [(p.param, p.current, p.proposed) for p in res.proposals] == [("MIN_RR.default", 2.0, 2.5)]
    assert res.findings == ["SL swing terlalu sempit"]


def test_no_proposal_under_5_closed(env, monkeypatch):
    setup, calls = env
    setup(n_closed=4, ai_out={"findings": [], "proposals": [
        {"param": "MIN_RR.default", "proposed": 2.5, "rationale": "x"}]})
    monkeypatch.setattr(auditor, "_backtest", lambda r: pytest.fail("backtest tidak boleh jalan"))
    res = auditor.audit_week(NOW)
    assert calls["ai"] == 0 and res.proposals == []
    assert any("4" in f for f in res.findings)
    assert auditor.submit_proposals(res, now=NOW) == []
    assert calls["sent"] == []


def test_only_better_backtest_sent(env, monkeypatch):
    setup, calls = env
    fake = setup(ai_out={"findings": [], "proposals": [
        {"param": "MIN_RR.default", "proposed": 2.5, "rationale": "lebih selektif"},
        {"param": "SL_ATR_MULT.swing", "proposed": 2.0, "rationale": "SL lebih longgar"},
    ]})
    current = BacktestResult(n_trades=40, avg_r=0.30, max_drawdown=0.10, rule_version=1, months=18)

    def bt(r: rules.Rules) -> BacktestResult:
        if r.min_rr("L1") == 2.5:
            return BacktestResult(n_trades=30, avg_r=0.45, max_drawdown=0.11, months=18)  # lebih baik
        return BacktestResult(n_trades=40, avg_r=0.20, max_drawdown=0.09, months=18)      # lebih buruk

    monkeypatch.setattr(auditor, "_backtest", bt)
    res = auditor.audit_week(NOW, current_result=current)
    assert len(res.proposals) == 2
    ids = auditor.submit_proposals(res, now=NOW, current_result=current)
    assert ids == ["00000000-0000-4000-8000-000000000001"]
    assert [x["params_diff"] for x in fake.inserted] == [{"MIN_RR.default": 2.5}]
    assert fake.inserted[0]["backtest"]["usulan"]["avg_r"] == 0.45
    assert len(calls["sent"]) == 1
    text, kb = calls["sent"][0]
    assert "2,5" in text and "Backtest tidak mencakup penilaian AI." in text
    assert kb == {"inline_keyboard": [[{"text": "Setuju", "callback_data": f"rp:{ids[0]}:ok"},
                                       {"text": "Tolak", "callback_data": f"rp:{ids[0]}:no"}]]}
    assert fake.expired == 1


def test_weight_proposal_diff_has_whole_normalized_group(env, monkeypatch):
    setup, _ = env
    fake = setup(ai_out={"findings": [], "proposals": [
        {"param": "SCANNER_WEIGHTS.trend", "proposed": 0.55, "rationale": "tren lebih penting"}]})
    current = BacktestResult(n_trades=40, avg_r=0.30, max_drawdown=0.10)
    monkeypatch.setattr(auditor, "_backtest", lambda r: BacktestResult(n_trades=40, avg_r=0.5, max_drawdown=0.1))
    auditor.submit_proposals(auditor.audit_week(NOW, current_result=current), now=NOW, current_result=current)
    diff = fake.inserted[0]["params_diff"]
    assert set(diff) == {f"SCANNER_WEIGHTS.{k}" for k in ("trend", "momentum", "volume", "breakout")}
    assert sum(diff.values()) == pytest.approx(1.0)
    assert diff["SCANNER_WEIGHTS.trend"] == pytest.approx(0.55 / 1.3)


def test_ai_input_has_losses_and_backtest(env):
    setup, calls = env
    setup()
    auditor.audit_week(NOW, current_result=BacktestResult(n_trades=10, avg_r=0.3, max_drawdown=0.1))
    import json

    d = json.loads(calls["payload"])
    losses = {x["simbol"]: x for x in d["kekalahan"]}
    assert set(losses) == {"S1", "S3", "S5"}  # S0/S2/S4 menang
    assert losses["S1"]["pendapat_agent"][0]["catatan"] == "tren naik"
    assert d["backtest_aturan_sekarang"]["avg_r"] == 0.3
    assert d["batas_parameter"]["SL_ATR_MULT.swing"] == [1.0, 3.0]
    assert "RISK_PCT" not in d["batas_parameter"]


def test_untestable_params_not_proposed(env):
    """Parameter yang tidak tersentuh backtest tidak bisa lolos gerbang: jadi temuan, bukan usulan bertombol."""
    setup, _ = env
    setup(ai_out={"findings": [], "proposals": [
        {"param": "HEALTH.top10_max", "proposed": 0.4, "rationale": "a"},
        {"param": "ANOMALY.repeat_buys", "proposed": 4, "rationale": "b"},
        {"param": "CREDIBILITY_WEIGHTS.source_rep", "proposed": 0.5, "rationale": "c"},
        {"param": "SL_ATR_MULT.harian", "proposed": 1.2, "rationale": "d"},
        {"param": "SL_ATR_MULT.swing", "proposed": 1.5, "rationale": "sama dengan sekarang"},  # tanpa perubahan
        {"param": "SL_ATR_MULT.swing", "proposed": 2.0, "rationale": "e"},
    ]})
    res = auditor.audit_week(NOW, current_result=BacktestResult(n_trades=10, avg_r=0.3, max_drawdown=0.1))
    assert [p.param for p in res.proposals] == ["SL_ATR_MULT.swing"]
    text = " ".join(res.findings)
    assert "HEALTH.top10_max" in text and "tidak bisa diuji backtest" in text


def test_ai_sees_only_backtestable_bounds(env):
    import json

    setup, calls = env
    setup()
    auditor.audit_week(NOW, current_result=BacktestResult(n_trades=10, avg_r=0.3, max_drawdown=0.1))
    bounds = json.loads(calls["payload"])["batas_parameter"]
    assert "SL_ATR_MULT.swing" in bounds and "SL_ATR_MULT.harian" not in bounds and "HEALTH.top10_max" not in bounds


def test_backtest_excludes_harian(monkeypatch):
    seen = {}
    monkeypatch.setattr(auditor, "run_backtest", lambda r, m, **kw: seen.update(kw) or BacktestResult())
    auditor._backtest(rules.load_rules())
    assert seen["exclude_styles"] == frozenset({"harian"})


def test_proposal_records_base_version_and_normalized_value(env, monkeypatch):
    setup, calls = env
    fake = setup(ai_out={"findings": [], "proposals": [
        {"param": "SCANNER_WEIGHTS.trend", "proposed": 0.55, "rationale": "tren"}]})
    current = BacktestResult(n_trades=40, avg_r=0.30, max_drawdown=0.10)
    monkeypatch.setattr(auditor, "_backtest", lambda r: BacktestResult(n_trades=40, avg_r=0.5, max_drawdown=0.1))
    auditor.submit_proposals(auditor.audit_week(NOW, current_result=current), now=NOW, current_result=current)
    assert fake.inserted[0]["base_version"] == 1
    text = calls["sent"][0][0]
    assert "0,25 → 0,42" in text and "0,55" not in text
