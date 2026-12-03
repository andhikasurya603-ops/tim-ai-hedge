# Fase 3 — On-chain & Listing: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **Prasyarat:** Fase 1 dan Fase 2 selesai, semua tes lulus, dan sudah ter-deploy.

**Goal:** Menambahkan Desk Listing & Micin (rekomendasi kilat untuk koin yang baru bisa dibeli di empat aplikasi), Cek Kesehatan Koin, pelacak dompet anomali, arus whale ke exchange, daftar smart money, Whale Tracker saham (aliran dana asing BEI, kepemilikan >1%, orang dalam AS), dan alert darurat pasar dan on-chain.

**Architecture:** Kolektor on-chain Python berjalan di GitHub Actions dan mencatat transfer token yang relevan ke `wallet_activity`, dengan kursor per kontrak. Detektor aturan (tanpa AI) menghasilkan `intel_items` berjenis `onchain` dan alert. Pemantau listing membandingkan daftar koin di empat exchange tiap 10 menit. Koin yang baru aktif menjalani rapat kilat memakai pipeline agent Fase 1–2. Alert darurat pasar (BTC anjlok, ARB) ditambahkan ke Edge Function `monitor`.

**Tech Stack:** Sama dengan Fase 1–2, ditambah:
- Etherscan API V2: satu key untuk banyak jaringan EVM; free tier dibatasi per detik dan harian, dan tidak semua jaringan termasuk.
- Helius free plan untuk Solana: 1 juta kredit/bulan, 10 RPC req/detik.
- GoPlus Token Security API: gratis.

**Spec:** `docs/superpowers/specs/2026-12-03-tim-ai-hedge-design.md` (§7 Whale Tracker, Desk Listing & Micin, Cek Kesehatan Koin; §10; §11; §3 alert darurat dan rekomendasi kilat)
**Bergantung pada:** rencana Fase 1 dan Fase 2. Semua nama Interfaces di sana tetap berlaku.

## Global Constraints

- Semua aturan Fase 1 dan Fase 2 tetap berlaku.
- **Rekomendasi kilat** hanya untuk koin yang **sudah bisa diperdagangkan** di Tokocrypto, FLOQ, Triv, atau Pintu, dan lolos Cek Kesehatan Koin. Gayanya `harian`, kedaluwarsa 24 jam, RR minimal 1:3, risiko maks 0,5%, dan ikut batas total micin 10%.
- **Deteksi on-chain berbasis aturan dengan angka di config**, bukan AI. AI hanya meringkas.
- **Anggaran API per bulan** (default, di `settings.onchain_budget`):
  - Etherscan ≤ 80% kuota harian
  - Helius ≤ 800.000 kredit/bulan
  - Kalau mendekati batas, frekuensi pemantauan diturunkan otomatis dan kamu diberi tahu.
- **Jaringan yang tidak didukung free tier** dilewati dan dicatat sebagai "tidak terpantau". Tidak ada upaya berbayar.

- **Semua workflow baru** memakai `concurrency`, step `if: failure()` ke Telegram, dan memuat secret Fase 1 plus secret barunya sendiri.
- **Repo publik:** log Actions tidak boleh mencetak modal, posisi, atau isi laporan.
- **Bagian "Amandemen review"** di awal tugas mengalahkan teks tugas itu.

## Review Focus

1. **Koin baru listing dengan riwayat harga < 60 hari** tidak bisa memakai `compute_levels` harian. Pakai level berbasis candle 1 jam; kalau riwayat 1 jam < 48 candle, tidak direkomendasikan dan alasannya disebut. Tes: Task 5.
2. **Dompet exchange, kontrak DEX, atau alamat burn salah dianggap whale atau dompet anomali.** Semua alamat itu dikecualikan lewat label (`data/exchange_wallets.csv` + kontrak pool). Tes: Task 6.
3. **Pengumuman listing yang ditarik lagi atau ditunda:** status kembali ke `diumumkan` dan tidak pernah memicu rekomendasi kilat. Tes: Task 4.
4. **Kuota Etherscan/Helius habis di tengah hari:** pemantauan turun frekuensi, peringatan dikirim sekali, dan tidak ada crash. Tes: Task 3.
5. **Koin di-delist saat kamu masih memegangnya:** alert darurat terkirim ke posisi user, dan rekomendasi terbuka ditutup sebagai `kedaluwarsa` dengan catatan delist. Tes: Task 4 dan Task 8.

