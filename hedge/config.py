"""Konstanta dari spec (docs/superpowers/specs/2026-12-03-tim-ai-hedge-design.md)."""
from __future__ import annotations

from typing import Literal

Market = Literal["IDX", "US", "CRYPTO"]
Tier = Literal["L1", "L2", "L3", "MAJOR", "ALT", "MICIN"]
Style = Literal["harian", "swing", "investasi"]

MARKETS: tuple[Market, ...] = ("IDX", "US", "CRYPTO")
STYLES: tuple[Style, ...] = ("harian", "swing", "investasi")

# Persen modal yang hilang kalau kena SL.
RISK_PCT: dict[str, float] = {
    "L1": 0.02, "MAJOR": 0.02,
    "L2": 0.015, "ALT": 0.015,
    "L3": 0.01,
    "MICIN": 0.005,
}
MIN_RR: dict[str, float] = {"L1": 2.0, "L2": 2.0, "L3": 2.0, "MAJOR": 2.0, "ALT": 2.0, "MICIN": 3.0}

MAX_PICKS_PER_MARKET = 3
MAX_PICKS_PER_DAY = 3
MIN_CONVICTION = 5
FULL_CONVICTION = 7
MICIN_MAX_EXPOSURE = 0.10
MAX_POSITION_VALUE = 0.20
MAX_TOTAL_RISK_PCT = 0.08
DRAWDOWN_BRAKE_PCT = 0.10
SIM_START_CAPITAL = 10_000_000
# Estimasi biaya transaksi pulang-pergi + spread realistis per pasar (dipakai di backtest & simulasi).
ROUNDTRIP_FEE_PCT: dict[str, float] = {"IDX": 0.004, "US": 0.002, "CRYPTO": 0.006}

SL_ATR_MULT: dict[str, float] = {"harian": 1.0, "swing": 1.5, "investasi": 2.5}
# Bobot skor pemindai (dinormalkan) dan bobot kredibilitas rumor (jumlah = 1). Fase 4: nilai default tabel `rules`.
SCANNER_WEIGHTS: dict[str, float] = {"trend": 0.25, "momentum": 0.25, "volume": 0.25, "breakout": 0.25}
CREDIBILITY_WEIGHTS: dict[str, float] = {"source_rep": 0.35, "independent_sources": 0.25, "market_confirms": 0.25,
                                         "official_followup": 0.15}
RESISTANCE_LOOKBACK: dict[str, int] = {"harian": 20, "swing": 60, "investasi": 250}

# Batas waktu rekomendasi.
# harian: akhir sesi bursa (crypto 24 jam); swing: 10 hari bursa; investasi: 90 hari kalender.
EXPIRY: dict[str, dict] = {
    "harian": {"session_end": True, "crypto_hours": 24},
    "swing": {"trading_days": 10},
    "investasi": {"calendar_days": 90},
}

US_MIN_PRICE = 1.0

# Ambang tier.
IDX_L1_MCAP = 50e12  # Rp50 T
IDX_L2_MCAP = 5e12   # Rp5 T
US_L1_MCAP = 10e9
US_L2_MCAP = 2e9
US_L3_MCAP = 300e6
CRYPTO_MAJORS = frozenset({"BTC", "ETH", "SOL", "BNB", "XRP"})
CRYPTO_ALT_MCAP = 500e6

# Prioritas lapisan (tier): lapis 1/major diutamakan di atas lapis 2/alt, lalu lapis 3/micin.
TIER_RANK: dict[str, int] = {"L1": 3, "MAJOR": 3, "L2": 2, "ALT": 2, "L3": 1, "MICIN": 1}

# Batas likuiditas pemindai: rata-rata nilai transaksi 20 hari, dalam quote_ccy.
LIQUIDITY_MIN: dict[str, float] = {"IDX": 1e9, "US": 5e6, "CRYPTO": 5e9}
# Lapis 3 saham harus minimal 2x likuiditas normal agar tidak mudah terjebak saham tidak likuid.
L3_LIQUIDITY_MIN: dict[str, float] = {"IDX": 2e9, "US": 10e6}
CRYPTO_MICIN_LIQUIDITY_MIN = 1e9
L3_MIN_RR = 2.5
L3_MIN_CONVICTION = 7

QUOTE_CCY: dict[str, str] = {"IDX": "IDR", "US": "USD", "CRYPTO": "IDR"}

# ---------- Fase 3: on-chain, listing, kesehatan koin (dipindah ke tabel rules di Fase 4) ----------
HEALTH = {
    "top10_max": 0.50,  # porsi suplai di 10 holder teratas (exchange/burn/pool tidak dihitung)
    "unlock_30d_max": 0.05,  # unlock 30 hari / suplai beredar
    "volume_24h_min_idr": 500_000_000,
    "security_block": ["is_honeypot", "cannot_sell_all", "cannot_buy", "is_mintable", "can_take_back_ownership",
                       "hidden_owner", "is_blacklisted", "transfer_pausable"],
    # fitur yang hanya berbahaya selama ada pemilik kontrak: tidak memblokir bila kepemilikan sudah dilepas
    "owner_dependent": ["is_mintable", "is_blacklisted", "transfer_pausable"],
}
ANOMALY = {
    "repeat_buys": 3, "repeat_window_h": 24, "repeat_min_share_of_volume": 0.01,
    "fresh_wallets": 5, "fresh_age_days": 7, "fresh_window_h": 1,
    "exchange_inflow_min_share": 0.005,  # bagian dari suplai beredar
}
# Ambang nilai minimum (Rp) & porsi volume 24j adaptif per tier koin untuk menekan spam alert on-chain.
ONCHAIN_MIN_VALUE_IDR: dict[str, float] = {
    "MAJOR": 5_000_000_000,
    "ALT": 1_000_000_000,
    "MICIN": 250_000_000,
}
ONCHAIN_MIN_SHARE: dict[str, float] = {
    "MAJOR": 0.02,
    "ALT": 0.03,
    "MICIN": 0.03,
}
# Nilai monitor dibaca dari settings.market_alert (di-seed 0004); ini salinan default untuk Python.
MARKET_ALERT = {"btc_drop_1h": -0.05, "cooldown_h": 6}
