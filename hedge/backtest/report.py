"""Teks hasil backtest untuk Telegram (bahasa Indonesia, angka format Indonesia)."""
from __future__ import annotations

from hedge.backtest.engine import BacktestResult, Comparison
from hedge.report.format import esc, fmt_num, fmt_pct

LIMITATION = "Backtest tidak mencakup penilaian AI."
STYLE_NOTE = {"harian": "Gaya harian tidak ikut backtest (butuh data per jam)."}


def _style_notes(styles: list[str]) -> list[str]:
    return [STYLE_NOTE.get(s, f"Gaya {s} tidak ikut backtest.") for s in styles]
MARKET_NAME = {"IDX": "Saham Indonesia", "US": "Saham US", "CRYPTO": "Crypto"}


def _r(x: float) -> str:
    return ("+" if x > 0 else "") + fmt_num(x, 2) + "R"


def _stat_line(name: str, s: dict) -> str:
    return f"• {esc(name)}: {s['n']} transaksi, menang {fmt_pct(s['win_rate'])}, rata-rata {_r(s['avg_r'])}"


def format_backtest(res: BacktestResult) -> str:
    lines = [f"📊 Backtest {res.months} bulan (aturan versi {res.rule_version})"]
    if res.n_trades == 0:
        lines.append("Belum ada transaksi yang selesai dalam periode ini.")
    else:
        lines.append(f"{res.n_trades} transaksi, menang {fmt_pct(res.win_rate)}, rata-rata {_r(res.avg_r)}, "
                     f"max drawdown {fmt_pct(res.max_drawdown)}")
        for m, s in res.by_market.items():
            lines.append(_stat_line(MARKET_NAME.get(m, m), s))
        for st, s in res.by_style.items():
            lines.append(_stat_line(f"gaya {st}", s))
    for m, c in res.coverage.items():
        if c.get("kurang_data") or c.get("tanpa_data"):
            lines.append(f"Cakupan {esc(MARKET_NAME.get(m, m))}: {c['cukup_data']} dari {c['sampel']} aset punya "
                         f"≥ {c['min_candle']} candle")
    lines += _style_notes(res.excluded_styles)
    lines.append(LIMITATION)
    return "\n".join(lines)


def format_comparison(c: Comparison) -> str:
    cur, prop = c.details["sekarang"], c.details["usulan"]
    lines = [f"Aturan sekarang: {cur['n']} transaksi, rata-rata {_r(cur['avg_r'])}, "
             f"max drawdown {fmt_pct(cur['max_drawdown'])}",
             f"Usulan: {prop['n']} transaksi, rata-rata {_r(prop['avg_r'])}, "
             f"max drawdown {fmt_pct(prop['max_drawdown'])}"]
    if not c.better:
        lines.append("Tidak lolos: " + "; ".join(c.details["alasan_tolak"]))
    lines += _style_notes(c.details.get("gaya_dikecualikan", []))
    lines.append(LIMITATION)
    return "\n".join(lines)
