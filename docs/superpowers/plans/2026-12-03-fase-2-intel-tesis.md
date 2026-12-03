# Fase 2 — Intel & Tesis: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **Prasyarat:** Fase 1 selesai, semua tes lulus, dan sudah ter-deploy.

**Goal:** Menambahkan mesin intel (keterbukaan informasi, filing SEC, berita, rumor dengan skor kredibilitas, pengumuman listing), kalender katalis, analis tokenomics & whitepaper, tesis hidup per aset, pelacak rotasi, ringkasan sore dan briefing malam. Semuanya dipakai rapat pagi, `/cek`, dan alert darurat berita.

**Architecture:** Kolektor Python berjalan tiap 30 menit di GitHub Actions (`intel.yml`), menormalkan item ke tabel `intel_items`, mencocokkan item ke aset `(market, symbol)`, lalu memberi skor. AI dipakai hemat lewat anggaran kuota harian. Tesis disimpan per aset dan diperbarui setiap ada intel baru. Rapat pagi dan `/cek` dari Fase 1 diperluas dengan input baru ini.

**Tech Stack:** Sama dengan Fase 1, ditambah `feedparser` (RSS), `pypdf` (whitepaper), `selectolax` (scraping HTML), `PyYAML`.

**Spec:** `docs/superpowers/specs/2026-12-03-tim-ai-hedge-design.md` (§7 Desk Riset & Intel, §8, §9, §3 ringkasan sore/malam dan alert darurat)
**Bergantung pada:** `docs/superpowers/plans/2026-12-03-fase-1-fondasi.md` — semua nama di blok Interfaces Fase 1 tetap berlaku.

## Global Constraints

- Semua aturan Global Constraints Fase 1 tetap berlaku.
- **Label item:** setiap item intel berlabel tepat satu dari `fakta_resmi`, `berita`, `rumor`, atau `onchain` (yang terakhir dipakai Fase 3).
  - `fakta_resmi` hanya untuk keterbukaan informasi BEI, filing SEC, dan pengumuman resmi exchange atau proyek.
- **Rumor tidak boleh jadi satu-satunya alasan** sebuah rekomendasi: `CioPick.reasons` wajib berisi minimal satu alasan yang jenisnya bukan `rumor`.
- **Setiap item punya sumber** (`source`, `source_url`) dan laporan menautkannya.
- **Pengumuman listing** yang koinnya belum bisa diperdagangkan cuma disimpan sebagai intel, tidak pernah menjadi rekomendasi.
- **Anggaran kuota AI harian** (default, bisa diubah di `settings.ai_budget`):
  - rapat pagi 40 panggilan
  - `/cek` 60 panggilan
  - intel 80 panggilan
  - ringkasan sore/malam 10 panggilan
  - Kalau habis: intel memakai skor deterministik tanpa AI, dan `/cek` membalas "Kuota analisis hari ini habis".
- **Sumber gratis tanpa kartu saja.** Sumber yang butuh akun (Reddit OAuth app, CryptoPanic) memakai akun gratis; kalau tidak tersedia, dilewati dengan peringatan.

- **Semua workflow baru** memakai `concurrency: {group: <job>, cancel-in-progress: false}`, step `if: failure()` ke Telegram, dan memuat secret Fase 1 plus secret barunya sendiri.
- **Repo publik:** log Actions tidak boleh mencetak modal, posisi, atau isi laporan.
- **Bagian "Amandemen review"** di awal tugas mengalahkan teks tugas itu.

## Review Focus

1. **Item yang sama dari banyak sumber** (berita yang sama di 5 portal) disimpan sekali per sumber. Tetap ada satu `hash` per URL yang dinormalkan, dan jumlah sumber independen dihitung dari judul yang mirip. Alert tidak boleh terkirim berkali-kali. Tes: Task 3 dan Task 5.
2. **Simbol salah cocok:** kata "ADRO" di judul berita saham Indo jangan dicocokkan ke koin crypto; "SOL" di berita crypto jangan ke saham US. Pencocokan memakai konteks sumber (pasar sumber) lebih dulu. Tes: Task 3.
3. **Whitepaper rusak atau raksasa** (PDF hasil scan, 200 halaman, link mati): dipotong ke batas token, gagal dicatat, dan analis tokenomics tetap jalan dari data CoinGecko. Tes: Task 7.
4. **Situs BEI memblokir scraper:** kolektor gagal tanpa menjatuhkan job lain, mencatat ke `runs`, dan mengirim peringatan maksimal sekali per 6 jam. Tes: Task 2.
5. **Tesis gugur di tengah malam:** pemeriksaan syarat gugur berjalan di job intel, dan alert dikirim sekali per syarat per aset. Tes: Task 8.

