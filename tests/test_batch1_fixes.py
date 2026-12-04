"""Tes TDD Batch 1: perbaikan utang kecil (HTML split, units=0, label Auditor, tanggal ID, fmt_link, unlock)."""
from datetime import datetime, timezone

from hedge.audit import auditor
from hedge.audit.auditor import RuleProposal
from hedge.backtest.engine import BacktestResult, compare_results
from hedge.intel.normalize import IntelItem
from hedge.models import Asset, Levels
from hedge.notify.telegram import split_message
from hedge.pipeline import intel, morning, weekly
from hedge.agents import thesis


def test_split_message_does_not_cut_html_tag_or_entity():
    link = '<a href="https://example.com/berita-panjang">Judul berita sangat penting &amp; resmi</a>'
    text = ("A" * 40) + link + ("B" * 30)
    chunks = split_message(text, limit=55)
    assert all(len(c) <= 55 for c in chunks)
    for c in chunks:
        assert c.count("<a ") == c.count("</a>")
        assert "&am" not in c or "&amp;" in c


def test_split_message_balances_bold_tag_across_lines():
    text = "<b>" + "\n".join(f"baris {i} " + "x" * 15 for i in range(5)) + "</b>"
    chunks = split_message(text, limit=45)
    assert len(chunks) >= 2
    for c in chunks:
        assert c.count("<b>") == c.count("</b>"), c


def test_auditor_message_uses_indonesian_param_label():
    p = RuleProposal("MIN_RR.default", 2.0, 2.5, "lebih selektif")
    cmp = compare_results(BacktestResult(10, 0.2, 0.1), BacktestResult(10, 0.4, 0.1))
    msg = auditor._message(p, {"MIN_RR.default": 2.5}, cmp)
    assert "Rasio untung:rugi minimal" in msg
    assert "MIN_RR.default" not in msg


def test_weekly_header_uses_indonesian_date():
    now = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
    head = weekly.format_stats([], [], now)
    assert "6 Des 2026" in head
    assert "2026-12-06" not in head


def test_intel_format_alert_uses_fmt_link():
    it = IntelItem(kind="berita", source="Kontan", source_url='https://kontan.co.id/a?x="1"',
                   title="Laba naik", assets=[("IDX", "BBCA")])
    msg = intel.format_alert(it, ["BBCA"], "", False)
    assert '&quot;' in msg
    bad = IntelItem(kind="berita", source="Kontan", source_url="javascript:alert(1)",
                    title="Laba naik", assets=[("IDX", "BBCA")])
    msg_bad = intel.format_alert(bad, ["BBCA"], "", False)
    assert "<a href=" not in msg_bad


def test_unlock_eval_formats_indonesian_number(monkeypatch):
    monkeypatch.setattr(thesis.db, "catalysts_between", lambda d1, d2, keys=None: [
        {"kind": "unlock", "date": "2026-12-10", "data": {"pct_circ": 2.500001}},
    ])
    hit, reason = thesis._eval_unlock("CRYPTO", "ARB", thesis.RuleParams(), {"now": datetime(2026, 12, 4, tzinfo=timezone.utc)})
    assert hit is True
    assert "2,5%" in reason
    assert "2,500001" not in reason