---

## File Structure

```
hedge/onchain/
  contracts.py      # pemetaan koin → (chain, address) dari CoinGecko platforms
  evm.py            # Etherscan V2: transfer token per kontrak
  solana.py         # Helius: transfer SPL per mint
  labels.py         # label exchange/burn/pool + data/exchange_wallets.csv
  anomaly.py        # detektor dompet anomali & arus ke exchange
  smartmoney.py     # skor & daftar smart money
hedge/listing/
  watcher.py        # diff listing 4 exchange
  flash.py          # rapat kilat
hedge/risk/health.py  # Cek Kesehatan Koin
hedge/whale/stocks.py # aliran dana asing BEI, kepemilikan >1%, Form 4/13F ringkas
hedge/pipeline/{onchain.py,listing.py}
supabase/migrations/0004_onchain.sql
supabase/functions/monitor/index.ts  # + alert darurat pasar
data/exchange_wallets.csv
.github/workflows/{onchain.yml,listing.yml}
```

---

### Task 1: Skema on-chain dan listing

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Kolom tambahan:**
  - `listings`: `missing_runs int default 0`, `seeded bool`
  - `onchain_cursors`: `pk(chain, address_or_mint)`
  - `recommendations`: `force_exit_reason text` (nullable; diproses monitor)
- **`MARKET_ALERT` di-seed ke `settings.market_alert`** di `0004`, supaya bisa dibaca monitor TypeScript. `IDX_ARB_PCT` diganti fungsi `arb_limit(prev_close, board)` di `_shared/idx.ts` mengikuti aturan ARB BEI per rentang harga dan papan (verifikasi saat membangun).
- **`onchain_used`** memakai fungsi Postgres atomik `take_onchain(provider text, n int) returns bool`, mirip `take_budget`.

**Files:** Create `supabase/migrations/0004_onchain.sql`; Modify `hedge/store/db.py`, `hedge/config.py`; Test `tests/test_db_onchain.py`

**Interfaces:**
- Produces, tabel:
  - `token_contracts(symbol, chain, address, decimals, pk(symbol, chain))`
  - `wallets(chain, address, label` (`smart_money|anomali|tim|exchange|burn|pool|lainnya`)`, score numeric, first_seen, notes, pk(chain, address))`
  - `wallet_activity`:
    - `id`, `chain`, `address`, `symbol`, `direction` (`beli|jual|ke_exchange|dari_exchange|transfer`)
    - `amount`, `value_idr`, `tx_hash`, `at`
    - `unique(chain, tx_hash, address, symbol)`
  - `onchain_cursors(chain, address_or_mint, last_block_or_sig, updated_at)`
  - `listings`:
    - `exchange`, `symbol`, `status` (`diumumkan|aktif|delist`)
    - `announced_at`, `live_at`, `delisted_at`, `source_url`
    - `pk(exchange, symbol)`
  - `coin_health`:
    - `symbol`, `top10_pct`, `unlock_30d_pct`, `volume_24h_idr`
    - `security_flags jsonb`, `ok bool`, `reasons jsonb`, `checked_at`
    - `pk(symbol)`