---

## File Structure

```
hedge/intel/
  sources.py        # muat data/sources.yaml (daftar RSS, subreddit, kanal Telegram, prior reputasi)
  normalize.py      # IntelItem, hash, pencocokan simbol
  official.py       # BEI keterbukaan informasi & pengumuman, KSEI >1%, SEC EDGAR, pengumuman exchange
  news.py           # RSS, Reddit, Telegram publik (t.me/s/), berita crypto
  credibility.py    # skor rumor deterministik
  importance.py     # penilaian AI batch (ringkas + penting/tidak)
  catalysts.py      # kalender katalis
  rotation.py       # rotasi sektor & narasi
hedge/agents/
  budget.py         # anggaran kuota AI
  tokenomics.py     # analis tokenomics & whitepaper
  thesis.py         # penjaga tesis
hedge/pipeline/
  intel.py          # job intel 30 menit
  evening.py        # ringkasan sore & briefing malam
supabase/migrations/0003_intel.sql
data/sources.yaml, data/macro_calendar.csv
.github/workflows/{intel.yml,evening.yml}
supabase/functions/bot/commands.ts   # + /tesis
```

---

### Task 1: Skema intel dan anggaran kuota AI

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **`intel_items` ditambah kolom:**
  - `direction` (`positif|negatif|netral`, nullable)
  - `data jsonb` (angka terstruktur, mis. nilai transaksi Form 4, perubahan kepemilikan KSEI)
  - `story_id uuid` (klaster cerita yang sama)
- **Tabel penghubung `intel_assets(intel_id, market, symbol, pk(intel_id, market, symbol))`.** Kolom `market/symbol` di `intel_items` dihapus. `intel_for` membaca lewat tabel ini.
- **`catalysts` ditambah `data jsonb`** (untuk unlock: `amount`, `pct_circ`).
- **Tabel `tokenomics_cache(symbol pk, view jsonb, at)`** untuk cache tokenomics (bukan `theses`).
- **Anggaran kuota:**
  - Fungsi Postgres `take_budget(job text, n int) returns bool` di `0003`: atomik, dengan reset tanggal Asia/Jakarta di dalam fungsi. `budget.take` memanggilnya lewat `.rpc()`.
  - `ai_used` juga mencatat token per provider per hari.
- **Penyaluran nama job:** lewat contextvar, bukan parameter. Pipeline membungkus kerjanya dengan `with budget.job("morning"):`, `ask_json` membaca contextvar itu, dan signature fungsi peran Fase 1 tidak berubah.
  - Retry JSON ikut dihitung ke anggaran.
  - `BudgetExhausted` **bukan** subclass `LLMUnavailable`.
- **Cadangan anggaran CIO:** 6 panggilan pertama dari anggaran `morning` dicadangkan untuk CIO (`take_budget('morning_cio', …)` terpisah, default 6).

**Files:** Create `supabase/migrations/0003_intel.sql`, `hedge/agents/budget.py`; Modify `hedge/agents/llm.py`, `hedge/store/db.py`; Test `tests/test_budget.py`, `tests/test_db_intel.py`

**Interfaces:**
- Produces, tabel:
  - `intel_items`:
    - `id`, `kind` (`fakta_resmi|berita|rumor|onchain`), `market`, `symbol` (nullable), `source`, `source_market`, `source_url`, `hash unique`
    - `title`, `summary`, `published_at`, `fetched_at`
    - penilaian: `credibility numeric` (0–1, nullable), `independent_sources int`, `importance` (`rendah|sedang|tinggi`, nullable), `alerted bool`
  - `theses`: `market`, `symbol`, `version int`, `body jsonb`, `invalidation jsonb`, `updated_at`, `pk(market, symbol)`
  - `thesis_history`: `id`, `market`, `symbol`, `version`, `body`, `change_reason`, `sources jsonb`, `at`
  - `catalysts`: `id`, `date`, `market`, `symbol` (nullable), `kind` (`laporan_keuangan|dividen|rups|ipo|listing|unlock|fomc|inflasi|lainnya`), `title`, `source_url`, `unique(date, market, symbol, kind, title)`
  - `source_reputation`: `source pk`, `prior numeric`, `hits int`, `misses int`
  - `settings` baru:
    - `ai_budget` = `{"morning":40,"cek":60,"intel":80,"evening":10}`
    - `ai_used` = `{"date": ..., "morning":0, ...}`
