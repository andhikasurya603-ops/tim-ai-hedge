"""Pencari parameter aturan walk-forward (`optuna`) untuk membantu Auditor mengusulkan aturan berbasis data."""
from __future__ import annotations

import logging
from typing import Any

from hedge import rules as rules_mod
from hedge.backtest.engine import BacktestResult, compare_results, run_backtest

log = logging.getLogger(__name__)


def suggest_best_proposal(
    current: rules_mod.Rules,
    current_result: BacktestResult,
    *,
    markets: list[str] | None = None,
    frames_memo: dict | None = None,
    exclude_styles: frozenset[str] = frozenset({"harian"}),
    n_trials: int = 12,
    assets: dict | None = None,
    fetch: Any = None,
    months: int = 18,
    universe_sample: int = 150,
) -> dict[str, Any] | None:
    """Cari kombinasi parameter `TUNABLE` paling konsisten lewat `optuna` yang lolos `compare_results`.

    Mengembalikan `{"param", "current", "proposed", "avg_r", "win_rate", "max_drawdown"}` atau `None`.
    """
    if current_result.n_trades <= 0:
        return None
    try:
        import optuna

        optuna.logging.set_verbosity(optuna.logging.WARNING)
    except ImportError:
        return None

    mkts = markets or ["IDX", "US", "CRYPTO"]
    memo = frames_memo if frames_memo is not None else {}
    base_params = {g: current._group(g) for g in rules_mod.default_params()}
    best_found: dict[str, Any] | None = None
    best_avg_r = float(current_result.avg_r)

    def objective(trial) -> float:
        nonlocal best_found, best_avg_r
        sl_swing = round(trial.suggest_float("SL_ATR_MULT.swing", 1.1, 2.5, step=0.1), 2)
        min_rr = round(trial.suggest_float("MIN_RR.default", 2.0, 3.0, step=0.2), 2)
        w_trend = round(trial.suggest_float("SCANNER_WEIGHTS.trend", 0.15, 0.45, step=0.05), 2)
        w_mom = round(trial.suggest_float("SCANNER_WEIGHTS.momentum", 0.15, 0.40, step=0.05), 2)
        diff = {
            "SL_ATR_MULT.swing": sl_swing,
            "MIN_RR.default": min_rr,
            "SCANNER_WEIGHTS.trend": w_trend,
            "SCANNER_WEIGHTS.momentum": w_mom,
        }
        new_p = rules_mod.apply_diff(base_params, diff)
        prop_rules = rules_mod.Rules(version=current.version + 1, params=new_p)
        res = run_backtest(
            prop_rules,
            mkts,  # type: ignore[arg-type]
            months=months,
            universe_sample=universe_sample,
            assets=assets,
            fetch=fetch,
            frames_memo=memo,
            exclude_styles=exclude_styles,
        )
        cmp = compare_results(current_result, res)
        if cmp.better and res.avg_r > best_avg_r:
            best_avg_r = res.avg_r
            # Cari parameter tunggal dengan dampak terbesar untuk diusulkan ke Auditor
            for pkey, pval in diff.items():
                cur_val = float(base_params[pkey.split(".")[0]][pkey.split(".")[1]])
                if abs(cur_val - pval) > 1e-6:
                    best_found = {
                        "param": pkey,
                        "current": cur_val,
                        "proposed": pval,
                        "avg_r": round(res.avg_r, 4),
                        "win_rate": round(res.win_rate, 4),
                        "max_drawdown": round(res.max_drawdown, 4),
                    }
                    break
        return res.avg_r if cmp.better else (res.avg_r - 0.5)

    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=42))
    study.optimize(objective, n_trials=n_trials)
    return best_found
