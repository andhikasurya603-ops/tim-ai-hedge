# Lanjutan pekerjaan (catatan serah terima)

Ditulis 4 Desember 2026 untuk siapa pun (manusia atau agen AI lain) yang melanjutkan proyek ini. Baca `CLAUDE.md` dulu: aturannya mengikat, termasuk Rp0, angka dihitung kode, teks Indonesia, dan kunci tidak pernah masuk kode/commit.

## Status

- Fase 1–4 selesai, lulus tes, ter-deploy.
- Fitur tambahan + seluruh backlog (1–9) + penyempurnaan fondasi & UX sudah diimplementasikan dan lulus seluruh tes lokal (tinggal deploy migrasi `0009`, push ke `main`, deploy fungsi `bot` & `monitor`, dan jalankan `scripts/set_bot_commands.py`):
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

## Backlog & Langkah Deploy Berikutnya

Seluruh item backlog 1–9 telah selesai diimplementasikan di `main` lokal. Urutan deploy ke produksi:

1. Terapkan migrasi `0009_manual_targets_and_sentiment.sql`: `npx supabase db push --remote`
2. Push commit ke GitHub `main` (memperbarui workflow `cek.yml` dan kode Python).
3. Deploy ulang fungsi `bot` dan `monitor`:
   - `npx supabase functions deploy bot --no-verify-jwt --project-ref nubsxapsdoaatldqrykd --yes`
   - `npx supabase functions deploy monitor --no-verify-jwt --project-ref nubsxapsdoaatldqrykd --yes`
4. Daftarkan menu autocomplete Telegram: `.venv/Scripts/python scripts/set_bot_commands.py` (memakai `TELEGRAM_BOT_TOKEN` di `.env`).

## Hal terbuka

- Jadwal RDG Bank Indonesia 2027, FOMC 2027, dan CPI AS 2027 belum terbit. Tambahkan ke `data/macro_calendar.csv` begitu tersedia; ingat pula aturan ARB sementara 7% berakhir 31 Des 2026.
- Kalender dunia ForexFactory (`nfs.faireconomy.media/ff_calendar_thisweek.json`) hanya mencakup minggu berjalan.
- Arus ETF Farside (`hedge/data/etf_flows.py`) belum sempat terekam di log run `morning` terakhir (`47254116121`, yang berjalan sebelum fitur Farside dipasang). Cek log run `morning` berikutnya; kalau diblokir, cari alternatif gratis dan catat di runbook.