- `config.py` tambahan (nilai default, dipindah ke tabel `rules` di Fase 4):
  - `HEALTH`: `top10_max = 0.50`, `unlock_30d_max = 0.05`, `volume_24h_min_idr = 500_000_000`, `security_block = ["is_honeypot","is_mintable","can_take_back_ownership","hidden_owner","is_blacklisted","transfer_pausable"]`
  - `ANOMALY`: `repeat_buys = 3`, `repeat_window_h = 24`, `repeat_min_share_of_volume = 0.01`, `fresh_wallets = 5`, `fresh_age_days = 7`, `fresh_window_h = 1`, `exchange_inflow_min_share = 0.005` (bagian dari suplai beredar)
  - `MARKET_ALERT`: `btc_drop_1h = -0.05`, `cooldown_h = 6`, `IDX_ARB_PCT` (verifikasi aturan ARB BEI terbaru saat membangun)
- `db.py`:
  - `upsert_listings`, `listing_status(exchange, symbol)`
  - `insert_activity(rows)`, `activity(symbol, since)`
  - `upsert_wallet`, `save_health`, `get_health(symbol)`

- [ ] **Step 1: Write failing tests:** `test_activity_unique_tx`, `test_listing_status_transitions_stored`, `test_health_roundtrip`.
- [ ] **Step 2: Run** `pytest tests/test_db_onchain.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest -v` → PASS.
- [ ] **Step 5: Commit** `feat: skema on-chain dan listing`

### Task 2: Pemetaan kontrak dan label alamat

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Pemetaan nama platform CoinGecko ke chain ID:** `ethereum:1`, `base:8453`, `binance-smart-chain:56`, `arbitrum-one:42161`, `polygon-pos:137`.
- **Pool DEX** diambil dari DexScreener `/latest/dex/tokens/{address}` (gratis, tanpa key) dan disimpan sebagai `wallets.label='pool'`.
- **Label `tim` diisi dari:**
  - deployer kontrak (Etherscan `getcontractcreation`)
  - creator/owner dari GoPlus
  - `data/team_wallets.csv` manual

**Files:** Create `hedge/onchain/contracts.py`, `hedge/onchain/labels.py`, `data/exchange_wallets.csv`; Test `tests/test_contracts.py`

**Interfaces:**
- Produces:
  - `refresh_contracts(symbols: list[str]) -> list[TokenContract]`: dari CoinGecko coin detail `platforms`. Ambil jaringan yang didukung saja: `ethereum`, `base`, `binance-smart-chain`, `arbitrum-one`, `polygon-pos` (Etherscan V2), dan `solana` (Helius). Koin native (BTC, ETH, SOL) tidak dipetakan.
  - `label_of(chain, address) -> str | None`: urutan sumber:
    1. tabel `wallets`
    2. `data/exchange_wallets.csv` (alamat publik exchange besar dan Indonesia; kolom `chain,address,exchange`)
    3. alamat burn standar (`0x000…dEaD`, `0x0…0`)
    4. kontrak pool DEX yang ditemukan dari data pair
  - `is_excluded(chain, address) -> bool`: True untuk label `exchange|burn|pool`.

- [ ] **Step 1: Write failing tests:** `test_native_coins_not_mapped`, `test_unsupported_chain_skipped`, `test_burn_and_exchange_excluded`.
- [ ] **Step 2: Run** `pytest tests/test_contracts.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: pemetaan kontrak dan label alamat`

### Task 3: Adapter on-chain dengan anggaran kuota

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Kursor awal** = blok sekarang dikurangi ±24 jam. Tidak pernah memindai seluruh riwayat.
- **Cadangan jaringan EVM:** kalau jaringan tidak didukung free tier Etherscan (mis. BSC/Base), pakai `eth_getLogs` di RPC publik gratis untuk event `Transfer` sebelum menandai "tidak terpantau".
- **Solana:** jangan memakai `getSignaturesForAddress(mint)`. Pantau `getTokenLargestAccounts` lalu perubahan saldo akun-akun itu. Halaman per run dibatasi, dan kredit dihitung per metode.
- **Penurunan frekuensi** dilakukan dengan cek "lewati kalau run terakhir < 60 menit" di `settings`, karena cron tetap `*/15`.

**Files:** Create `hedge/onchain/evm.py`, `hedge/onchain/solana.py`; Test `tests/test_onchain_adapters.py`