- `budget.take(job: str, n: int = 1) -> bool`: atomik (`update ... returning`); reset otomatis saat tanggal Asia/Jakarta berganti.
- `ask_json(..., job: str)`: parameter `job` wajib mulai sekarang. Kalau `budget.take(job)` False → `raise BudgetExhausted`. Semua pemanggil Fase 1 diperbarui: `run_morning` memakai `"morning"`, `run_check` memakai `"cek"`.
- `db.py`:
  - `upsert_intel(items) -> list[IntelItem]` (hanya item baru)
  - `intel_for(market, symbol, days=7)`, `mark_alerted(ids)`
  - `get_thesis` / `save_thesis(market, symbol, body, invalidation, reason, sources)`
  - `upsert_catalysts`, `catalysts_between(d1, d2, keys=None)`

- [ ] **Step 1: Write failing tests:**
  - `test_budget_blocks_after_limit`
  - `test_budget_resets_on_new_jakarta_day` (23.59 WIB → 00.01 WIB)
  - `test_ask_json_raises_budget_exhausted`
  - `test_upsert_intel_dedupes_by_hash`
  - `test_save_thesis_increments_version_and_history`
- [ ] **Step 2: Run** `pytest tests/test_budget.py tests/test_db_intel.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest -v` (seluruh suite, termasuk Fase 1) → PASS.
- [ ] **Step 5: Commit** `feat: skema intel dan anggaran kuota AI`

### Task 2: Kolektor sumber resmi

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **SEC:**
  - Ticker dipetakan ke CIK lewat `company_tickers.json` (cache mingguan).
  - Scan per CIK **hanya** untuk aset dengan rekomendasi/posisi terbuka, `settings.shortlist_today`, dan aset yang punya tesis.
  - Cakupan luas 8-K dan Form 4 diambil dari feed EDGAR "current filings".
  - Nama form diverifikasi saat membangun; terima `SC 13D`/`SC 13G` maupun `SCHEDULE 13D`/`SCHEDULE 13G` (+`/A`).
  - **13F** hanya dari daftar CIK manajer tetap di `data/sec_13f_managers.csv`, dicek per kuartal.
  - XML Form 4 diurai ke `data` (kode transaksi, jumlah, harga, nilai).
- **KSEI >1%:** perubahan kepemilikan disimpan di `data` (pemegang, persen sebelum dan sesudah).
- **Keterbukaan informasi dan pengumuman hanya dari sumber resmi BEI.** Berita media **tidak pernah** dipakai sebagai pengganti (permintaan Andhika). Situs BEI sering memblokir request dari IP cloud, jadi urutannya:
  1. Endpoint JSON yang dipakai halaman keterbukaan informasi dan pengumuman BEI (`idx.co.id`, juga domain `idx.id`), dengan header browser biasa dan jeda antar-request, dari runner GitHub.
  2. Halaman HTML-nya, dari runner yang sama.
  3. Request yang sama lewat relai gratis di jaringan lain: Supabase Edge Function `idx-relay`, lalu Cloudflare Worker gratis (tanpa kartu). Relai hanya meneruskan request ke domain BEI yang ada di daftar putih dan butuh header rahasia.
  4. Portal transparansi resmi BEI (`transparency.idx.co.id`) untuk data yang tersedia di sana.
  5. Kalau semua jalur diblokir: tidak ada data pengganti. Peringatan Telegram maks sekali per 6 jam, dan kolektor terus mencoba tiap 30 menit.
- **Isi ulang otomatis:** setiap berhasil tersambung lagi, kolektor menarik item sejak keberhasilan terakhir (maks 7 hari ke belakang), jadi item yang tertunda tidak hilang.
- **Kolektor lokal opsional:** `python -m hedge.intel.official --backfill` bisa dijalankan dari laptop Andhika (IP rumahan) kalau semua jalur cloud diblokir lama. Ini cadangan manual saja; sistem tidak bergantung pada laptop.
- **Semua item dari jalur ini berlabel `fakta_resmi`** dan menautkan URL dokumen asli di BEI.
- **Tes:**
  - `test_idx_never_falls_back_to_media`
  - `test_idx_relay_rejects_non_whitelisted_domain`
  - `test_idx_backfill_since_last_success`

