"""Repo publik: log GitHub Actions tidak boleh memuat kode aset (posisi/pilihan) atau isi laporan.

Pemeriksaan statis: argumen panggilan log dan label `_safe(...)` tidak boleh memakai variabel simbol/ticker,
dan di modul yang menangani aset tertentu, log kegagalan memakai nama jenis galat (`type(e).__name__`),
bukan pesan galat mentah (bisa memuat URL bertiker). Baris yang sengaja aman diberi komentar `# log-aman`.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "hedge"
SYMBOLISH = re.compile(r"(?<![\w\"])(symbol|sym|ticker|tickers|base|acc|t|code|key\[1\]|k\[1\])(?!\w)")
LOG_CALL = re.compile(r"log\.(?:debug|info|warning|error|exception)\((.*)\)\s*$")
SAFE_LABEL = re.compile(r"_safe\(.*f\"[^\"]*\{[^}]*(symbol|key\[1\]|sym)(?!\w)[^}]*\}")
RAW_ERROR = re.compile(r",\s*e\)?\s*$")
# modul yang menangani aset tertentu: pesan galat mentah bisa memuat URL bertiker
PER_ASSET = ("pipeline", "agents", "data/prices.py", "analysis/fundamentals.py", "intel/catalysts.py",
             "intel/official.py", "onchain", "listing")


def _violations():
    out = []
    for p in ROOT.rglob("*.py"):
        rel = p.relative_to(ROOT).as_posix()
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if "log-aman" in line:
                continue
            m = LOG_CALL.search(line)
            if m:
                args = m.group(1).split(",", 1)[1] if "," in m.group(1) else ""
                raw_e = RAW_ERROR.search(m.group(1)) and rel.startswith(PER_ASSET)
                if SYMBOLISH.search(args) or raw_e:
                    out.append(f"{rel}:{n}: {line.strip()}")
            if SAFE_LABEL.search(line):
                out.append(f"{rel}:{n}: {line.strip()}")
    return out


def test_logs_do_not_print_symbols_or_raw_errors():
    assert _violations() == []