**Interfaces:**
- Produces:
  - `evm_transfers(chain_id: int, contract: str, since_block: int) -> tuple[list[Transfer], int]`: Etherscan V2 `module=account&action=tokentx&contractaddress=…`, dengan throttle 3 req/detik, paging, dan mengembalikan blok terakhir.
  - `solana_transfers(mint: str, before_sig: str | None) -> tuple[list[Transfer], str | None]`: Helius free tier, dengan penghitung kredit di `settings.onchain_used`.
  - `Transfer(chain, tx_hash, from_addr, to_addr, amount, at)`.
  - Kuota mendekati 80% → `raise QuotaNear` (pemanggil menurunkan frekuensi). Kuota habis → `raise QuotaExhausted`.
  - Respons "jaringan tidak didukung free tier" → `UnsupportedChain` (tandai kontrak "tidak terpantau").

- [ ] **Step 1: Write failing tests** (HTTP dipalsukan):
  - `test_evm_paging_and_cursor`
  - `test_free_tier_unsupported_chain_flagged`
  - `test_quota_near_raised_at_80pct`
  - `test_helius_credit_counter_persisted`
- [ ] **Step 2: Run** `pytest tests/test_onchain_adapters.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: adapter Etherscan V2 dan Helius`

### Task 4: Pemantau listing empat exchange

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Hanya exchange dengan `live[exchange] = True`** yang di-diff. Data cadangan tidak pernah memicu `delist`.
- **`missing_runs`** disimpan per baris; `delist` setelah 2 run live berturut-turut hilang.
- **Mode seed:** pertama kali sebuah exchange terlihat, semua status ditulis dengan `seeded = true` tanpa kilat dan tanpa alert.
- **Kilat** hanya kalau koin itu sebelumnya **tidak aktif di exchange mana pun** dari keempatnya. Dedup per simbol selama 24 jam.
- **Peringatan cadangan** maks sekali per 6 jam per exchange.
- **Delist:**
  - kalau koin masih aktif di exchange lain → alert ke pemegang dan `venues` diperbarui, rekomendasi tidak ditutup
  - kalau tidak ada venue tersisa → set `recommendations.force_exit_reason = 'delist'`; monitor yang menutupnya di `last_price` (event `kedaluwarsa`, pesan delist), supaya posisi simulasi ikut tertutup konsisten

**Files:** Create `hedge/listing/watcher.py`, `hedge/pipeline/listing.py`, `.github/workflows/listing.yml`; Test `tests/test_listing_watcher.py`

**Interfaces:**
- Consumes: `crypto_listings()` (Fase 1 Task 6) dan `exchange_announcements()` (Fase 2 Task 2).
- Produces:
  - `diff_listings(prev: dict, now_listed: dict, announcements) -> list[ListingChange(exchange, symbol, from_status, to_status)]`. Aturan:
    - muncul di pengumuman tapi belum ada di daftar pasar → `diumumkan`
    - ada di daftar pasar dan bisa diperdagangkan → `aktif`
    - hilang dari daftar pasar dua kali berturut-turut (dua run) → `delist`. Satu kali hilang saja dianggap gangguan scraping.
    - pengumuman ditarik → tetap `diumumkan`, tidak pernah `aktif`
  - `run_listing(now, *, dry_run=False)`:
    - simpan perubahan
    - `diumumkan` → simpan sebagai intel `fakta_resmi` saja
    - `aktif` → panggil `run_flash(symbol)` (Task 5)
    - `delist` → alert darurat ke posisi user yang memegang koin itu; rekomendasi terbuka ditutup `kedaluwarsa` dengan `events.message = 'delist'`
  - `listing.yml`: cron `*/10 * * * *`.

- [ ] **Step 1: Write failing tests:**
  - `test_announced_never_triggers_flash`
  - `test_single_missing_scrape_not_delist`
  - `test_two_missing_scrapes_delist_alerts_holder`
  - `test_withdrawn_announcement_stays_announced`
- [ ] **Step 2: Run** `pytest tests/test_listing_watcher.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: pemantau listing`

