# Fase 4 — Penyempurnaan: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. **Prasyarat:** Fase 1–3 selesai, semua tes lulus, dan sudah ter-deploy.

**Goal:** Tim belajar dari hasilnya sendiri. Kontribusi tiap agent dicatat dan dinilai. Auditor mingguan membedah kekalahan dan mengusulkan perubahan aturan. Backtester menguji usulan itu ke data historis, lalu Andhika menyetujui atau menolak lewat tombol Telegram. Rapor mingguan juga menilai disiplin jurnal dan memperbarui reputasi sumber rumor.

**Architecture:**
- Semua angka yang bisa disetel pindah dari konstanta `config.py` ke tabel `rules` yang berversi. `config.py` tinggal jadi nilai default.
- Setiap rekomendasi menyimpan versi aturan yang dipakai.
- Siklus rekomendasi diport ke Python, dengan fixture paritas yang sama dengan TypeScript, supaya backtest memakai logika yang identik dengan monitor.
- Auditor (AI) hanya boleh mengusulkan perubahan pada daftar parameter yang diizinkan.

**Tech Stack:** Sama dengan Fase 1–3, ditambah `matplotlib` (grafik PNG untuk rapor Telegram).

**Spec:** `docs/superpowers/specs/2026-12-03-tim-ai-hedge-design.md` (§7 Desk Risiko: Auditor, Backtester; §3 rapor mingguan; §12)
**Bergantung pada:** rencana Fase 1–3.

## Global Constraints

- Semua aturan Fase 1–3 tetap berlaku.
- **Tidak ada aturan yang berubah tanpa persetujuan Andhika** lewat tombol Telegram. Usulan yang tidak dijawab dalam 7 hari kedaluwarsa.
- **Auditor hanya boleh menyentuh parameter di `TUNABLE`** (Task 1). Usulan di luar daftar itu ditolak validasi.
- **Usulan wajib lolos backtest dulu.** Usulan baru dikirim ke Andhika kalau backtest 18 bulan menunjukkan ekspektasi (rata-rata R per transaksi) lebih baik dari aturan sekarang, dan max drawdown tidak lebih buruk dari 1,2× aturan sekarang. Hasil backtest selalu disertakan apa adanya.
- **Backtest hanya menguji bagian yang bisa diuji mesin** (pemindai, level, siklus, sizing). Bagian AI tidak di-backtest, dan rapor menyebut keterbatasan ini.

- **Repo publik:** log Actions dan artifact tidak boleh berisi modal, posisi, isi laporan, atau cache data.
- **Bagian "Amandemen review"** di awal tugas mengalahkan teks tugas itu.

## Review Focus

1. **Perubahan aturan di tengah rekomendasi yang masih terbuka**: rekomendasi lama tetap memakai versi aturannya sendiri sampai selesai. Tes: Task 1 dan Task 5.
2. **Paritas siklus Python ↔ TypeScript**: kasus gap, TP+SL di bar yang sama, dan trailing harus menghasilkan event yang identik. Tes: Task 2.
3. **Minggu tanpa rekomendasi yang selesai**: rapor tetap terkirim dengan "belum ada data cukup", dan Auditor tidak mengusulkan apa pun. Tes: Task 4 dan Task 6.
4. **Tombol Telegram ditekan dua kali, atau usulannya sudah kedaluwarsa**: perubahan hanya diterapkan sekali, dan tombol kedua dibalas "sudah diproses". Tes: Task 5.
5. **Look-ahead bias di backtest**: tiap hari simulasi hanya boleh melihat candle sampai hari itu. Tes: Task 3.

---

## File Structure

```
hedge/rules.py                  # load_rules(), TUNABLE, versi
hedge/risk/lifecycle.py         # port Python dari lifecycle.ts
hedge/backtest/{engine.py,report.py}
hedge/audit/{attribution.py,auditor.py,discipline.py,reputation.py}
hedge/pipeline/weekly.py
supabase/migrations/0005_learning.sql
supabase/functions/bot/index.ts      # + callback_query tombol
tests/fixtures/lifecycle_cases.json  # dipakai pytest DAN deno test
.github/workflows/weekly.yml
```

---

### Task 1: Aturan berversi

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Batas bawah `TUNABLE`:** `MIN_RR.default` minimal **2,0** dan `MIN_RR.MICIN` minimal **3,0**, sesuai spec §11.
- **Parameter opsional `rules: Rules | None = None`** ditambahkan ke `compute_levels`, `compute_levels_intraday`, `score`, `size_position`, `apply_micin_cap`, `credibility`, `check_health`, dan `detect`. `None` berarti `load_rules()`. Blok Interfaces di rencana Fase 1–3 dianggap ikut berubah.
- **Migrasi:** semua tabel Fase 4 (`rules`, `agent_opinions`, `rule_proposals`, kolom `recommendations.rule_version`, kolom `positions.exit_price`) dibuat di `0005_learning.sql` pada tugas ini. Migrasi yang sudah diterapkan tidak boleh diedit.

