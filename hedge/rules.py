"""Aturan berversi (Fase 4).

Angka yang boleh disetel Auditor tersimpan di tabel `rules` (satu baris per versi). `config.py` hanya nilai default
(= versi 1). Rekomendasi menyimpan `rule_version`-nya sendiri, jadi perubahan aturan tidak menyentuh rekomendasi
yang masih terbuka. `RISK_PCT` dan batas modal lain tidak bisa disetel lewat tabel ini (hanya lewat kode).
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from typing import Any

from hedge import config

# Parameter yang boleh diubah Auditor beserta batasnya (inklusif). Batas bawah MIN_RR mengikuti spec §11.
TUNABLE: dict[str, tuple[float, float]] = {
    "SL_ATR_MULT.harian": (0.5, 2.0),
    "SL_ATR_MULT.swing": (1.0, 3.0),
    "SL_ATR_MULT.investasi": (1.5, 4.0),
    "MIN_RR.default": (2.0, 4.0),
    "MIN_RR.MICIN": (3.0, 5.0),
    **{f"SCANNER_WEIGHTS.{k}": (0.0, 1.0) for k in config.SCANNER_WEIGHTS},
    "HEALTH.top10_max": (0.3, 0.7),
    "ANOMALY.repeat_buys": (2, 6),
    **{f"CREDIBILITY_WEIGHTS.{k}": (0.0, 1.0) for k in config.CREDIBILITY_WEIGHTS},
}
INTEGER_PARAMS = frozenset({"ANOMALY.repeat_buys"})
_NORMALIZED = ("SCANNER_WEIGHTS", "CREDIBILITY_WEIGHTS")


def default_params() -> dict[str, dict[str, Any]]:
    """Isi `params` versi 1, diambil dari `config.py`."""
    return {
        "SL_ATR_MULT": dict(config.SL_ATR_MULT),
        "MIN_RR": {"default": config.MIN_RR["L1"], "MICIN": config.MIN_RR["MICIN"]},
        "SCANNER_WEIGHTS": dict(config.SCANNER_WEIGHTS),
        "HEALTH": {"top10_max": config.HEALTH["top10_max"]},
        "ANOMALY": {"repeat_buys": config.ANOMALY["repeat_buys"]},
        "CREDIBILITY_WEIGHTS": dict(config.CREDIBILITY_WEIGHTS),
    }


def _get(params: dict, key: str) -> Any:
    group, name = key.split(".", 1)
    return (params.get(group) or {}).get(name)


def validate_params(params: dict) -> list[str]:
    """Daftar pelanggaran (kosong = sah). Kunci tunable yang tidak ada diisi default saat dimuat."""
    errors: list[str] = []
    for key, (lo, hi) in TUNABLE.items():
        v = _get(params, key)
        if v is None:
            continue
        if not isinstance(v, (int, float)) or isinstance(v, bool) or math.isnan(v) or not lo <= v <= hi:
            errors.append(f"{key}={v} di luar batas {lo}–{hi}")
        elif key in INTEGER_PARAMS and v != int(v):
            errors.append(f"{key}={v} harus bilangan bulat")
    for group in _NORMALIZED:
        w = params.get(group)
        if w and sum(w.values()) <= 0:
            errors.append(f"{group}: jumlah bobot harus > 0")
    cw = params.get("CREDIBILITY_WEIGHTS")
    if cw and abs(sum(cw.values()) - 1.0) > 1e-6:
        errors.append("CREDIBILITY_WEIGHTS: jumlah bobot harus 1")
    return errors


def apply_diff(params: dict, diff: dict[str, float]) -> dict:
    """Params baru = params + diff. Kunci di luar `TUNABLE` atau nilai di luar batas → ValueError.

    Bobot pemindai dan bobot kredibilitas dinormalkan supaya jumlahnya 1.
    """
    out = copy.deepcopy(params)
    for key, value in diff.items():
        if key not in TUNABLE:
            raise ValueError(f"{key} bukan parameter yang boleh diubah")
        lo, hi = TUNABLE[key]
        if not isinstance(value, (int, float)) or isinstance(value, bool) or math.isnan(value) \
                or not lo <= value <= hi:
            raise ValueError(f"{key}={value} di luar batas {lo}–{hi}")
        if key in INTEGER_PARAMS:
            if value != int(value):
                raise ValueError(f"{key}={value} harus bilangan bulat")
            value = int(value)
        group, name = key.split(".", 1)
        out.setdefault(group, {})[name] = value
    for group in _NORMALIZED:
        w = out.get(group)
        total = sum(w.values()) if w else 0
        if w and total <= 0:
            raise ValueError(f"{group}: jumlah bobot harus > 0")
        if w and abs(total - 1.0) > 1e-12:
            out[group] = {k: v / total for k, v in w.items()}
    errors = validate_params(out)
    if errors:
        raise ValueError("; ".join(errors))
    return out


@dataclass(frozen=True)
class Rules:
    version: int
    params: dict

    @classmethod
    def from_row(cls, row: dict) -> "Rules":
        errors = validate_params(row["params"])
        if errors:
            raise ValueError(f"Aturan versi {row['version']} tidak sah: " + "; ".join(errors))
        return cls(version=int(row["version"]), params=row["params"])

    def _group(self, group: str) -> dict:
        return {**default_params()[group], **(self.params.get(group) or {})}

    @property
    def sl_atr_mult(self) -> dict[str, float]:
        return self._group("SL_ATR_MULT")

    def min_rr(self, tier: str) -> float:
        g = self._group("MIN_RR")
        return g["MICIN"] if tier == "MICIN" else g["default"]

    @property
    def scanner_weights(self) -> dict[str, float]:
        return self._group("SCANNER_WEIGHTS")

    @property
    def credibility_weights(self) -> dict[str, float]:
        return self._group("CREDIBILITY_WEIGHTS")

    @property
    def health(self) -> dict:
        return {**config.HEALTH, **self._group("HEALTH")}

    @property
    def anomaly(self) -> dict:
        return {**config.ANOMALY, **self._group("ANOMALY")}

    # Tidak tunable: selalu dari kode.
    @property
    def risk_pct(self) -> dict[str, float]:
        return dict(config.RISK_PCT)

    @property
    def full_conviction(self) -> int:
        return config.FULL_CONVICTION

    @property
    def max_position_value(self) -> float:
        return config.MAX_POSITION_VALUE

    @property
    def micin_max_exposure(self) -> float:
        return config.MICIN_MAX_EXPOSURE


def _fetch_db(version: int | None) -> dict | None:
    from hedge.store import db

    return db.rules_row(version)


_fetch = _fetch_db
_CACHE: dict[int | None, Rules] = {}


def clear_cache() -> None:
    _CACHE.clear()


def load_rules(version: int | None = None) -> Rules:
    """`None` = versi terbaru. Disimpan di memori selama proses berjalan (satu job = satu versi terbaru)."""
    if version in _CACHE:
        return _CACHE[version]
    row = _fetch(version)
    if row is None:
        if version not in (None, 1):
            raise LookupError(f"Aturan versi {version} tidak ditemukan")
        r = Rules(version=1, params=default_params())
    else:
        r = Rules.from_row(row)
    _CACHE[version] = r
    _CACHE.setdefault(r.version, r)
    return r