**Files:** Create `hedge/intel/normalize.py`, `hedge/intel/official.py`; Test `tests/test_official.py` (HTML/JSON contoh disimpan di `tests/fixtures/official/`)

**Interfaces:**
- Produces:
  - `IntelItem` (pydantic) dengan field sesuai tabel `intel_items`; `make_hash(url) -> str` (URL dinormalkan: tanpa query pelacak, huruf kecil host).
  - `idx_disclosures(since) -> list[IntelItem]`: keterbukaan informasi emiten dan pengumuman BEI (`idx.co.id/id/berita/pengumuman/`), termasuk:
    - informasi kepemilikan saham di atas 1% dari KSEI (bulanan)
    - pengumuman suspensi
    - `kind=fakta_resmi`, `market=IDX`, simbol dari kode emiten di item
  - `sec_filings(tickers: set[str], since) -> list[IntelItem]`:
    - SEC EDGAR submissions JSON per CIK; jenis 8-K, 4, SC 13D, SC 13G, 13F-HR
    - header `User-Agent` berisi nama dan email (env `SEC_USER_AGENT`)
    - throttle ≤ 10 request/detik
  - `exchange_announcements(since) -> list[IntelItem]`: halaman pengumuman Tokocrypto, FLOQ, Triv, Pintu, plus satu exchange global besar. `kind=fakta_resmi`, `market=CRYPTO`.
  - Setiap fungsi: error jaringan atau blokir → kembalikan `[]`, catat warning, dan laporkan lewat `runlog` (peringatan Telegram maks sekali per 6 jam per sumber, dedup di `settings`).

- [ ] **Step 1: Write failing tests:**
  - `test_idx_disclosure_parses_code_and_title`
  - `test_sec_filing_maps_form4_to_ticker`
  - `test_sec_user_agent_required`
  - `test_blocked_source_returns_empty_and_warns_once_per_6h`
  - `test_hash_strips_tracking_params`
- [ ] **Step 2: Run** `pytest tests/test_official.py -v` → FAIL.
- [ ] **Step 3: Implement.** Parser tiap sumber ditulis sebagai fungsi kecil supaya gampang diganti kalau situsnya berubah.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: kolektor keterbukaan informasi, SEC, pengumuman exchange`

### Task 3: Kolektor berita dan rumor + pencocokan simbol

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- `default_kind` boleh `fakta_resmi` untuk feed resmi proyek/exchange yang masuk daftar putih di `sources.yaml`.
- `IntelItem.source` = `id` dari `sources.yaml`. `source_reputation` di-seed dari `prior`.
- **Klaster cerita:** item baru dibandingkan dengan item 48 jam terakhir di DB (bukan cuma batch saat ini). Item mirip memakai `story_id` yang sama. `independent_sources` dihitung per `story_id`.

**Files:** Create `hedge/intel/sources.py`, `hedge/intel/news.py`, `data/sources.yaml`; Modify `hedge/intel/normalize.py`; Test `tests/test_news.py`, `tests/test_matching.py`

**Interfaces:**
- Produces:
  - `data/sources.yaml`: daftar sumber, masing-masing dengan field `id`, `type` (`rss|reddit|telegram_public|cryptopanic`), `url` atau `name`, `market`, `default_kind` (`berita|rumor`), dan `prior` (0–1). Isi awal:
    - RSS media keuangan Indonesia, AS, dan crypto
    - subreddit saham dan crypto
    - kanal Telegram publik (dibaca lewat `https://t.me/s/<kanal>`, tanpa akun)
    - CryptoPanic API gratis kalau env `CRYPTOPANIC_TOKEN` ada
    - Forum dan media sosial yang isinya spekulasi berlabel `default_kind: rumor`.
  - `fetch_news(since) -> list[IntelItem]`. Reddit memakai OAuth app gratis (env `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`); kalau env kosong, sumber Reddit dilewati.
  - `match_symbols(item, universe_by_market) -> list[tuple[Market, str]]`:
    - pasar sumber didahulukan
    - kode saham/simbol harus muncul sebagai token utuh huruf besar, atau nama perusahaan/koin cocok penuh
    - simbol pendek (≤ 3 huruf) wajib disertai nama atau `$SIMBOL`
  - `group_independent(items) -> dict[hash, int]`: jumlah sumber berbeda yang judulnya mirip (rasio kemiripan ≥ 0,8 setelah normalisasi) dalam 48 jam.