**Files:** Create `hedge/rules.py`, `supabase/migrations/0005_learning.sql`; Modify semua modul yang membaca konstanta tunable (`risk/levels.py`, `risk/sizing.py`, `analysis/scanner.py`, `risk/health.py`, `intel/credibility.py`, `onchain/anomaly.py`), `supabase/functions/_shared/*.ts` yang memakai angka tunable; Test `tests/test_rules.py`

**Interfaces:**
- Produces:
  - Tabel `rules(version int pk, params jsonb, created_at, created_by` (`default|auditor|andhika`)`, note)`. Baris versi 1 diisi dari default `config.py`.
  - `recommendations.rule_version int`, diisi saat insert.
  - `TUNABLE: dict[str, tuple[min, max]]`. Parameter yang boleh diubah Auditor beserta batasnya:
    - `SL_ATR_MULT.harian` 0,5–2; `SL_ATR_MULT.swing` 1–3; `SL_ATR_MULT.investasi` 1,5–4
    - `MIN_RR.default` 1,5–4; `MIN_RR.MICIN` 2–5
    - bobot skor pemindai (masing-masing 0–1, dinormalkan)
    - `HEALTH.top10_max` 0,3–0,7
    - `ANOMALY.repeat_buys` 2–6
    - bobot kredibilitas (masing-masing 0–1, jumlah = 1)
  - `RISK_PCT` **tidak** termasuk tunable.
  - `load_rules(version: int | None = None) -> Rules` (`None` = terbaru). Semua modul membaca lewat `Rules`.
  - TypeScript `loadRules(version)` membaca tabel yang sama. Monitor memakai `rule_version` milik tiap rekomendasi.

- [ ] **Step 1: Write failing tests:**
  - `test_v1_equals_config_defaults`
  - `test_tunable_bounds_enforced`
  - `test_risk_pct_not_tunable`
  - `test_open_rec_uses_its_own_version`
- [ ] **Step 2: Run** `pytest tests/test_rules.py -v` → FAIL.
- [ ] **Step 3: Implement** dan perbarui semua pembaca konstanta.
- [ ] **Step 4: Run** `pytest -v && deno test supabase/functions` → PASS (seluruh suite Fase 1–3 tetap hijau).
- [ ] **Step 5: Commit** `feat: aturan berversi`

### Task 2: Siklus rekomendasi versi Python + paritas

**Files:** Create `hedge/risk/lifecycle.py`, `tests/fixtures/lifecycle_cases.json`; Modify `supabase/functions/_shared/lifecycle_test.ts`; Test `tests/test_lifecycle_parity.py`

**Interfaces:**
- Produces:
  - `step(rec: RecState, bar: Bar, now: datetime) -> tuple[RecState, list[Event]]`, aturan identik dengan Fase 1 Task 13 (termasuk amandemen review).
  - Fixture memuat minimal 12 kasus, termasuk:
    - gap melewati SL
    - TP1 dan SL di bar yang sama
    - TP1 lalu SL di harga modal
    - trailing naik
    - kedaluwarsa tanpa aktif
    - kedaluwarsa saat aktif
    - kedaluwarsa yang memotong bar