### Task 5: Cek Kesehatan Koin dan rapat kilat

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Files tambahan:** `hedge/pipeline/check.py`, `hedge/report/format.py` (seksi kesehatan di `/cek`). Candle 1 jam memakai `fetch_hourly` (Fase 1 Task 5, amandemen).
- **Signature umum:** `run_flash(market, symbol, reason: str, *, dry_run=False)`. Dipanggil dari listing maupun intel/on-chain.
- **Rekomendasi kilat selalu ber-tier `MICIN`** (risiko 0,5%, RR 1:3, ikut batas micin), sesuai spec §11 yang menggolongkan koin baru bersama micin.
- **Unlock "tidak diketahui"** tidak menggagalkan cek kesehatan, tapi ditulis di `reasons`.
- **Fase 3 selesai** → set `settings.flash_enabled = true`.

**Files:** Create `hedge/risk/health.py`, `hedge/listing/flash.py`; Modify `hedge/risk/levels.py`; Test `tests/test_health.py`, `tests/test_flash.py`

**Interfaces:**
- Produces:
  - `check_health(symbol) -> Health(ok: bool, reasons: list[str], top10_pct, unlock_30d_pct, volume_24h_idr, security_flags)`:
    - GoPlus Token Security: flag keamanan, plus daftar holder teratas (alamat yang `is_excluded` tidak dihitung)
    - unlock 30 hari dari `catalysts` (Fase 2)
    - volume 24 jam dari exchange
    - `ok` hanya kalau semua batas `HEALTH` terpenuhi. Koin native dan koin tanpa kontrak dinilai dari volume dan unlock saja.
  - `compute_levels_intraday(df_1h, market, tier) -> Levels | None`:
    - ATR dihitung dari candle 1 jam × √24 sebagai pendekatan harian
    - resistance = high tertinggi 48 candle
    - aturan lain sama dengan `compute_levels` Fase 1
    - kurang dari 48 candle → `None`
  - `run_flash(symbol, *, dry_run=False) -> str | None`:
    1. `check_health`; tidak lolos → intel saja, plus pesan singkat "Listing baru X: tidak lolos cek kesehatan (alasan)"
    2. data: candle harian kalau ≥ 60 hari (dari exchange global), selain itu candle 1 jam
    3. rapat agent ringkas: teknikal → bull/bear → CIO, maks 4 panggilan AI, job `intel`
    4. pilihan diberi `tier = MICIN` kecuali mcap ≥ batas ALT, `style = harian`, kedaluwarsa 24 jam
    5. sizing + batas micin
    6. `insert_recommendation`
    7. kirim "⚡ Rekomendasi kilat"
    - `/cek` crypto juga menampilkan hasil `check_health`.

- [ ] **Step 1: Write failing tests:**
  - `test_honeypot_flag_fails_health`
  - `test_exchange_wallets_excluded_from_top10`
  - `test_intraday_levels_need_48_candles`
  - `test_flash_rejected_by_health_sends_info_only`
  - `test_flash_respects_micin_cap`
- [ ] **Step 2: Run** `pytest tests/test_health.py tests/test_flash.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: cek kesehatan koin dan rekomendasi kilat`

### Task 6: Dompet anomali dan arus ke exchange

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Shortlist** dibaca dari `settings.shortlist_today`.
- **Pemicu kilat dari on-chain:** `akumulasi_berulang` dengan `strength` tertinggi + `smart_money` ikut membeli, untuk koin yang tersedia di aplikasimu → `run_flash(…, reason='onchain')`. Maks 2 per hari.
- `onchain.yml` memuat `ETHERSCAN_API_KEY` dan `HELIUS_API_KEY` selain secret Fase 1, dengan `concurrency` dan step `if: failure()`.
- **Cek job basi di monitor** diperluas: `onchain` dan `listing` tanpa run `ok` dalam 1 jam → peringatan.

**Files:** Create `hedge/onchain/anomaly.py`, `hedge/pipeline/onchain.py`, `.github/workflows/onchain.yml`; Test `tests/test_anomaly.py`