- [ ] **Step 1: Write failing tests:**
  - `test_rss_item_normalized`
  - `test_reddit_skipped_without_credentials`
  - `test_telegram_public_preview_parsed`
  - `test_adro_in_idx_news_not_matched_to_crypto`
  - `test_sol_needs_context`
  - `test_same_story_five_sources_counted_independent_5`
- [ ] **Step 2: Run** `pytest tests/test_news.py tests/test_matching.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: kolektor berita dan rumor`

### Task 4: Skor kredibilitas rumor dan penilaian penting

**Files:** Create `hedge/intel/credibility.py`, `hedge/intel/importance.py`; Test `tests/test_credibility.py`, `tests/test_importance.py`

**Interfaces:**
- Produces:
  - `credibility(source_rep: float, independent_sources: int, market_confirms: bool, official_followup: bool) -> float` dengan rumus tetap:
    `0.35·source_rep + 0.25·min(independent_sources, 5)/5 + 0.25·(1 if market_confirms else 0) + 0.15·(1 if official_followup else 0)`, dibatasi 0–1.
    - `source_rep = (prior·5 + hits) / (5 + hits + misses)`
    - `market_confirms` = volume aset hari itu ≥ 2× rata-rata 20 hari, atau harga bergerak ≥ 2 ATR searah isi rumor
  - `assess(items: list[IntelItem]) -> list[Assessment(hash, summary_id: str, importance, direction: Literal["positif","negatif","netral"])]`: satu panggilan AI per maksimal 20 item, job `intel`. Kalau `BudgetExhausted` → importance memakai aturan kata kunci (suspensi, gagal bayar, akuisisi, delist, hack → `tinggi`).

- [ ] **Step 1: Write failing tests:**
  - `test_credibility_formula_examples`: prior 0,5, 0 hits/misses, 1 sumber, tanpa konfirmasi → 0,225
  - `test_credibility_capped_at_1`
  - `test_assess_batches_20`
  - `test_assess_keyword_fallback_on_budget_exhausted`
- [ ] **Step 2: Run** `pytest tests/test_credibility.py tests/test_importance.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: skor kredibilitas dan penilaian penting`

### Task 5: Job intel 30 menit dan alert darurat berita

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Alert darurat** juga untuk `berita` ber-importance `tinggi` tentang aset yang dipegang atau direkomendasikan. Dedup alert per `(story_id, market, symbol)`.
- **Alert intel (bukan darurat):**
  - rumor baru dengan `credibility ≥ 0,7` tentang aset mana pun di universe aplikasimu
  - maks 10 per hari, dedup per `story_id`
- **Pemicu kilat dari intel:** `fakta_resmi` + `tinggi` + `positif` untuk aset yang tersedia di aplikasimu → panggil `run_flash(market, symbol, reason)`. Fungsi ini didefinisikan di Fase 3 Task 5; **sebelum Fase 3 selesai, pemicu ini dinonaktifkan lewat flag `settings.flash_enabled = false`.**
- **Pembaruan tesis:** aset yang sudah punya tesis dan mendapat intel baru dengan importance ≥ `sedang` → `update_thesis` (anggaran `intel`).
- **Kursor:** `since = intel_cursor − 6 jam`; duplikat dibuang lewat hash.
- **Monitor (TypeScript) diperluas** dengan cek job basi. Kalau tidak ada run `ok`:
  - `intel` dalam 2 jam
  - `evening` setelah jadwalnya + 1 jam
  - `weekly` setelah Minggu 20.00 WIB

  → peringatan Telegram, dedup di `settings`.
- `intel.yml` memuat env `SEC_USER_AGENT`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `CRYPTOPANIC_TOKEN` selain secret Fase 1, dengan `concurrency`.

**Files:** Create `hedge/pipeline/intel.py`, `.github/workflows/intel.yml`; Test `tests/test_intel_job.py`