- [ ] **Step 1: Write failing tests:** `test_python_matches_fixture` (pytest) dan Deno `lifecycle cocok dengan lifecycle_cases.json` (impor JSON).
- [ ] **Step 2: Run** `pytest tests/test_lifecycle_parity.py -v && deno test supabase/functions` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: siklus Python dengan paritas TypeScript`

### Task 3: Backtester

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Data** memakai `fetch_daily(asset, days=800)` (Fase 1 amandemen). Saham butuh minimal 650 candle; crypto minimal 365 candle dan di-backtest dengan periode yang tersedia.
- **Kekurangan cakupan** dilaporkan per pasar di `BacktestResult.coverage`.
- **Cache parquet** tidak diunggah sebagai artifact (repo publik).

**Files:** Create `hedge/backtest/engine.py`, `hedge/backtest/report.py`; Test `tests/test_backtest.py`

**Interfaces:**
- Consumes: pemindai, `compute_levels`, `size_position`, `step` (Python), dan `load_rules`.
- Produces:
  - `run_backtest(rules: Rules, markets: list[Market], months: int = 18, universe_sample: int = 150, seed: int = 7) -> BacktestResult`:
    - simulasi harian; setiap hari hanya melihat candle ≤ hari itu
    - kandidat diambil dari skor pemindai teratas, tanpa AI
    - pilihan per hari = 3 teratas yang punya level; gaya mengikuti aturan sederhana: tren kuat → swing, breakout → harian
    - siklus memakai `step` per candle harian
    - sizing memakai modal simulasi
  - `BacktestResult`:
    - `trades`, `win_rate`, `avg_r`, `max_drawdown`, `equity_curve`
    - `by_market`, `by_tier`, `by_style`
  - `compare(current: Rules, proposed: Rules) -> Comparison(better: bool, details)`: memakai kriteria di Global Constraints.
  - Data dari adapter Fase 1, di-cache ke file parquet lokal runner selama satu job.

- [ ] **Step 1: Write failing tests:**
  - `test_no_lookahead`: candle hari t+1 diganti NaN, hasil hari t tidak berubah
  - `test_deterministic_with_seed`
  - `test_compare_rejects_worse_drawdown`
  - `test_zero_trades_result_handled`
- [ ] **Step 2: Run** `pytest tests/test_backtest.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: backtester`

### Task 4: Atribusi agent, disiplin jurnal, reputasi sumber

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- `agent_opinions` hanya ditulis oleh `run_morning` dan `run_flash`. `/cek` tidak menulisnya.
- **R terealisasi** = gabungan: 0,5 × R di TP1 + 0,5 × R di harga keluar sisa posisi (TP2, trailing, SL di harga modal, atau kedaluwarsa).
- **Tambah `performance_report(since) -> list[PerfStat(market, tier, style, n, win_rate, avg_r)]`** untuk rapor mingguan.
- `/jual` mengisi `positions.exit_price`.
- **Arah rumor** untuk reputasi dibaca dari `intel_items.direction`.

**Files:** Create `hedge/audit/attribution.py`, `hedge/audit/discipline.py`, `hedge/audit/reputation.py`; Modify `hedge/pipeline/morning.py`, `hedge/pipeline/check.py`, `hedge/listing/flash.py`; Test `tests/test_attribution.py`, `tests/test_discipline.py`, `tests/test_reputation.py`

**Interfaces:**
- Produces:
  - Tabel `agent_opinions(rec_id, agent, stance` (`dukung|netral|tolak`)`, score, notes)`, ditulis untuk setiap rekomendasi oleh semua agent yang ikut. Pemetaan:
    - teknikal: `quality ≥ 7` → dukung, ≤ 4 → tolak
    - fundamental dan tokenomics: `score`
    - Bull dan Bear: masing-masing dukung dan tolak
    - whale: arah sinyal
  - `agent_report(since) -> list[AgentStat(agent, n, win_rate_when_dukung, avg_r_when_dukung, win_rate_when_tolak)]`. Rekomendasi yang selesai (`tp2|trailing|sl|kedaluwarsa`) dihitung dengan R terealisasi; `tidak_terisi` tidak dihitung.
  - `discipline_report(since) -> Discipline`, berisi:
    - posisi user tanpa rekomendasi
    - posisi yang masih dipegang setelah alert SL
    - jual sebelum TP1 tanpa alasan alert
    - rata-rata selisih harga beli dengan zona masuk
  - `update_reputation(since)`:
    - rumor yang dalam 14 hari disusul `fakta_resmi` searah tentang aset yang sama → `hits += 1` untuk sumbernya
    - rumor yang dibantah fakta resmi, atau harga bergerak ≥ 2 ATR berlawanan arah → `misses += 1`

- [ ] **Step 1: Write failing tests:**
  - `test_opinions_written_per_rec`
  - `test_agent_stat_excludes_unfilled`
  - `test_holding_past_sl_flagged`
  - `test_rumor_confirmed_increments_hits`
- [ ] **Step 2: Run** `pytest tests/test_attribution.py tests/test_discipline.py tests/test_reputation.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: atribusi agent, disiplin jurnal, reputasi sumber`

### Task 5: Auditor dan alur persetujuan Telegram

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- **Fungsi Postgres `decide_proposal(id uuid, ok bool) returns text`** dalam satu panggilan: `update … where status='menunggu' and created_at > now() - interval '7 days' returning`, lalu `insert` versi `rules` baru kalau `ok`. Bot memanggilnya lewat `.rpc()`.
- **Bot memverifikasi** `callback_query.from.id` = pemilik.
- **Runbook dan smoke** menjalankan ulang `setWebhook` dengan `allowed_updates: ["message","callback_query"]` dan `secret_token`.

**Files:** Create `hedge/audit/auditor.py`, `hedge/agents/prompts/auditor.md`; Modify `supabase/functions/bot/index.ts`, `supabase/functions/bot/commands.ts`; Test `tests/test_auditor.py`, `supabase/functions/bot/approval_test.ts`

**Interfaces:**
- Produces:
  - Tabel `rule_proposals`:
    - `id`, `created_at`, `params_diff jsonb`, `rationale`, `backtest jsonb`
    - `status` (`menunggu|disetujui|ditolak|kedaluwarsa`), `decided_at`
    - `applied_version int`
  - `audit_week(now) -> AuditResult(findings: list[str], proposals: list[RuleProposal(param, current, proposed, rationale)])`:
    - satu panggilan AI (job `evening`, maks 2)
    - input: kekalahan minggu itu beserta pendapat agent, `agent_report`, `discipline_report`, dan hasil backtest aturan sekarang
    - usulan divalidasi terhadap `TUNABLE`
    - kurang dari 5 rekomendasi selesai → tanpa usulan
  - Setiap usulan valid dijalankan `compare()`. Yang `better` disimpan `menunggu` dan dikirim ke Telegram dengan inline keyboard `Setuju` / `Tolak`; `callback_data` = `rp:<id>:ok` atau `rp:<id>:no`.
  - Bot menangani `callback_query`:
    - verifikasi chat pemilik dan secret webhook
    - transaksi DB: kalau status masih `menunggu` dan umur ≤ 7 hari → `ok` membuat versi `rules` baru (`created_by = andhika`) lalu status `disetujui`; `no` → `ditolak`
    - kalau tidak memenuhi syarat itu: "Usulan ini sudah diproses atau kedaluwarsa"
    - selalu `answerCallbackQuery`

- [ ] **Step 1: Write failing tests:**
  - `test_proposal_outside_tunable_rejected`
  - `test_no_proposal_under_5_closed`
  - `test_only_better_backtest_sent`
  - Deno: `tombol setuju dua kali hanya menerapkan sekali`, `usulan kedaluwarsa ditolak`
- [ ] **Step 2: Run** `pytest tests/test_auditor.py -v && deno test supabase/functions` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: auditor dan persetujuan aturan`