**Interfaces:**
- Consumes: Task 1–3, harga (Fase 1), `send`, `upsert_intel` (Fase 2).
- Produces:
  - `classify(transfers, labels) -> list[Activity]`: arah transaksi ditentukan dari label pengirim dan penerima. Pool → alamat biasa = `beli`; alamat biasa → pool = `jual`; alamat biasa → exchange = `ke_exchange`.
  - `detect(symbol, activities, volume_24h, circulating) -> list[Signal(kind, addresses, summary, strength)]`, dengan `kind`:
    - `akumulasi_berulang`: alamat yang sama membeli ≥ `repeat_buys` kali dalam `repeat_window_h` jam, total ≥ `repeat_min_share_of_volume` volume
    - `dompet_baru_serempak`: ≥ `fresh_wallets` alamat berumur < `fresh_age_days` hari membeli dalam `fresh_window_h` jam
    - `dompet_tim_bergerak`: alamat berlabel `tim` mengirim token
    - `whale_ke_exchange`: alamat non-exchange mengirim ≥ `exchange_inflow_min_share` suplai beredar ke exchange
    - Alamat `is_excluded` tidak pernah dihitung.
  - `run_onchain(now, *, dry_run=False)`:
    - memantau koin yang punya rekomendasi terbuka, posisi user, shortlist hari ini, dan koin listing baru (7 hari)
    - frekuensi: tiap 15 menit, turun ke 60 menit saat `QuotaNear`
    - sinyal disimpan sebagai intel `onchain`
    - alert intel untuk `akumulasi_berulang` dan `dompet_baru_serempak`
    - alert **darurat** untuk `dompet_tim_bergerak` dan `whale_ke_exchange` pada koin yang direkomendasikan atau dipegang
  - `onchain.yml`: cron `*/15 * * * *`.

- [ ] **Step 1: Write failing tests:**
  - `test_repeat_buys_detected`
  - `test_pool_and_exchange_not_counted_as_buyers`
  - `test_fresh_wallet_cluster_detected`
  - `test_whale_to_exchange_emergency_only_for_held_or_open`
  - `test_quota_near_reduces_frequency_and_warns_once`
- [ ] **Step 2: Run** `pytest tests/test_anomaly.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: dompet anomali dan arus ke exchange`

### Task 7: Daftar smart money

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Refresh mingguan** memakai flag dedup `settings.smart_money_refreshed_week`.
- Runbook menjelaskan bahwa daftar ini **kosong beberapa minggu pertama**, karena butuh riwayat 90 hari dan minimal 5 transaksi.

**Files:** Create `hedge/onchain/smartmoney.py`; Modify `hedge/pipeline/onchain.py`; Test `tests/test_smartmoney.py`

**Interfaces:**
- Produces:
  - `score_wallets(activities_90d, price_history) -> list[WalletScore(chain, address, trades, win_rate, realized_return)]`:
    - pasangan beli → jual FIFO per koin; harga dari candle harian
    - hanya dompet dengan ≥ 5 pasangan selesai yang dinilai
  - `refresh_smart_money(now)` (mingguan, dipanggil `run_onchain` hari Senin pertama setelah 00.00 WIB):
    - 30 dompet teratas dengan `win_rate ≥ 0,6` dan `realized_return` > 0 diberi label `smart_money`
    - dompet yang turun di bawah syarat dicabut labelnya
  - Di `run_onchain`: kalau dompet `smart_money` membeli koin yang tersedia di aplikasi Andhika → alert intel "🧠 Smart money membeli X".

- [ ] **Step 1: Write failing tests:**
  - `test_fifo_pairs_and_return`
  - `test_min_5_trades_required`
  - `test_label_removed_when_score_drops`
  - `test_smart_money_alert_only_for_listed_coins`
- [ ] **Step 2: Run** `pytest tests/test_smartmoney.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: daftar smart money`