**Interfaces:**
- Consumes: Task 1–4, `open_keys()` dan posisi user terbuka (Fase 1), `send`, `runlog.guard`.
- Produces: `run_intel(now, *, dry_run=False) -> IntelRunResult(new: int, alerts: int, failures: list[str])`. Urutannya:
  1. kumpulkan dari `official` dan `news` sejak `settings.intel_cursor`
  2. cocokkan simbol, hitung sumber independen dan kredibilitas, nilai kepentingan dengan `assess`
  3. `upsert_intel`
  4. kirim alert darurat untuk item baru yang memenuhi tiga syarat: `importance = tinggi`, menyangkut aset dengan rekomendasi terbuka atau posisi user terbuka, dan berlabel `fakta_resmi` atau rumor dengan `credibility ≥ 0,6`
     - format alert: "🚨 [Fakta resmi/Rumor 0,72] BBCA — judul — ringkasan — link"
     - item diberi `mark_alerted`
  5. panggil pemeriksaan syarat gugur tesis (Task 8)
  6. perbarui `settings.intel_cursor`
- `intel.yml`: cron `*/30 * * * *` dan `workflow_dispatch`, dengan step `if: failure()` yang mengirim notifikasi ke Telegram.

- [ ] **Step 1: Write failing tests:**
  - `test_alert_only_for_open_or_held_assets`
  - `test_low_credibility_rumor_not_alerted`
  - `test_no_duplicate_alert_same_story`
  - `test_one_collector_down_others_continue`
- [ ] **Step 2: Run** `pytest tests/test_intel_job.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: job intel dan alert darurat berita`

### Task 6: Kalender katalis dan pelacak rotasi

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Unlock disimpan** dengan `data = {amount, pct_circ}`.
- **Kalau data unlock tidak tersedia gratis**, unlock dicatat "tidak diketahui" (bukan nol), dan pemakainya memperlakukannya sebagai tidak diketahui.

**Files:** Create `hedge/intel/catalysts.py`, `hedge/intel/rotation.py`, `data/macro_calendar.csv`; Test `tests/test_catalysts.py`, `tests/test_rotation.py`

**Interfaces:**
- Produces:
  - `collect_catalysts(today, horizon_days=30) -> list[Catalyst]`, dari:
    - jadwal laporan keuangan dan dividen (yfinance calendar untuk US/IDX)
    - aksi korporasi dari keterbukaan informasi (Task 2; kata kunci: dividen, RUPS, right issue, stock split, cum date)
    - FOMC dan data inflasi AS/Indonesia dari `data/macro_calendar.csv` (diisi manual setahun sekali)
    - token unlock dari dataset emissions DefiLlama yang terbuka (cek endpoint saat membangun)
    - listing dari pengumuman exchange
  - `rotation_snapshot() -> RotationView`:
    - sektor IDX dari indeks sektoral BEI di yfinance; sektor US dari ETF sektor (XLK, XLF, XLE, XLV, XLY, XLP, XLI, XLB, XLU, XLRE, XLC)
    - narasi crypto dari kategori CoinGecko (perubahan kapitalisasi 7 hari)
    - masing-masing diurutkan berdasar kinerja relatif 5 dan 20 hari
    - tanpa AI

- [ ] **Step 1: Write failing tests:**
  - `test_macro_calendar_csv_loaded`
  - `test_dividend_keyword_creates_catalyst`
  - `test_unlock_mapped_to_listed_coin_only`
  - `test_rotation_ranks_by_relative_strength`
- [ ] **Step 2: Run** `pytest tests/test_catalysts.py tests/test_rotation.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: kalender katalis dan rotasi`

### Task 7: Analis tokenomics dan whitepaper

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Whitepaper dipotong ke ±20.000 karakter**, dengan bagian tokenomics/allocation/vesting didahulukan.
- **Cache** di tabel `tokenomics_cache`, bukan di `theses`.
- **Di rapat pagi**, tokenomics hanya untuk maks 5 kandidat crypto teratas, dan dipanggil setelah anggaran CIO dicadangkan.

**Files:** Create `hedge/agents/tokenomics.py`, `hedge/agents/prompts/tokenomics.md`; Test `tests/test_tokenomics.py`

**Interfaces:**
- Produces: `tokenomics_view(symbol: str, *, job: str) -> TokenomicsView`.
  - Skema `TokenomicsView`:
    - `utility`, `supply_notes`, `distribution`, `team`, `audit`, `red_flags: list[str]`, `score: int 0–10`
    - `data` (dict angka dari CoinGecko: circulating, total, max supply, FDV/mcap)
    - `whitepaper_used: bool`
  - Angka suplai **diambil dari CoinGecko**, bukan dari AI.
  - Whitepaper:
    - URL dari CoinGecko `links.whitepaper`
    - PDF dibaca dengan `pypdf`, HTML dengan `selectolax`
    - dipotong ke 60.000 karakter pertama, plus bagian berjudul tokenomics/allocation/vesting kalau ditemukan
  - Hasil di-cache di `theses.body.tokenomics` selama 30 hari.
  - Whitepaper gagal → `whitepaper_used=False`, analisis tetap jalan dari data.