### Task 6: Rapor mingguan

**Amandemen review** (mengalahkan teks di bawah bila bertentangan):
- Rapor memakai `performance_report` untuk per pasar/lapis/gaya dan `agent_report` untuk per agent.
- `weekly.yml` memakai `concurrency` dan step `if: failure()`.

**Files:** Create `hedge/pipeline/weekly.py`, `.github/workflows/weekly.yml`; Modify `hedge/notify/telegram.py`; Test `tests/test_weekly.py`

**Interfaces:**
- Produces:
  - `send_photo(png: bytes, caption: str)` di `telegram.py`.
  - `run_weekly(now, *, dry_run=False)`, setiap Minggu ±19.00 WIB (cron `0 12 * * 0`). Isinya berurutan:
    1. win rate dan rata-rata R per pasar, lapis, gaya, dan agent (dari `agent_report`)
    2. kurva portofolio simulasi 12 minggu sebagai PNG (matplotlib) dari `equity_snapshots`
    3. evaluasi disiplin jurnal
    4. temuan Auditor dan usulan beserta tombolnya (Task 5)
    5. `update_reputation`
    6. catatan keterbatasan: "Backtest tidak mencakup penilaian AI."
  - Kalau datanya belum cukup: "Belum ada cukup rekomendasi yang selesai minggu ini", rapor tetap terkirim.

- [ ] **Step 1: Write failing tests:**
  - `test_weekly_sends_text_and_photo`
  - `test_empty_week_message`
  - `test_runs_reputation_update`
- [ ] **Step 2: Run** `pytest tests/test_weekly.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: rapor mingguan`

### Task 7: Runbook dan uji asap Fase 4

**Files:** Modify `docs/runbook.md`, `scripts/smoke.py`

- [ ] **Step 1:** Runbook ditambah:
  - cara membaca rapor mingguan
  - cara mengembalikan aturan ke versi sebelumnya (`insert into rules ... from rules where version = N`)
  - catatan bahwa `RISK_PCT` hanya bisa diubah manual lewat kode
- [ ] **Step 2:** `scripts/smoke.py --phase 4 --dry-run` menjalankan `run_backtest` (3 bulan, sampel 30) dan `run_weekly` dalam mode kering.
- [ ] **Step 3: Run** smoke → backtest selesai dan rapor tercetak.
- [ ] **Step 4: Uji tombol:** buat usulan palsu lewat SQL, tekan Setuju di Telegram, lalu pastikan versi `rules` bertambah satu.
- [ ] **Step 5: Commit** `docs: runbook fase 4`
