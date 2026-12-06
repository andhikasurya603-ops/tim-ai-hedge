# Lanjutan pekerjaan (catatan serah terima)

Ditulis 4 Desember 2026 untuk siapa pun (manusia atau agen AI lain) yang melanjutkan proyek ini. Baca `CLAUDE.md` dulu: aturannya mengikat, termasuk Rp0, angka dihitung kode, teks Indonesia, dan kunci tidak pernah masuk kode/commit.

## Status

- Fase 1–4 selesai, lulus tes, ter-deploy.
- Fitur tambahan + seluruh backlog (1–9) + penyempurnaan fondasi, UX (`/menu`), dan arsitektur 3-tahap `/cek` pro trader sudah ter-deploy di `main` dan produksi (migrasi `0009`, fungsi `bot` & `monitor`, 18 perintah di menu `/` Telegram):
  - **Penyempurnaan efisiensi & disiplin alur (5–6 Des 2026):**
    - Screener multi-strategi berprofil terpisah IDX/US/Crypto (`hedge/analysis/screener.py`, 4 strategi: `harian`, `pullback` & liquidity sweep, `breakout`/VCP squeeze, `investasi`), indikator pro (`ADX`, `Rolling VWAP`, `CLV`, `CMF`, `ATR contraction`, `higher_low`, `liquidity_sweep`, `rs_new_high` di `hedge/analysis/indicators.py`), pra-cek R:R (`compute_levels`) sebelum AI, serta perintah `/screen` + kurasi Kepala Tim & tesis kontekstual (`roles.curate_screener`, `screener_cio.md`, harian tanpa fundamental).
    - Pengetatan & pemerataan alert aliran dana: ambang nilai IDR adaptif per lapis koin (`ONCHAIN_MIN_VALUE_IDR` + `ONCHAIN_MIN_SHARE`), cooldown 12 jam per (koin, arah) kecuali lonjakan ≥ 2x, rolling scan 15 koin bergilir di `onchain.py`; perluasan pantauan & alert akumulasi/distribusi Form 4 saham US (`≥ US$250 rb` beli / `≥ US$2 jt` jual di `intel.py`); ringkasan `/cek` yang lebih padat dengan tombol detail `[📰 Berita]` & `[🐋 Whale]`; serta penyaringan default crypto ke `MAJOR` + `ALT` (likuiditas min Rp5 M/hari, cache mcap CoinGecko 7 hari di DB, opsi khusus `/screen crypto micin`).
    - Prioritas lapisan (`TIER_RANK`: `L1/MAJOR` > `L2/ALT` > `L3/MICIN`) & jaga ketat lapis 3 (`config.py`, `screener.py`, `morning.py`, `check.py`): urutkan pemindai & shortlist harian berdasarkan lapis dulu lalu skor/keyakinan; `L3`/`MICIN` dikecualikan dari `investasi` & rezim `bear` (maks 1 `L3`/pasar di `shortlist_multi`), saham `L3` wajib likuiditas 2x (`IDX ≥ Rp2 M`, `US ≥ US$10 jt`), `vol_ratio ≥ 1,8`, `clv ≥ 0,70`, `cmf20 > 0`, dan `R:R ≥ 1:2,5`, rekomendasi & `/cek` `"Layak beli"` untuk `L3`/`MICIN` wajib keyakinan `≥ 7/10` + peringatan risiko khusus lapis 3 di `/cek`.
    - Perbaikan audit sistem: benchmark `^JKSE` untuk IDX + salur `benchmark` ke `roles.analyze_market` & `backtest/engine.py`; `basis.fundamental_ok` bebas penalti DER tinggi untuk sektor bank/keuangan + cek kualitas FCF & PEG growth + cache fundamental 7 hari (`settings.fundamental_cache`); kunci posisi `/beli` user dari shortlist & batas maks 2 rekomendasi per sektor di `morning.py`; alert tenggat rekomendasi (`kedaluwarsa`) tetap terkirim ke posisi user di `monitor/index.ts` + batas total risiko 8% pada `simOnEvent`; pemecahan `/rapor` per gaya & jenis hasil keluar di `track_record.py`.
    - Pembedahan dasar setup (`hedge/analysis/basis.py`: teknikal / fundamental / arus dana) sebelum AI dipanggil untuk `/cek` maupun rapat pagi.
    - Jadwal pagi IDX & US khusus Senin–Jumat WIB; Crypto setiap hari. Rapat kilat dimatikan (diganti info saja); seluruh rekomendasi harian dibatasi 1–3 pilihan/hari dari rapat pagi.
    - Ringkasan sore 17.05 WIB diganti rangkuman tengah malam 00.00 WIB (makro dunia, US, crypto, IDX); briefing malam 20.00 WIB diringkas (agenda besok + status rekomendasi).
    - Deteksi & alert distribusi setara akumulasi (termasuk `distribusi_berulang` on-chain, `smart money` jual, KSEI jual/beli, Form 4 jual/beli) disertai nama/identitas pelaku.
    - Deduplikasi berita mirip berdasarkan judul (tanpa akhiran nama media) maupun isi/ringkasan (`hedge/intel/normalize.py`, `symbol_news.py`, `thesis.py`).
    - Kartu rekomendasi pagi ringkas + tenggat waktu + tombol `📄 Lengkap` (`rec:<id>` di bot, Rp0); alert TP/SL di `monitor` menyebut % gerak + alasan dasar + penjelasan AI (`_alert_explain` diperkaya harga/volume/whale/tesis).
    - Bedah TP/SL mingguan + evaluasi bulanan otomatis 1 bulan sekali (`hedge/audit/postmortem.py`, disimpan di `settings.monthly_review_done`).
  - **Rekam jejak & anti-overfitting (`hedge/audit/track_record.py`):** perintah `/rapor` (Rp0) dan seksi rapor mingguan berisi menang, expectancy R bersih biaya, profit factor, drawdown R, per pasar, micin dipisah, kalibrasi keyakinan (5–6 / 7–8 / 9–10), dan portofolio simulasi vs IHSG/S&P 500/BTC. Auditor baru boleh mengusulkan aturan setelah ≥ 30 rekomendasi non-micin selesai sejak awal, dan usulan harus lebih baik di paruh awal **dan** paruh akhir backtest 18 bulan (`compare_results`).
  - **Penjadwal cadangan berbasis `pg_cron` (`supabase/functions/monitor/scheduler.ts`):** fungsi `monitor` yang berjalan tiap menit memicu `listing.yml` (10m), `onchain.yml` (15m), `intel.yml` (30m), `morning.yml` (06.30 WIB), `evening.yml` (17.05 WIB & 20.00 WIB), dan `weekly.yml` (Minggu 19.00 WIB) via `workflow_dispatch` jika `schedule:` GitHub tidak memicu. Status tercatat di `settings.cron_dispatched` agar tidak pernah memicu dobel.
  - **Arsitektur 3-tahap `/cek` pro trader:** indikator kode Weekly+Daily, posisi 52 minggu, overextended (> 2,5 ATR dari EMA20), kekuatan relatif 20 hari vs indeks, cache makro 4 jam (`settings.macro_cache`), lalu 3 tahap AI: Analis Teknikal+Fundamental (`deepseek-flash`), Bear independen lintas-model (`Gemini`/`Groq` gratis dulu), dan Hakim Akhir Bull+CIO+Tesis Hidup (`deepseek-v4-pro`, otomatis turun ke `flash` bila RR gagal/tidak tersedia/belanja ≥ 75% target).
  - **Perintah `/menu` (alias `/daftar`):** daftar lengkap seluruh perintah dikelompokkan berdasarkan biaya (Rp0, ±Rp50–170, ±Rp150–280) + status pemakaian DeepSeek bulan berjalan.
  - **Fondasi & perbaikan utang kecil:** `split_message` aman HTML, lewati simpan/alert `units=0`, perbaikan parser bot (`/cek AS`, tolak lot pecahan IDX, `/jual` dengan pasar), hapus tombol Setuju/Tolak pasca-keputusan (`editMessageReplyMarkup`), label Indonesia parameter Auditor, format tanggal & angka Indonesia.
  - **Pemindai & pagar risiko portofolio:** penalti overextended (> 2,5 ATR dari EMA20), kekuatan relatif vs indeks, filter rezim pasar bear, batas total risiko terbuka 8% modal, rem drawdown otomatis (≥ 10% → potong risiko separuh), serta estimasi biaya transaksi pulang-pergi di backtest.
  - **Posisi manual, watchlist & UX Telegram:** `/beli` mendukung `sl`/`tp` manual, `monitor` tetap memperbarui harga & mengirim alert untuk posisi manual, perintah `/sl`, `/batal`, `/pantau` (terhubung ke fokus `morning`/`intel`/`onchain`), tombol inline cepat `[🔍 Cek]`/`[📰 Berita]`, dan `scripts/set_bot_commands.py`.
  - **Pengurangan kebisingan notifikasi:** ringkasan sore hemat AI di hari tenang, pengingat kalender digabung ke briefing malam, jam tenang (22.00–06.00 WIB) untuk alert non-darurat rumor & on-chain.
  - **Backlog 1–9 (selesai semua):**
    1. Hasil laporan keuangan pasca-rilis QoQ/YoY + penilaian kualitas laba AI (`hedge/intel/earnings_result.py`, dipanggil job pagi);
    2. Catatan AI 1–2 kalimat di alert sentimen naik (`hedge/intel/sentiment_alert.py`, fallback aman);
    3. Penjelasan AI untuk alert harga monitor lewat workflow `cek` mode `alert_explain` dengan cooldown 30 menit (`supabase/functions/monitor/index.ts`, `hedge/pipeline/tasks.py`);
    4. `/portofolio`: eksposur, risiko terbuka, korelasi pasangan searah ≥ 0,70, dan tinjauan AI (`hedge/pipeline/tasks.py`);
    5. Bacaan AI pola transfer on-chain untuk anomali non-kilat, maks 5/hari (`hedge/pipeline/onchain.py`);
    6. Pembaca isi PDF/lampiran keterbukaan material BEI & SEC untuk aset pantauan (`hedge/intel/disclosure_pdf.py`);
    7. `/tanya`: pertanyaan bebas berbasis data tersimpan dengan pagar kode anti angka entry/TP/SL/porsi (`hedge/pipeline/tasks.py`);
    8. Alert sentimen turun (`📉`) untuk posisi/rekomendasi/tesis/pantauan (`hedge/intel/sentiment_alert.py`);
    9. Rapor akurasi alert sentimen 1/3/5 hari dibanding indeks di rapor mingguan (`hedge/audit/sentiment_accuracy.py`, tabel `sentiment_alert_history`).