- [ ] **Step 1: Write failing tests:**
  - `test_supply_numbers_come_from_data_not_ai`
  - `test_dead_whitepaper_link_still_returns_view`
  - `test_long_pdf_truncated_to_limit`
  - `test_cache_used_within_30_days`
- [ ] **Step 2: Run** `pytest tests/test_tokenomics.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: analis tokenomics dan whitepaper`

### Task 8: Penjaga tesis dan syarat gugur

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- `run_check` juga memanggil `update_thesis` (anggaran `cek`), jadi `/cek` selalu membuat atau memperbarui tesis.
- Aset shortlist **tidak** dibuatkan tesis otomatis (hemat kuota). Ini penyimpangan sadar dari spec §9 dan dicatat di runbook.

**Files:** Create `hedge/agents/thesis.py`, `hedge/agents/prompts/thesis.md`; Modify `supabase/functions/bot/commands.ts`, `supabase/functions/bot/index.ts`; Test `tests/test_thesis.py`, `supabase/functions/bot/commands_test.ts`

**Interfaces:**
- Produces:
  - `update_thesis(market, symbol, inputs: ThesisInputs, *, job) -> Thesis`. `ThesisInputs` berisi pandangan teknikal/fundamental/tokenomics, intel 7 hari, dan katalis.
  - Skema `Thesis`:
    - `story`, `catalysts: list[str]`, `risks: list[str]`
    - `invalidation: list[Rule]`
    - `sources: list[str]`
  - `Rule.kind` ∈ `laba_turun_2q | unlock_besar | intel_negatif_resmi | harga_tutup_di_bawah | lainnya`, dengan `params` (mis. `{"level_from":"sl"}` — level diambil dari rekomendasi, bukan angka dari AI).
  - `check_invalidations(now) -> list[Trigger]`: mengevaluasi rule yang bisa dicek mesin untuk aset dengan rekomendasi/posisi terbuka. Rule `lainnya` hanya ditampilkan, tidak dievaluasi. Setiap trigger dikirim sekali (dedup di `thesis_history` dengan `change_reason = 'gugur:<rule>'`).
  - Bot: `/tesis <SIMBOL> [pasar]` membalas tesis terbaru dari tabel `theses` (Edge Function membaca DB). Kalau belum ada: "Belum ada tesis. Coba /cek <SIMBOL> dulu."

- [ ] **Step 1: Write failing tests:**
  - `test_thesis_saved_with_version_and_sources`
  - `test_unlock_rule_triggers_once`
  - `test_lainnya_rule_not_evaluated`
  - `test_ai_cannot_set_price_levels` (skema tanpa field harga)
  - Deno: `/tesis tanpa data membalas saran /cek`