### Task 8: Whale Tracker saham dan alert darurat pasar

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Alert suspensi hanya dari `run_intel`** (Fase 2). Monitor tidak mengirim alert suspensi, supaya tidak dobel.
- **ARB** memakai `arb_limit(prev_close, board)`.
- **13F** di `us_whale_view` hanya dari daftar manajer tetap (Fase 2 Task 2, amandemen). Kalau kosong, ditulis "tidak ada data 13F".

**Files:** Create `hedge/whale/stocks.py`; Modify `hedge/agents/roles.py`, `hedge/pipeline/morning.py`, `supabase/functions/monitor/index.ts`; Test `tests/test_whale_stocks.py`, `supabase/functions/monitor/market_alert_test.ts`

**Interfaces:**
- Produces:
  - `idx_foreign_flow(date) -> dict[str, ForeignFlow(net_value_idr, buy, sell)]`: dari ringkasan perdagangan saham harian di situs BEI (kolom foreign buy/sell; verifikasi format saat membangun). Gagal → dict kosong + peringatan.
  - `idx_whale_view(symbol) -> WhaleView`:
    - net asing 1, 5, dan 20 hari
    - lonjakan volume (rasio volume)
    - perubahan kepemilikan > 1% bulanan dari intel KSEI (Fase 2)
  - `us_whale_view(symbol) -> WhaleView`: ringkasan Form 4 (beli/jual orang dalam 90 hari, nilai bersih), dan 13D/13G serta 13F terbaru dari intel SEC (Fase 2).
  - `crypto_whale_view(symbol) -> WhaleView`: sinyal on-chain 7 hari dan aktivitas smart money.
  - Whale view masuk ke input agent teknikal dan CIO di rapat pagi, ke `/cek` (seksi "Whale"), dan ke `Reason.kind` baru `whale`.
  - `monitor` (TypeScript), alert darurat pasar:
    - BTC turun ≤ `btc_drop_1h` dalam 60 menit → "🚨 BTC turun X% dalam 1 jam", maks sekali per `cooldown_h` jam (dedup di `settings`)
    - saham IDX yang direkomendasikan atau dipegang turun sampai batas ARB → alert
    - suspensi dari intel BEI (kata kunci "suspensi", Fase 2) untuk saham yang dipegang → alert
  - Baris penutup `/cek` dihapus, karena semua aspek sudah aktif.

- [ ] **Step 1: Write failing tests:**
  - `test_foreign_flow_parse`
  - `test_foreign_flow_failure_returns_empty`
  - `test_form4_net_buy_summary`
  - `test_whale_reason_accepted_by_cio_schema`
  - Deno: `btc drop alert respects cooldown`, `arb alert only for open or held`
- [ ] **Step 2: Run** `pytest tests/test_whale_stocks.py -v && deno test supabase/functions` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: whale tracker saham dan alert darurat pasar`

### Task 9: Laporan, runbook, dan uji asap Fase 3

**Files:** Modify `hedge/report/format.py`, `docs/runbook.md`, `scripts/smoke.py`

- [ ] **Step 1:** Laporan pagi ditambah:
  - seksi **Listing & Micin**: listing baru 24 jam terakhir beserta status kesehatannya, micin terpilih
  - seksi **Whale**: maks 5 sinyal on-chain terkuat dan net asing terbesar BEI
- [ ] **Step 2:** Runbook ditambah:
  - env `ETHERSCAN_API_KEY` (key gratis; wajib mencantumkan atribusi Etherscan di README repo publik), `HELIUS_API_KEY`
  - cara memperbarui `data/exchange_wallets.csv`
  - cara menurunkan frekuensi kalau kuota habis
- [ ] **Step 3:** `scripts/smoke.py --phase 3 --dry-run` menjalankan `run_listing`, `run_onchain`, dan `check_health("PEPE")`.
- [ ] **Step 4: Run** smoke dengan kunci asli → tanpa error, sinyal tercetak (boleh kosong), dan kuota terpakai tercatat.
- [ ] **Step 5: Commit** `docs: runbook fase 3`
