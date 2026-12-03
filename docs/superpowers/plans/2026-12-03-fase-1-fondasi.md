# Fase 1 — Fondasi: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tim AI yang setiap pagi mengirim maksimal 3 rekomendasi per pasar (saham Indo, saham US, crypto) ke Telegram dengan TP/SL hasil hitungan kode, memantau harga tiap menit untuk alert, menjalankan portofolio simulasi, dan menjawab perintah `/cek` (analisis satu aset dari segala aspek yang sudah aktif), `/modal`, `/beli`, `/jual`, `/posisi`. Tidak ada dashboard web/UI: semua lewat Telegram.

**Architecture:** Pekerjaan berat (data harian, pemindai, rapat agent AI, laporan) berjalan sebagai job Python di GitHub Actions. Supabase menyimpan semua data dan menjalankan dua Edge Function TypeScript: `monitor` (dipanggil pg_cron tiap menit untuk alert, siklus rekomendasi, dan portofolio simulasi) dan `bot` (webhook Telegram). Semua angka (harga masuk, TP, SL, porsi) dihitung kode; AI hanya memberi penilaian kualitatif dalam JSON yang divalidasi.

**Tech Stack:** Python 3.12 (pandas, yfinance, ccxt, httpx, pydantic, supabase, pytest), Deno/TypeScript untuk Supabase Edge Functions (`deno test`), Postgres + pg_cron + pg_net (Supabase), Telegram Bot API, Gemini API (utama) dan Groq API (cadangan), GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-03-tim-ai-hedge-design.md`

## Global Constraints

- Biaya Rp0 per bulan, tanpa layanan yang butuh kartu kredit/debit.
- Semua pesan ke pengguna berbahasa Indonesia, dikirim lewat Telegram.
- Angka harga masuk, TP, SL, rasio, dan porsi modal **selalu dihitung kode**. Skema output AI tidak punya field harga.
- Maksimal **3 pilihan per pasar** per laporan. Kalau tidak ada yang layak: tulis "hari ini tidak ada" untuk pasar itu.
- Rasio untung:rugi minimal **1:2**, untuk micin minimal **1:3**. Rasio = (TP2 − entry_mid) / (entry_mid − SL).
- Batas risiko per posisi (% modal hilang kalau kena SL): lapis 1 / majors **2%**, lapis 2 / altcoin **1,5%**, lapis 3 **1%**, micin **0,5%**. Total nilai posisi micin maks **10% modal**.
- Skor keyakinan ≥7 memakai batas penuh, ≤6 memakai setengahnya. Skor <5 tidak direkomendasikan.
- Batas waktu: harian = akhir sesi (crypto 24 jam), swing = 10 hari bursa, investasi = 90 hari.
- TP/SL dinilai dari high/low sejak pengecekan sebelumnya.
- Laporan pagi ±07.30 WIB. Modal awal portofolio simulasi Rp10.000.000.
- Saham US < US$1 tidak diambil. Saham Indo dibulatkan ke fraksi harga BEI.
- Crypto: hanya koin yang listing di Tokocrypto, FLOQ, Triv, atau Pintu. Saham US: hanya yang tersedia di Ajaib (atau FLOQ).
- Setiap laporan mencantumkan sumber datanya. Setiap kegagalan job dikirim ke Telegram, tidak pernah diam.
- Repo GitHub publik; semua kunci di GitHub Secrets / Supabase secrets, tidak pernah di kode.
- Tidak ada dashboard web atau UI apa pun. Telegram satu-satunya antarmuka.
- Open source dipakai polanya (struktur debat/peran dari TradingAgents, persona investor dari AI Hedge Fund), tidak dipasang utuh di Fase 1.

- **Mata uang:** semua level harga disimpan dalam mata uang kutipan `quote_ccy` (IDR untuk IDX dan crypto, USD untuk US). Porsi modal selalu dalam IDR memakai `fx_to_idr` (USD/IDR dari ticker yfinance `IDR=X`; 1,0 untuk IDR). Bar harga di monitor wajib dalam `quote_ccy` yang sama dengan levelnya.
- **Kunci aset** selalu pasangan `(market, symbol)`, tidak pernah simbol saja (SOL, LINK, ATOM ada di saham US dan crypto).
- **Bagian berjudul "Amandemen review"** di awal sebuah tugas mengalahkan teks tugas itu bila bertentangan.

## Review Focus

1. **Sumber data kosong atau mati** (yfinance mengembalikan tabel kosong untuk satu ticker, API Tokocrypto timeout): aset itu dilewati, pasar lain tetap jalan, dan laporan menyebut pasar/sumber yang gagal. Tes: Task 5 dan Task 12.
2. **Kuota AI habis atau JSON rusak**: pindah ke model cadangan; kalau keduanya gagal, laporan tetap terkirim dengan "analisis AI tidak tersedia, hari ini tidak ada rekomendasi" plus pesan error. Tidak pernah mengarang. Tes: Task 8 dan Task 12.
3. **Harga gap melewati SL/TP di antara dua pengecekan** (saham buka jauh di bawah SL): SL dicatat di harga open/aktual, bukan di level SL. Kalau satu bar menyentuh TP dan SL sekaligus, dihitung SL (konservatif). Tes: Task 13.
4. **Pesan Telegram > 4096 karakter**: dipecah di batas baris, urutan terjaga. Tes: Task 11.
5. **Perintah bot dengan format bebas** (`/beli bbca 9.500 10lot`, `/modal 10jt`, `/modal 2,5 juta`, perintah tanpa argumen): diurai dengan format angka Indonesia; kalau salah, bot membalas contoh pemakaian, tidak crash. Tes: Task 15.

---

## File Structure

```
tim-ai-hedge/
  pyproject.toml
  hedge/
    config.py              # semua konstanta dari spec (risiko, RR, batas waktu, tier)
    models.py              # dataclass/pydantic bersama
    data/prices.py         # OHLCV harian: yfinance (IDX/US), ccxt Tokocrypto, CoinGecko
    data/universe.py       # daftar aset per pasar + tier
    data/listings.py       # koin di 4 exchange, saham US di Ajaib
    analysis/indicators.py # ATR, EMA, RSI, rasio volume, support/resistance
    analysis/scanner.py    # skor & shortlist ≤10 per pasar
    analysis/fundamentals.py
    analysis/macro.py      # snapshot angka makro
    risk/levels.py         # zona masuk, SL, TP1, TP2, RR, fraksi BEI
    risk/sizing.py         # porsi & jumlah unit/lot
    agents/llm.py          # klien Gemini → Groq dengan validasi JSON
    agents/roles.py        # macro, technical, fundamental, bull, bear, cio
    agents/prompts/*.md
    store/db.py            # akses Supabase
    notify/telegram.py     # kirim + pecah pesan
    report/format.py       # teks laporan pagi & /cek
    pipeline/morning.py    # orkestrasi laporan pagi
    pipeline/check.py      # orkestrasi /cek satu aset
    runlog.py              # heartbeat + notifikasi gagal
  supabase/
    migrations/0001_init.sql
    migrations/0002_cron.sql
    functions/_shared/{sizing.ts,lifecycle.ts,markethours.ts,prices.ts,telegram.ts,db.ts}
    functions/monitor/index.ts
    functions/bot/{index.ts,commands.ts}
  tests/                   # pytest
  tests/fixtures/sizing_cases.json   # dipakai pytest DAN deno test (paritas)
  supabase/functions/_shared/*_test.ts
  .github/workflows/{tests.yml,morning.yml,cek.yml}
  docs/runbook.md
```

---

### Task 1: Kerangka repo, config, dan model

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- `tests.yml`: tambah `denoland/setup-deno`; jalankan `deno test --permit-no-files --allow-env supabase/functions` supaya CI tidak merah sebelum ada tes Deno.
- Tambah `psycopg[binary]` ke dependensi dev (dipakai tes RLS di Task 10).
- `Asset` diberi `quote_ccy: Literal["IDR","USD"]`.

**Files:**
- Create: `pyproject.toml`, `hedge/__init__.py`, `hedge/config.py`, `hedge/models.py`, `.github/workflows/tests.yml`, `.gitignore`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces:
  - `Market = Literal["IDX","US","CRYPTO"]`, `Tier = Literal["L1","L2","L3","MAJOR","ALT","MICIN"]`, `Style = Literal["harian","swing","investasi"]`
  - `config.RISK_PCT: dict[Tier, float]` = `{"L1":0.02,"MAJOR":0.02,"L2":0.015,"ALT":0.015,"L3":0.01,"MICIN":0.005}`
  - `config.MIN_RR: dict[Tier, float]` = 2.0 semua, `"MICIN": 3.0`
  - `config.MAX_PICKS_PER_MARKET = 3`, `config.MIN_CONVICTION = 5`, `config.FULL_CONVICTION = 7`
  - `config.MICIN_MAX_EXPOSURE = 0.10`, `config.MAX_POSITION_VALUE = 0.20`, `config.SIM_START_CAPITAL = 10_000_000`
  - `config.SL_ATR_MULT: dict[Style,float]` = `{"harian":1.0,"swing":1.5,"investasi":2.5}`
  - `config.RESISTANCE_LOOKBACK: dict[Style,int]` = `{"harian":20,"swing":60,"investasi":250}`
  - `config.EXPIRY` = harian: akhir sesi (crypto 24 jam), swing: 10 hari bursa, investasi: 90 hari
  - `config.US_MIN_PRICE = 1.0`
  - Tier thresholds: IDX L1 mcap ≥ Rp50T, L2 ≥ Rp5T, else L3; US L1 ≥ $10B, L2 ≥ $2B, L3 ≥ $300M; crypto MAJOR = `{"BTC","ETH","SOL","BNB","XRP"}`, ALT mcap ≥ $500M, else MICIN
  - `models.Candle` (DataFrame kolom `open high low close volume`, index tanggal), `models.Asset(symbol, market, tier, name, venues: list[str], mcap: float|None)`, `models.Levels(entry_low, entry_high, sl, tp1, tp2, rr, atr)`, `models.Pick(asset, style, levels, conviction, risk_pct, thesis, bull, bear, sources: list[str])`

- [ ] **Step 1: Write the failing test** — `test_risk_table_matches_spec` (nilai `RISK_PCT`, `MIN_RR`, `MAX_PICKS_PER_MARKET == 3`, `SIM_START_CAPITAL == 10_000_000`) dan `test_micin_rr_is_three`.
- [ ] **Step 2: Run** `pytest tests/test_config.py -v` → FAIL (module not found).
- [ ] **Step 3: Implement** `pyproject.toml` (deps di Tech Stack, `pytest` di dev), `hedge/config.py`, `hedge/models.py`, dan workflow `tests.yml` (pytest + `deno test supabase/functions` pada push/PR).
- [ ] **Step 4: Run** `pytest tests/test_config.py -v` → PASS.
- [ ] **Step 5: Commit** `feat: kerangka repo dan konstanta spec`

### Task 2: Indikator teknikal

**Files:** Create `hedge/analysis/indicators.py`; Test `tests/test_indicators.py`

**Interfaces:**
- Produces: `atr(df, n=14) -> float`, `ema(series, n) -> pd.Series`, `rsi(series, n=14) -> float`, `volume_ratio(df, n=20) -> float` (volume terakhir / rata-rata n sebelumnya), `resistance(df, lookback) -> float | None` (high tertinggi lookback hari sebelum hari ini; `None` kalau close terakhir ≥ high itu, artinya di puncak), `support(df, lookback) -> float` (low terendah lookback).

- [ ] **Step 1: Write failing tests** dengan DataFrame sintetis:
  - `test_atr_constant_range`: high−low selalu 10, tanpa gap → `atr == 10`.
  - `test_rsi_all_up_is_100`, `test_rsi_all_down_is_0`.
  - `test_volume_ratio_spike`: 20 hari volume 100, hari ini 300 → `3.0`.
  - `test_resistance_none_at_new_high`, `test_resistance_returns_prior_high`.
- [ ] **Step 2: Run** `pytest tests/test_indicators.py -v` → FAIL.
- [ ] **Step 3: Implement** dengan pandas (ATR Wilder; RSI Wilder).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: indikator teknikal`

### Task 3: Level harga dan fraksi BEI

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- Hitung `R` dan `rr` dari harga **setelah** pembulatan. Kalau `R ≤ 0` atau `sl ≥ entry_low` setelah pembulatan → kembalikan `None` (saham murah dengan fraksi Rp1).
- Tes tambahan: `test_cheap_idx_stock_rounding_never_zero_risk`.

**Files:** Create `hedge/risk/levels.py`; Test `tests/test_levels.py`

**Interfaces:**
- Consumes: `atr`, `resistance` (Task 2); `config` (Task 1).
- Produces:
  - `idx_tick(price: float) -> int` — fraksi BEI: <200 → 1; 200–<500 → 2; 500–<2.000 → 5; 2.000–<5.000 → 10; ≥5.000 → 25.
  - `round_price(price: float, market: Market) -> float` — IDX dibulatkan **ke bawah** ke fraksi; US 2 desimal; crypto 6 angka penting.
  - `compute_levels(df, market, tier, style) -> Levels | None`. Aturan:
    - `close` = close terakhir, `a = atr(df)`
    - `entry_high = close`, `entry_low = close − 0.25·a`, `entry_mid` = rata-rata keduanya
    - `sl = entry_mid − SL_ATR_MULT[style]·a`, `R = entry_mid − sl`
    - `tp1 = entry_mid + 1·R`
    - `res = resistance(df, RESISTANCE_LOOKBACK[style])`; kalau `None` → `tp2 = entry_mid + 3·R`; kalau ada → `tp2 = res`
    - `rr = (tp2 − entry_mid)/R`; kembalikan `None` kalau `rr < MIN_RR[tier]` atau `tp2 ≤ tp1`
    - semua harga lewat `round_price`

- [ ] **Step 1: Write failing tests:**
  - `test_idx_tick_bands`: `idx_tick(150)==1`, `(250)==2`, `(1500)==5`, `(3000)==10`, `(9500)==25`.
  - `test_round_idx_down`: `round_price(9512, "IDX") == 9500`.
  - `test_levels_rejects_low_rr`: resistance hanya 1R di atas → `None`.
  - `test_levels_micin_needs_3r`: RR 2,5 → `None` untuk `MICIN`, tidak `None` untuk `L1`.
  - `test_levels_at_new_high_uses_3r`: tanpa resistance → `tp2 == entry_mid + 3R` (sebelum pembulatan, toleransi 1 fraksi).
  - `test_no_price_field_from_outside`: `compute_levels` hanya memakai df (tidak menerima input harga lain).
- [ ] **Step 2: Run** `pytest tests/test_levels.py -v` → FAIL.
- [ ] **Step 3: Implement** sesuai aturan di atas.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: level TP/SL dan fraksi BEI`

### Task 4: Porsi modal (Python) + fixture paritas

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- Signature final: `size_position(capital_idr, market, tier, conviction, entry, sl, fx_to_idr=1.0) -> Sizing`, dengan `entry = entry_mid` (tetapkan ini di laporan, Python, dan TypeScript).
  - `units = capital_idr·risk_pct / ((entry − sl)·fx_to_idr)`
  - `value` (IDR) = `units·entry·fx_to_idr`; batas 20% dan batas micin dihitung dari `value` IDR.
- Fixture wajib punya kasus US dengan `fx_to_idr = 16000` dan kolom `fx_to_idr` di setiap kasus.

**Files:** Create `hedge/risk/sizing.py`, `tests/fixtures/sizing_cases.json`; Test `tests/test_sizing.py`

**Interfaces:**
- Produces: `size_position(capital: float, market: Market, tier: Tier, conviction: int, entry: float, sl: float) -> Sizing`, dengan `Sizing(risk_pct: float, units: float, lots: int | None, value: float, flag: str | None)`. Aturan:
  - `risk_pct = RISK_PCT[tier] × (1.0 kalau conviction ≥ 7, 0.5 kalau tidak)`
  - `units = capital·risk_pct / (entry − sl)`
  - nilai posisi dibatasi `MAX_POSITION_VALUE·capital`; kalau terpotong, units dikurangi
  - IDX: `lots = floor(units/100)`; kalau `lots == 0` → `flag = "lot_melebihi_risiko"`; `units = lots·100`
  - US dan crypto: unit pecahan, `lots = None`
- `apply_micin_cap(picks_sizing: list[Sizing], tiers: list[Tier], capital, existing_micin_value) -> list[Sizing]` — memangkas porsi micin berurutan supaya total nilai ≤ `MICIN_MAX_EXPOSURE·capital`; yang tidak kebagian diberi `flag = "batas_micin"` dan `units = 0`.
- Fixture `sizing_cases.json`: minimal 6 kasus `{input, expected}` (IDX penuh, IDX lot nol, US pecahan, MICIN conviction 6, kena batas 20%, crypto MAJOR). Fixture ini dipakai lagi di Task 15.

- [ ] **Step 1: Write failing tests:** `test_sizing_fixture_cases` (loop semua kasus fixture, toleransi 1e-6), `test_idx_lot_zero_flagged`, `test_micin_cap_trims_second_pick`.
- [ ] **Step 2: Run** `pytest tests/test_sizing.py -v` → FAIL.
- [ ] **Step 3: Implement** sesuai aturan.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: porsi modal dan fixture paritas`

### Task 5: Adapter data harga

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- (Tambahan dari review Fase 2–4) `fetch_daily(asset, days)` mendukung `days` sampai 800 untuk saham. Untuk crypto memakai paging ccxt `since` (dipakai backtest Fase 4). `fetch_hourly(asset, hours=168) -> DataFrame | None` dengan aturan sumber yang sama (dipakai Fase 3).

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- Crypto selalu dalam IDR:
  1. Tokocrypto pasangan `/IDR` kalau ada.
  2. Kalau tidak ada, OHLCV harian pasangan `/USDT` dari exchange global lewat ccxt (pilih yang endpoint publiknya bisa diakses dari runner GitHub, mis. KuCoin, Gate, atau OKX; Binance sering memblokir IP AS), dikali harga `USDT/IDR` Tokocrypto.
  3. CoinGecko **tidak** dipakai untuk OHLC.
- `days` untuk crypto dibatasi 365.
- `fetch_many` mengembalikan `dict[tuple[Market, str], DataFrame]` dan daftar gagal berisi pasangan `(market, symbol)`.

**Files:** Create `hedge/data/prices.py`; Test `tests/test_prices.py` (tanpa jaringan; adapter dipalsukan dengan monkeypatch)

**Interfaces:**
- Produces:
  - `fetch_daily(asset: Asset, days: int = 400) -> pd.DataFrame | None`. IDX: yfinance `"{symbol}.JK"`; US: yfinance `symbol`; CRYPTO: ccxt `tokocrypto` pasangan `/IDR` (atau `/USDT` dikonversi), selain itu CoinGecko OHLC dalam IDR.
  - `fetch_many(assets) -> tuple[dict[str, pd.DataFrame], list[str]]` — data per simbol plus daftar simbol gagal.
  - `price_source(asset) -> str` — teks sumber untuk laporan, mis. `"Yahoo Finance (delay ±15 mnt)"`, `"Tokocrypto"`, `"CoinGecko (harga global)"`.
- Kembalikan `None` (bukan raise) untuk tabel kosong, kurang dari 60 baris, atau error jaringan. Error dicatat dengan `logging.warning`.

- [ ] **Step 1: Write failing tests:**
  - `test_empty_frame_returns_none`
  - `test_short_history_returns_none` (59 baris)
  - `test_network_error_returns_none`
  - `test_fetch_many_collects_failures` (3 aset, 1 gagal → 2 data, `failed == ["XXXX"]`)
  - `test_crypto_prefers_tokocrypto_then_coingecko`
- [ ] **Step 2: Run** `pytest tests/test_prices.py -v` → FAIL.
- [ ] **Step 3: Implement.** Kolom dinormalisasi ke huruf kecil `open high low close volume`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: adapter harga harian`

### Task 6: Daftar aset, tier, dan ketersediaan di aplikasi

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- (Tambahan dari review Fase 2–4) `crypto_listings()` mengembalikan juga status per exchange: `CryptoListings(by_symbol: dict[str, list[str]], live: dict[str, bool])`. `live[exchange] = False` berarti datanya dari CSV cadangan. Pemanggil Fase 1 cukup memakai `by_symbol`.

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- `idx_universe(cache_loader: Callable[[], list[Asset]] | None = None)`: urutan sumber situs BEI → `cache_loader` (diisi dari DB oleh Task 12) → `data/idx_manual.csv` (ikut di-commit, berisi semua kode emiten). BEI sering memblokir script, jadi file manual wajib ada.
- Mcap saham = shares outstanding × close. Shares outstanding diperbarui **mingguan** (bukan harian) dan di-cache di `assets`, supaya tidak kena batas yfinance.
- CoinGecko memakai coin ID. Kalau satu simbol cocok dengan beberapa koin, ambil yang mcap-nya terbesar, dengan pengecualian di `data/coingecko_override.csv`.
- **Pengganti aturan "semua dianggap tersedia":** kalau scraping Ajaib dan `data/us_available.csv` sama-sama gagal/kosong, pasar US **dilewati** hari itu, laporan menyebutnya, dan Telegram diberi peringatan. Tes `test_us_skipped_when_availability_unknown`.

**Files:** Create `hedge/data/universe.py`, `hedge/data/listings.py`, `data/us_available.csv`, `data/crypto_listings_manual.csv`; Test `tests/test_universe.py`

**Interfaces:**
- Consumes: `config` tier thresholds.
- Produces:
  - `idx_universe() -> list[Asset]`: semua emiten BEI dari daftar saham di situs BEI. Kalau gagal, pakai cache terakhir di DB (Task 10). Tier dari mcap.
  - `us_universe() -> list[Asset]`: S&P 500 + Nasdaq 100 + Russell 2000 (dari daftar holdings ETF publik). Buang yang harga < US$1. Tier dari mcap. Hanya simbol yang ada di `us_available()`.
  - `us_available() -> set[str]`: coba ambil daftar saham AS Ajaib dari halaman publiknya. Kalau gagal, baca `data/us_available.csv`. Kalau file kosong, semua dianggap tersedia dan `Asset.venues = ["cek Ajaib"]`.
  - `crypto_listings() -> dict[str, list[str]]`: simbol → exchange tempat listing. Tokocrypto dari `ccxt.tokocrypto().load_markets()`; FLOQ, Triv, Pintu dari halaman harga publik masing-masing. Exchange yang gagal di-scrape memakai `data/crypto_listings_manual.csv` dan namanya dicatat di daftar peringatan.
  - `crypto_universe() -> list[Asset]`: koin di `crypto_listings()`, mcap dari CoinGecko `/coins/markets`, lalu tier MAJOR/ALT/MICIN.
  - `classify_tier(market, mcap, symbol) -> Tier`

- [ ] **Step 1: Write failing tests:**
  - `test_classify_idx`: 60T → L1, 10T → L2, 1T → L3
  - `test_classify_us`: $50B → L1, $3B → L2, $500M → L3
  - `test_classify_crypto`: BTC → MAJOR, mcap $1B → ALT, $50M → MICIN
  - `test_us_penny_excluded`
  - `test_crypto_only_listed_coins`: koin yang tidak ada di 4 exchange tidak masuk
  - `test_listing_scrape_failure_uses_manual_csv_and_warns`
- [ ] **Step 2: Run** `pytest tests/test_universe.py -v` → FAIL.
- [ ] **Step 3: Implement.** Scraper per exchange dibuat sebagai fungsi terpisah (`_tokocrypto()`, `_floq()`, `_triv()`, `_pintu()`) supaya gampang diganti kalau halamannya berubah.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: universe dan listing aplikasi`

### Task 7: Pemindai

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- Signature final: `score(df, market) -> float | None` (batas likuiditas per pasar).
- `shortlist(..., open_keys: set[tuple[Market, str]])`.

**Files:** Create `hedge/analysis/scanner.py`; Test `tests/test_scanner.py`

**Interfaces:**
- Consumes: indikator (Task 2), data harga (Task 5), universe (Task 6).
- Produces:
  - `score(df) -> float | None`: `None` kalau rata-rata nilai transaksi 20 hari di bawah batas likuiditas (IDX Rp1 M/hari, US $5 juta/hari, crypto Rp500 juta/hari).
  - Komponen skor (bobot sama, masing-masing 0–1):
    - tren: close > EMA20 > EMA50
    - momentum: RSI 50–70 bernilai 1, di luar itu menurun linear
    - rasio volume: dibatasi di 3
    - breakout: close ≥ high 20 hari
  - `shortlist(assets, frames, open_symbols: set[str]) -> list[tuple[Asset, float]]`: maks 10 per pasar, maks 4 per tier, tanpa simbol yang masih punya rekomendasi menunggu/aktif.

- [ ] **Step 1: Write failing tests:** `test_illiquid_scores_none`, `test_uptrend_breakout_scores_higher_than_downtrend`, `test_shortlist_caps_10_and_4_per_tier`, `test_shortlist_skips_open_symbols`.
- [ ] **Step 2: Run** `pytest tests/test_scanner.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: pemindai dan shortlist`

### Task 8: Klien LLM dengan cadangan

**Files:** Create `hedge/agents/llm.py`; Test `tests/test_llm.py`

**Interfaces:**
- Produces: `ask_json(system: str, user: str, schema: type[BaseModel]) -> BaseModel`. Urutan: Gemini (`GEMINI_MODEL` dari env), lalu Groq (`GROQ_MODEL` dari env), keduanya dalam mode JSON. Respons divalidasi pydantic. Untuk tiap provider: satu retry kalau JSON tidak valid, pindah provider kalau kena 429/5xx. Kalau semua gagal: `raise LLMUnavailable`. Nama model diverifikasi saat membangun; jangan di-hardcode di luar default env.

- [ ] **Step 1: Write failing tests** dengan transport httpx palsu:
  - `test_valid_json_from_gemini`
  - `test_invalid_json_retries_once_then_groq`
  - `test_429_switches_to_groq`
  - `test_all_fail_raises_llm_unavailable`
- [ ] **Step 2: Run** `pytest tests/test_llm.py -v` → FAIL.
- [ ] **Step 3: Implement** dengan httpx dan REST API kedua provider. Jumlah pemanggilan per provider per run dicatat untuk laporan kuota.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: klien LLM Gemini→Groq`

### Task 9: Peran agent dan prompt

**Files:** Create `hedge/agents/roles.py`, `hedge/agents/prompts/{macro,technical,fundamental,bull,bear,cio}.md`, `hedge/analysis/fundamentals.py`, `hedge/analysis/macro.py`; Test `tests/test_roles.py`

**Interfaces:**
- Consumes: `ask_json` (Task 8), shortlist (Task 7), `compute_levels` (Task 3).
- Produces (semua skema pydantic tanpa field harga):
  - `macro_view(snapshot: dict) -> MacroView(stance: Literal["agresif","normal","bertahan"], notes: str)`. `snapshot` dari `macro.snapshot()`: IHSG, S&P 500, Nasdaq, USD/IDR, imbal hasil US10Y, BTC, dominasi BTC, masing-masing dengan perubahan 1 hari dan 5 hari, diambil via yfinance/CoinGecko.
  - `technical_views(market, items: list[dict]) -> list[TechView(symbol, style: Style, quality: int 0–10, notes)]`: **satu panggilan per pasar** untuk semua kandidat. `items` berisi ringkasan indikator, bukan seluruh candle.
  - `fundamental_views(market, items) -> list[FundView(symbol, score: int 0–10, notes, personas: dict[str, str])]`: hanya saham dengan gaya swing/investasi. `personas` berisi pendapat singkat dari kacamata `buffett`, `graham`, `lynch` dalam panggilan yang sama (tidak menambah jumlah panggilan). Data dari `fundamentals.metrics(symbol)` (yfinance: laba, pertumbuhan pendapatan, DER, PER, PBV, ROE).
  - `debate(market, items) -> list[Debate(symbol, bull: str, bear: str)]`: satu panggilan bull dan satu bear per pasar.
  - `cio_decide(market, stance, items) -> list[CioPick(symbol, conviction: int 1–10, thesis: str)]`: maks 3; stance `bertahan` → maks 1.
- Aturan alur: kandidat dengan `quality < 6` tidak ikut debat. Kandidat yang `compute_levels(...)` hasilnya `None` untuk gaya pilihan teknikal dibuang sebelum CIO. CIO hanya melihat simbol yang punya level.
- Setiap prompt meminta bahasa Indonesia dan menegaskan agent tidak boleh menyebut angka harga target.

- [ ] **Step 1: Write failing tests** dengan `ask_json` dipalsukan:
  - `test_schemas_have_no_price_fields`: tidak ada field bernama `price|entry|tp|sl|target` di skema mana pun
  - `test_low_quality_excluded_from_debate`
  - `test_cio_capped_at_3_and_1_when_bertahan`
  - `test_candidate_without_levels_never_reaches_cio`
- [ ] **Step 2: Run** `pytest tests/test_roles.py -v` → FAIL.
- [ ] **Step 3: Implement** fungsi peran, prompt (persona desk profesional, keluaran JSON), `fundamentals.metrics`, dan `macro.snapshot`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: agent makro, teknikal, fundamental, debat, CIO`

### Task 10: Skema Supabase dan akses DB

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Files tambahan:** `supabase/config.toml`.
- **Kolom tambahan `recommendations`:** `quote_ccy`, `fx_at_entry`, `fill_price`, `filled_at`, `last_price`, `last_price_at`.
- **Kolom tambahan `positions`:**
  - `status` (`aktif|tp1|ditutup`), `high_since`, `last_checked_at`, `quote_ccy`, `fx_at_entry`, `last_price`
  - `qty` dan `qty_open` selalu dalam **unit** (lembar/koin), bukan lot
  - level dibaca lewat `rec_id`
- **Isi awal `settings`:** `capital`, `sim_capital` (10000000), `monitor_heartbeat`, `last_missing_morning_alert`, `last_monitor_error_alert`.
- **RLS** aktif di semua tabel **tanpa policy** (anon key tidak bisa membaca apa pun); Python dan Edge Function memakai service key.
- **Hapus `open_sim_position` dari Python.** Posisi simulasi dibuat oleh monitor (Task 14) saat rekomendasi berstatus `aktif`.
- `open_symbols()` diganti `open_keys() -> set[tuple[Market, str]]`.
- **Tes DB benar-benar dijalankan:** `tests.yml` memasang Supabase CLI dan menjalankan `supabase start`. Tes RLS memakai `psycopg` dengan `set local role anon` → 0 baris.

**Files:** Create `supabase/migrations/0001_init.sql`, `hedge/store/db.py`; Test `tests/test_db.py` (pakai Postgres lokal dari `supabase start` di CI; dilewati kalau `SUPABASE_URL` tidak ada)

**Interfaces:**
- Produces, tabel:
  - `settings(key text pk, value jsonb)`. Isi awal: `capital = 10000000`, `sim_capital = 10000000`.
  - `assets(symbol, market, tier, name, venues text[], mcap, updated_at, pk(symbol, market))`
  - `recommendations`:
    - `id uuid pk`, `created_at`, `market`, `symbol`, `tier`, `style`, `venues text[]`
    - level: `entry_low`, `entry_high`, `sl`, `tp1`, `tp2`, `rr`, `atr`, `trail_mult`
    - penilaian: `conviction`, `risk_pct`, `thesis`, `bull`, `bear`, `sources jsonb`, `price_source`
    - status: `status text` (`menunggu|aktif|tp1|tp2|trailing|sl|kedaluwarsa|tidak_terisi`), `status_at`, `expires_at`
    - pemantauan: `high_since`, `stop_current`, `last_checked_at`
  - `positions`: `id`, `source text` (`sim|user`), `rec_id`, `symbol`, `market`, `tier`, `qty`, `entry_price`, `opened_at`, `qty_open`, `stop_current`, `tp1_hit bool`, `closed_at`, `realized_pnl`
  - `events(id, rec_id, position_id, kind, price, at, message)`
  - `runs(id, job, started_at, finished_at, ok bool, error text)`
  - `equity_snapshots(date pk, sim_equity, user_value)` — satu baris per hari
- Python: `save_assets(list[Asset])`, `open_symbols() -> set[str]`, `insert_recommendation(pick: Pick, sizing: Sizing) -> str` (mengisi `trail_mult = SL_ATR_MULT[style]`, `stop_current = sl`, `high_since = entry_high`, `status = 'menunggu'`), `open_sim_position(rec_id, sizing)`, `get_setting(key)`, `set_setting(key, value)`, `micin_exposure(source) -> float`, `sim_equity() -> float`, `run_start(job) -> int`, `run_finish(run_id, ok, error=None)`, `snapshot_equity(date)`.

- [ ] **Step 1: Write failing tests:**
  - `test_insert_and_open_symbols`
  - `test_status_check_constraint` (status tidak dikenal ditolak)
  - `test_sim_equity_start_is_10jt`
  - `test_rls_blocks_anon` (role anon → 0 baris)
- [ ] **Step 2: Run** `pytest tests/test_db.py -v` → FAIL.
- [ ] **Step 3: Implement** migrasi (dengan check constraint status) dan `db.py` memakai klien `supabase`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: skema database`

### Task 11: Telegram dan format laporan

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- Semua teks dinamis (tesis, bull, bear, catatan, nama aset) di-`html.escape` sebelum dikirim dengan `parse_mode=HTML`.
- Tes `test_thesis_with_lt_amp_is_escaped` (tesis berisi `PER < 10 & DER > 1`).

**Files:** Create `hedge/notify/telegram.py`, `hedge/report/format.py`; Test `tests/test_report.py`

**Interfaces:**
- Produces:
  - `send(text: str) -> None`: chat ID dari env `TELEGRAM_CHAT_ID`, `parse_mode=HTML`.
  - `split_message(text, limit=4096) -> list[str]`: memecah di batas baris; satu baris yang lebih panjang dari limit dipotong keras.
  - `format_pick(pick, sizing) -> str`. Baris wajib, berurutan:
    - simbol, pasar, lapis, gaya, aplikasi
    - zona masuk, TP1, TP2, SL, rasio `1:x.x`
    - skor keyakinan
    - porsi: % risiko, plus unit atau lot untuk modal saat ini, plus flag
    - tesis, Bull, Bear
    - sumber
  - `format_morning(stance, picks_by_market: dict[Market, list[(Pick, Sizing)]], failures: list[str], sim_equity: float, ai_ok: bool) -> str`. Pasar tanpa pilihan ditulis "hari ini tidak ada". Kalau `ai_ok` False: "Analisis AI tidak tersedia hari ini, jadi tidak ada rekomendasi." Ditutup baris portofolio simulasi dan daftar sumber yang gagal.
  - Format angka Indonesia: `Rp9.500`, `US$12,34`, `1:2,4`.

- [ ] **Step 1: Write failing tests:**
  - `test_split_keeps_order_and_limit` (teks 10.000 karakter → semua potongan ≤ 4096, kalau digabung sama dengan aslinya)
  - `test_empty_market_says_hari_ini_tidak_ada`
  - `test_ai_down_message`
  - `test_idr_format` (`Rp9.500`)
  - `test_lot_flag_rendered`
- [ ] **Step 2: Run** `pytest tests/test_report.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: format laporan dan kirim Telegram`

### Task 12: Pipeline laporan pagi, heartbeat, workflow

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- (Tambahan dari review Fase 2–4) `run_morning` menulis `settings.shortlist_today` = daftar `[market, symbol]` hasil `shortlist`.
- Semua workflow memakai `concurrency: {group: <nama-job>, cancel-in-progress: false}`.
- Log Actions tidak pernah mencetak modal, posisi, atau isi laporan, karena repo publik. Pengecualiannya `--dry-run` lokal.

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- Signature final: `run_morning(now, *, dry_run: bool = False)`. Kalau `dry_run`, tidak ada `send` dan tidak ada tulis DB.
- **Langkah 1** memanggil `save_assets` dan meneruskan cache DB ke `idx_universe(cache_loader=...)`.
- **Langkah 4:** `insert_recommendation` menyimpan `quote_ccy` dan `fx_at_entry`, lalu `snapshot_equity(today)`.
- **Porsi di laporan** memakai `settings.capital` dan `fx_to_idr` dari snapshot makro (`IDR=X`).
- **Cek heartbeat monitor:** kalau `settings.monitor_heartbeat` lebih tua dari 10 menit, kirim "⚠️ Monitor harga mati".
- **Tambah `.github/workflows/keepalive.yml`:** berjalan bulanan dan membuat commit kecil supaya GitHub tidak mematikan cron di repo publik yang sepi. Runbook juga menjelaskan cara mengaktifkan ulang workflow.

**Files:** Create `hedge/pipeline/morning.py`, `hedge/runlog.py`, `.github/workflows/morning.yml`; Test `tests/test_morning.py`

**Interfaces:**
- Consumes: semua task sebelumnya.
- Produces:
  - `run_morning(now: datetime) -> str`, mengembalikan teks laporan yang terkirim. Urutan:
    1. universe → `fetch_many` → `shortlist`
    2. `macro_view` → `technical_views` → `compute_levels` per gaya → `fundamental_views` → `debate` → `cio_decide`
    3. `size_position` + `apply_micin_cap`, dengan `conviction < 5` dibuang
    4. `insert_recommendation`, lalu `snapshot_equity(today)`
    5. `format_morning` → `send`
    - `expires_at` dihitung dari `config.EXPIRY`
  - `runlog.guard(job: str)`: context manager yang menulis `runs`. Kalau ada exception, kirim "⚠️ Job {job} gagal: {pesan}" ke Telegram lalu re-raise.
  - `morning.yml`: cron `30 23 * * *` (06.30 WIB) dan `workflow_dispatch`. Secrets yang dipakai: `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. Step terakhir `if: failure()` mengirim notifikasi lewat `curl` ke Telegram, untuk menangkap crash sebelum Python jalan.

- [ ] **Step 1: Write failing tests** (semua I/O dipalsukan):
  - `test_one_market_data_down_others_still_reported`: crypto gagal → laporan tetap punya IDX dan US, dan menyebut "Crypto: data gagal"
  - `test_llm_unavailable_sends_no_pick_report`: `LLMUnavailable` → laporan "Analisis AI tidak tersedia", tidak ada `insert_recommendation`
  - `test_conviction_below_5_dropped`
  - `test_guard_sends_telegram_on_exception`
  - `test_expires_at_swing_10_trading_days`
- [ ] **Step 2: Run** `pytest tests/test_morning.py -v` → FAIL.
- [ ] **Step 3: Implement** `morning.py`, `runlog.py`, `morning.yml`.
- [ ] **Step 4: Run** `pytest -v` (seluruh suite) → PASS.
- [ ] **Step 5: Commit** `feat: pipeline laporan pagi`

### Task 13: Siklus rekomendasi (TypeScript, fungsi murni)

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- `RecState.entry_price` **wajib** (diisi `fill_price` saat aktif). `step` menyetel `fill_price` dan `filled_at` saat menunggu → aktif.
- `step` memotong bar di `expires_at`: kalau `now ≥ expires_at`, kedaluwarsa diproses lebih dulu sebelum TP/SL dari bar yang datang sesudahnya.

**Files:** Create `supabase/functions/_shared/lifecycle.ts`; Test `supabase/functions/_shared/lifecycle_test.ts`

**Interfaces:**
- Produces: `step(rec: RecState, bar: {open:number, high:number, low:number, close:number}, now: Date) -> {rec: RecState, events: Event[]}`.
  - `RecState` = kolom rekomendasi/posisi yang relevan: `status`, level-level, `atr`, `trail_mult`, `high_since`, `stop_current`, `expires_at`, `entry_price?`.
  - `Event.kind` ∈ `aktif|tp1|tp2|trailing|sl|kedaluwarsa|tidak_terisi`, dengan `price`.
- Aturan:
  - **menunggu**: `bar.low ≤ entry_high` → aktif di `min(entry_high, bar.open)`. Lewat `expires_at` tanpa aktif → `tidak_terisi`.
  - **aktif / tp1**: urutan cek dalam satu bar SL dulu, lalu TP.
    - `bar.low ≤ stop_current` → keluar di `min(stop_current, bar.open)`. Jenisnya `sl` kalau belum TP1, `trailing` kalau sudah.
    - `bar.high ≥ tp1` saat aktif → status `tp1`, setengah posisi ditutup di tp1, `stop_current = entry`.
    - status `tp1` dan `bar.high ≥ tp2` → `tp2` di tp2.
  - **trailing** setelah TP1: `stop_current = max(stop_current, high_since − trail_mult·atr)`. `high_since` diperbarui tiap bar.
  - Lewat `expires_at` saat aktif/tp1 → `kedaluwarsa` di `bar.close`.

- [ ] **Step 1: Write failing tests:**
  - `menunggu → aktif saat low menyentuh zona`
  - `gap down melewati SL: keluar di open, bukan di SL`
  - `bar menyentuh TP1 dan SL bersamaan → sl`
  - `TP1 lalu SL ke harga modal`
  - `trailing naik mengikuti high dan tidak pernah turun`
  - `kedaluwarsa tanpa aktif → tidak_terisi`
  - `aktif lewat batas waktu → kedaluwarsa di close`
- [ ] **Step 2: Run** `deno test supabase/functions/_shared/lifecycle_test.ts` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: mesin siklus rekomendasi`

### Task 14: Edge Function `monitor` + pg_cron

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Files tambahan:** `supabase/functions/_shared/sizing.ts` dan `sizing_test.ts` dipindah ke sini dari Task 15. Fixture dimuat dengan `import cases from "../../../tests/fixtures/sizing_cases.json" with { type: "json" }`.
- **Kedaluwarsa** diproses tiap panggilan untuk semua rekomendasi terbuka, termasuk saat pasarnya tutup.
- **Cek "laporan pagi hilang"** memakai tanggal Asia/Jakarta, atau mencari run `morning` yang `ok` dalam 4 jam terakhir.
- **Dedup alert** disimpan di `settings` (`last_missing_morning_alert`, `last_monitor_error_alert`). Setiap panggilan menulis `settings.monitor_heartbeat`.
- **Bar harga** dalam `quote_ccy` rekomendasi; crypto memakai urutan sumber yang sama dengan Task 5. Simpan `last_price` dan `last_price_at` di rekomendasi dan posisi.
- **Posisi simulasi:**
  - dibuat saat event `aktif`, porsinya dihitung `sizePosition` dari ekuitas simulasi (bukan `settings.capital`) dengan `fill_price`
  - diperbarui dari event rekomendasinya, tanpa `step` sendiri
  - tidak pernah mengirim alert
- **Posisi user:**
  - mulai berstatus `aktif`
  - `step` dijalankan hanya untuk alert (level dari `rec_id`, harga modal dari `entry_price` posisi)
  - monitor tidak pernah mengubah `qty_open`; user sendiri yang menutup lewat `/jual`
  - kalau ada posisi user terbuka untuk sebuah `rec_id`, alert rekomendasi itu tidak dikirim (alert posisi yang dikirim)
- **Tes tambahan:**
  - `rekomendasi harian IDX kedaluwarsa walau pasar tutup`
  - `alert rekomendasi dibungkam bila ada posisi user`
  - `posisi simulasi tidak memicu alert`
  - `heartbeat ditulis tiap panggilan`

**Files:** Create `supabase/functions/_shared/{markethours.ts,prices.ts,telegram.ts,db.ts}`, `supabase/functions/monitor/index.ts`, `supabase/migrations/0002_cron.sql`; Test `supabase/functions/_shared/markethours_test.ts`, `supabase/functions/monitor/index_test.ts`

**Interfaces:**
- Consumes: `step` (Task 13), tabel (Task 10).
- Produces:
  - `isOpen(market, now: Date) -> boolean`:
    - IDX: Senin–Jumat 09.00–16.15 Asia/Jakarta
    - US: Senin–Jumat 09.30–16.00 America/New_York (DST ikut otomatis)
    - CRYPTO: selalu buka
  - `fetchBar(symbol, market, since: Date) -> Bar | null`, menggabungkan candle 1 menit sejak `since` jadi satu bar OHLC:
    - IDX/US: Yahoo chart `interval=1m`
    - crypto: klines Tokocrypto; cadangan harga CoinGecko, di mana `open=high=low=close=harga`
  - `monitor/index.ts`. Setiap panggilan:
    1. ambil rekomendasi `menunggu|aktif|tp1` dan posisi `user|sim` yang terbuka, untuk pasar yang sedang buka
    2. jalankan `step` → simpan state, tulis `events`
    3. kirim alert Telegram per event (posisi user menyebut harga belimu; rekomendasi menyebut level)
    4. perbarui posisi `sim` (realized PnL saat TP1/TP2/SL/trailing/kedaluwarsa)
    5. pukul 08.00 WIB: kalau tidak ada `runs` job `morning` yang `ok` hari ini, kirim "⚠️ Laporan pagi belum terkirim"
    6. error per simbol dicatat dan dilewati; error seluruh fungsi dikirim ke Telegram maks sekali per jam
  - `0002_cron.sql`: `cron.schedule('monitor', '* * * * *', ...)` memanggil fungsi lewat `net.http_post` dengan service key dari Vault.

- [ ] **Step 1: Write failing tests:**
  - `isOpen IDX Senin 10:00 WIB true, Sabtu false`
  - `isOpen US mengikuti DST` (Juli 20:30 WIB true, Desember 20:30 WIB false)
  - `monitor melewati pasar tutup`
  - `error satu simbol tidak menghentikan simbol lain` (fetch dipalsukan)
  - `peringatan laporan pagi hilang hanya sekali per hari`
- [ ] **Step 2: Run** `deno test supabase/functions` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: monitor harga tiap menit`

### Task 15: Bot Telegram dan `/cek`

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Webhook aman:**
  - `bot` di-deploy dengan `verify_jwt = false` (`supabase/config.toml`)
  - webhook dipasang dengan `setWebhook` + `secret_token`
  - fungsi menolak (401) request yang header `X-Telegram-Bot-Api-Secret-Token`-nya tidak cocok dengan secret `TELEGRAM_WEBHOOK_SECRET`
  - tes `request tanpa secret ditolak`
- `sizing.ts` sudah ada dari Task 14; tugas ini hanya memakainya.
- **`/cek <SIMBOL> [saham|us|crypto]`:** kalau simbol ada di lebih dari satu pasar dan argumen pasar tidak diberikan, bot bertanya "SOL yang mana: saham US atau crypto?". Tes `simbol ambigu meminta pilihan pasar`.
- `/beli` menyimpan `qty` dalam unit (`10lot` IDX = 1000 lembar).
- **Isi balasan `/cek`** berurutan:
  1. keputusan (**Layak beli / Tunggu / Hindari**) dan skor keyakinan
  2. teknikal
  3. fundamental plus pendapat persona Buffett/Graham/Lynch (saham)
  4. sikap makro
  5. Bull vs Bear
  6. level dan porsi (kalau lolos syarat RR)
  7. sumber
  - Ditutup satu baris "Aspek berita, rumor, whale on-chain, tesis, dan whitepaper aktif mulai Fase 2–3."
  - Aset yang tidak tersedia di aplikasi Andhika tetap dianalisis, tapi diberi tanda "Tidak tersedia di aplikasimu, tidak direkomendasikan".
  - Tes `test_check_unlisted_asset_marked_not_recommended`.

**Files:** Create `supabase/functions/bot/{index.ts,commands.ts}`, `hedge/pipeline/check.py`, `.github/workflows/cek.yml`; Test `supabase/functions/bot/commands_test.ts`, `tests/test_check.py`

**Interfaces:**
- Consumes: fixture `tests/fixtures/sizing_cases.json` (Task 4), tabel (Task 10), pipeline agent (Task 9), format (Task 11).
- Produces:
  - `sizePosition(...)`: TypeScript, signature dan aturan identik dengan `size_position` Task 4.
  - `parseNumber(s) -> number | null`:
    - `9.500` → 9500
    - `2,5` → 2.5
    - `10jt` / `10 juta` → 10_000_000
    - `1,5m` / `1,5 miliar` → 1_500_000_000
  - `parseCommand(text) -> Command | {error, usage}`:
    - `/modal <angka>`
    - `/beli <SIMBOL> <harga> <jumlah>[lot]`
    - `/jual <SIMBOL> <harga> [jumlah]`
    - `/cek <SIMBOL>`
    - `/posisi`: daftar posisi terbuka beserta untung/rugi dari `last_price`
    - Simbol tidak peka huruf besar/kecil.
  - `bot/index.ts`:
    - hanya menerima `TELEGRAM_CHAT_ID` milik Andhika; selain itu diabaikan
    - `/modal`: simpan `settings.capital`, balas porsi untuk rekomendasi yang masih terbuka
    - `/beli`: buat `positions(source='user')`; kalau ada rekomendasi terbuka untuk simbol itu, levelnya ikut ke posisi, kalau tidak ada, posisi dicatat tanpa alert dan bot memberi tahu; peringatkan kalau total micin > 10% modal
    - `/jual`: tutup posisi dan hitung PnL
    - `/posisi`: daftar posisi terbuka
    - `/cek`: panggil GitHub API `workflow_dispatch` untuk `cek.yml` dengan input `symbol`, lalu balas "Tim sedang menganalisis, ±2–5 menit"
  - `check.py` `run_check(symbol: str) -> str`: deteksi pasar dari simbol (akhiran `.JK` atau ada di universe IDX → IDX; di universe US → US; di listing crypto → CRYPTO), lalu jalankan alur agent Task 9 untuk satu aset. Hasilnya dikirim ke Telegram. Kalau tidak lolos level, isinya penjelasan kenapa tidak direkomendasikan. Hasil `/cek` tidak disimpan sebagai rekomendasi.

- [ ] **Step 1: Write failing tests:**
  - `sizePosition cocok dengan semua kasus sizing_cases.json`
  - `parseNumber format Indonesia` (empat contoh di atas)
  - `/beli tanpa harga → error dengan contoh pemakaian`
  - `chat asing diabaikan`
  - `test_check_unknown_symbol_reply` (Python)
- [ ] **Step 2: Run** `deno test supabase/functions` dan `pytest tests/test_check.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: bot Telegram dan /cek`

### Task 16: Runbook, deploy, dan uji asap end-to-end

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Runbook wajib memuat:**
  - deploy `bot` dengan `--no-verify-jwt` dan pasang webhook dengan `secret_token`
  - cara mengaktifkan ulang workflow GitHub yang dinonaktifkan
- `scripts/smoke.py --dry-run` memanggil `run_morning(now, dry_run=True)`.

**Files:** Create `docs/runbook.md`, `scripts/smoke.py`

**Interfaces:**
- Consumes: semua.
- Produces:
  - `docs/runbook.md` (bahasa Indonesia, langkah bernomor):
    - membuat bot Telegram (BotFather) dan mengambil chat ID
    - membuat proyek Supabase free, `supabase db push`, `supabase functions deploy monitor bot`, set secrets, menyimpan service key di Vault untuk pg_cron, set webhook Telegram ke fungsi `bot`
    - membuat kunci Gemini dan Groq
    - membuat repo publik dan mengisi GitHub Secrets
    - membuat GitHub token fine-grained khusus `actions:write` untuk `/cek`
    - cara membaca tabel `runs` dan `events`
    - tabel "kalau X rusak, lakukan Y": sumber data, kuota, scraper listing, cron
  - `scripts/smoke.py --dry-run`: menjalankan `run_morning` dengan data nyata tapi `send` dan insert DB dimatikan, lalu mencetak laporan ke stdout.

- [ ] **Step 1: Run** `python scripts/smoke.py --dry-run` dengan kunci asli → laporan tercetak, tiga pasar ada (pilihan atau "hari ini tidak ada"), tidak ada angka harga di teks keluaran AI.
- [ ] **Step 2: Deploy** sesuai runbook. Jalankan `morning.yml` lewat workflow_dispatch → pesan masuk Telegram.
- [ ] **Step 3: Uji bot:** `/modal 10jt`, `/cek BBCA`, `/cek SOL` (harus bertanya pasar), `/cek BTC crypto`, `/beli BBCA 9.500 1lot`, `/posisi`, `/jual BBCA 9.600` → semua dibalas benar.
- [ ] **Step 4: Uji monitor:** cek `events` selama satu jam pasar buka; tidak ada error di log fungsi.
- [ ] **Step 5: Commit** `docs: runbook dan uji asap`