- [ ] **Step 2: Run** `pytest tests/test_thesis.py -v && deno test supabase/functions` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: penjaga tesis dan /tesis`

### Task 9: Integrasi ke rapat pagi dan `/cek`

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Validasi "rumor saja"** dijalankan **setelah** parsing: pick yang melanggar dibuang satu per satu, bukan seluruh respons CIO ditolak.
- **`/cek` saat `BudgetExhausted`** membalas "Kuota analisis hari ini habis, coba lagi besok setelah 07.00 WIB" dan tetap menampilkan bagian yang tidak butuh AI (level, data, intel tersimpan). Tes `test_check_budget_exhausted_message`.

**Files:** Modify `hedge/agents/roles.py`, `hedge/pipeline/morning.py`, `hedge/pipeline/check.py`, `hedge/report/format.py`, prompt terkait; Test `tests/test_morning_intel.py`, `tests/test_check_intel.py`

**Interfaces:**
- Consumes: Task 1–8.
- Produces:
  - **Input baru agent:**
    - teknikal/fundamental menerima ringkasan intel 7 hari, katalis 14 hari, dan rotasi
    - fundamental crypto memakai `tokenomics_view`
    - makro menerima rotasi dan katalis makro
  - **`CioPick` diperluas:** `reasons: list[Reason(kind: Literal["teknikal","fundamental","tokenomics","katalis","fakta_resmi","berita","rumor","makro"], ref: str)]`. Validasi pydantic menolak pick yang semua reason-nya `rumor`.
  - **Setelah CIO memilih:** panggil `update_thesis` untuk tiap pilihan.
  - **Laporan pagi:** tambah seksi "Katalis 7 hari ke depan" dan "Rotasi". Tiap pilihan menautkan maksimal 3 intel teratas.
  - **`/cek`:** tambah seksi Berita & keterbukaan informasi, Rumor (dengan skor), Katalis, Tokenomics & whitepaper (crypto), dan Tesis. Baris penutup diganti "Aspek whale on-chain dan kesehatan koin aktif mulai Fase 3."
  - **`BudgetExhausted` di tengah rapat pagi:** laporan terkirim dengan hasil yang sudah ada, ditambah catatan "kuota AI habis".

- [ ] **Step 1: Write failing tests:**
  - `test_rumor_only_pick_rejected`
  - `test_report_has_catalyst_and_rotation_sections`
  - `test_check_crypto_includes_tokenomics`
  - `test_budget_exhausted_midway_still_sends_report`
- [ ] **Step 2: Run** `pytest tests/test_morning_intel.py tests/test_check_intel.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest -v` → PASS.
- [ ] **Step 5: Commit** `feat: intel dan tesis masuk rapat pagi dan /cek`

### Task 10: Ringkasan sore dan briefing malam

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **`evening.yml`** memilih mode dari `github.event.schedule` (`30 9 * * 1-5` → sore, `0 13 * * *` → malam), plus input `mode` untuk `workflow_dispatch`. Workflow punya step `if: failure()` ke Telegram dan `concurrency`.
- **Ringkasan sore dilewati** kalau candle harian IHSG hari itu tidak ada (hari libur bursa).

**Files:** Create `hedge/pipeline/evening.py`, `.github/workflows/evening.yml`; Test `tests/test_evening.py`

**Interfaces:**
- Produces:
  - `run_afternoon(now, *, dry_run=False) -> str` (±16.30 WIB, hari bursa):
    - IHSG dan sektor hari itu
    - status rekomendasi saham Indo yang terbuka
    - keterbukaan informasi penting hari itu (maks 10, urut importance)
    - katalis besok
  - `run_night(now, *, dry_run=False) -> str` (±20.00 WIB):
    - futures/pre-market indeks US (ES=F, NQ=F)
    - rekomendasi US yang terbuka dan intel US penting
    - kabar crypto 12 jam terakhir dan status rekomendasi crypto
  - Maks 1 panggilan AI per ringkasan (job `evening`) untuk paragraf pembuka. Kalau kuota habis, paragraf itu dilewati.
  - `evening.yml`: cron `30 9 * * 1-5` (16.30 WIB) dan `0 13 * * *` (20.00 WIB).

- [ ] **Step 1: Write failing tests:**
  - `test_afternoon_skips_weekend`
  - `test_night_lists_open_us_and_crypto`
  - `test_no_ai_paragraph_when_budget_exhausted`
- [ ] **Step 2: Run** `pytest tests/test_evening.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: ringkasan sore dan briefing malam`

### Task 11: Runbook dan uji asap Fase 2

**Files:** Modify `docs/runbook.md`, `scripts/smoke.py`

- [ ] **Step 1:** Runbook ditambah:
  - env baru: `SEC_USER_AGENT`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `CRYPTOPANIC_TOKEN` (opsional)
  - cara membuat Reddit app gratis
  - cara menambah atau menghapus sumber di `data/sources.yaml`
  - cara mengisi `data/macro_calendar.csv` tiap Januari
  - tabel "kalau X rusak": kolektor BEI, SEC, RSS, kuota
- [ ] **Step 2:** `scripts/smoke.py --phase 2 --dry-run` menjalankan `run_intel`, `run_afternoon`, dan `run_night` dalam mode kering, lalu mencetak hasilnya.
- [ ] **Step 3: Run** smoke dengan kunci asli → item intel terkumpul dari minimal 3 jenis sumber, satu ringkasan sore tercetak.
- [ ] **Step 4: Deploy** workflow baru, lalu jalankan `/cek BBCA` dan `/cek ETH crypto` → seksi baru muncul.
- [ ] **Step 5: Commit** `docs: runbook fase 2`