- Detail operasional ada di `docs/runbook.md` (bagian A.9, H, I, L).

## Cara kerja sehari-hari

| Apa | Perintah |
|---|---|
| Tes Python | `.venv/Scripts/python -m pytest -q -p no:cacheprovider` |
| Tes Deno | `npx deno test --allow-env --allow-read supabase/functions` |
| Uji asap (kering, data nyata) | `.venv/Scripts/python scripts/smoke.py --dry-run --cek BBCA [--market CRYPTO] [--mode whale\|berita\|whitepaper\|bandingkan]` |
| Uji asap fase | `.venv/Scripts/python scripts/smoke.py --dry-run --phase 2` (intel + sore + malam), `--phase 3`, `--phase 4` |
| Kueri DB produksi | `npx supabase db query --remote --yes "select ..."` |
| Deploy fungsi | `npx supabase functions deploy bot --no-verify-jwt --project-ref nubsxapsdoaatldqrykd --yes` (juga `monitor`, `idx-relay`) |
| CI | `gh run list --limit 3`, `gh run watch <id> --exit-status` |

Catatan:
- `scripts/smoke.py` memuat `.env` sendiri; nilai kunci tidak pernah dicetak. Uji asap memakai DeepSeek sungguhan (biaya kecil) dan jatah harian `ai_used` produksi, terutama `cek`.
- Tes DB (±30, `tests/test_db*.py`) jalan bila `SUPABASE_URL` ada dan ditujukan ke Supabase **lokal** (`supabase start`, butuh Docker). Jangan jalankan tes dengan `SUPABASE_URL` produksi di shell. Tanpa Docker, jalankan `env -u SUPABASE_URL ...` (bash) supaya tes DB dilewati; CI tetap menjalankannya.
- Deploy bot **setelah** push bila workflow `.github/workflows/cek.yml` ikut berubah, karena bot mengirim input workflow.
- Repo publik: log tidak boleh memuat modal, posisi, atau isi laporan.
- Commit diakhiri baris `Co-Authored-By` sesuai alat yang dipakai.

## Backlog

Seluruh item backlog 1–9 dan seluruh penyempurnaan telah selesai dan ter-deploy ke produksi.

## Hal terbuka

- Jadwal RDG Bank Indonesia 2027, FOMC 2027, dan CPI AS 2027 belum terbit. Tambahkan ke `data/macro_calendar.csv` begitu tersedia; ingat pula aturan ARB sementara 7% berakhir 31 Des 2026.
- Kalender dunia ForexFactory (`nfs.faireconomy.media/ff_calendar_thisweek.json`) hanya mencakup minggu berjalan.
- Arus ETF Farside (`hedge/data/etf_flows.py`) belum sempat terekam di log run `morning` terakhir (`47254116121`, yang berjalan sebelum fitur Farside dipasang). Cek log run `morning` berikutnya; kalau diblokir, cari alternatif gratis dan catat di runbook.
