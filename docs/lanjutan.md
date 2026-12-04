# Lanjutan pekerjaan (catatan serah terima)

Ditulis 4 Desember 2026 untuk siapa pun (manusia atau agen AI lain) yang melanjutkan proyek ini. Baca `CLAUDE.md` dulu: aturannya mengikat, termasuk Rp0, angka dihitung kode, teks Indonesia, dan kunci tidak pernah masuk kode/commit.

## Status

- Fase 1–4 selesai, lulus tes, ter-deploy.
- Fitur tambahan sesudahnya, semua sudah di `main` dan produksi:
  - batas biaya DeepSeek bulanan (`hedge/agents/ai_cost.py`);
  - perintah `/biaya`, `/whale`, `/berita`, `/whitepaper`, `/bandingkan` (`hedge/pipeline/tasks.py`, bot `supabase/functions/bot/`), dengan bacaan tim AI di `/whale`, `/berita`, `/whitepaper`;
  - alert otomatis sentimen naik (`hedge/intel/sentiment_alert.py`, dipanggil job intel);
  - pengingat kalender makro dunia & Indonesia di briefing malam (`hedge/intel/calendar_alert.py`).
- Detail operasional ada di `docs/runbook.md` (bagian A.9, H, I untuk fitur di atas).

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

## Backlog (belum dikerjakan, menunggu persetujuan Andhika)

Andhika menunda semua usulan ini ("nanti dulu", 4 Des 2026). Kerjakan hanya setelah ia memilih. Biaya AI per panggilan ±Rp50–170; batas bulanan Rp75.000 target, Rp100.000 maks.

### Butuh AI (DeepSeek)

1. **Hasil laporan keuangan setelah rilis.**
   - Saat ini hanya tanggal rilis yang dicatat (`hedge/intel/catalysts.py`, `earnings_calendar`).
   - Usulan: sehari setelah tanggal rilis, kode mengambil laporan kuartalan (yfinance, sama seperti `hedge/analysis/fundamentals.py`) dan menghitung pertumbuhan laba/pendapatan QoQ dan YoY.
   - Satu panggilan AI menilai kualitas laba, lalu dikirim ke Telegram untuk aset pantauan dan posisi.
2. **Penjelasan di alert sentimen naik.**
   - Alasan sekarang hanya tautan berita (`format_alert` di `sentiment_alert.py`).
   - Usulan: tambah 1–2 kalimat AI tentang kenapa kabar itu penting dan risikonya.
   - Maks 5 panggilan per hari. Kalau AI gagal, alert tetap terkirim tanpa kalimat itu.
3. **Penjelasan alert harga monitor** (kena SL/TP, darurat pasar).
   - Monitor berjalan di Supabase (`supabase/functions/monitor/`), tanpa AI.
   - Usulan: monitor memicu workflow GitHub (pola `dispatchCek` di bot) yang menjalankan penjelas Python dengan berita terbaru. Dengan begitu kunci DeepSeek tidak perlu disimpan di Supabase.
4. **`/portofolio`: tinjauan posisi nyata.**
   - `/posisi` sekarang hanya daftar.
   - Usulan: AI menilai konsentrasi sektor/pasar, posisi yang tesisnya melemah, dan aset yang bergerak searah.
   - Angka eksposur dihitung kode. Jalur sama dengan `/whale` dkk. (workflow `cek`, input `mode`).
5. **Bacaan AI untuk alert anomali on-chain** (`hedge/pipeline/onchain.py`).
   - Usulan: AI membaca pola transfer (akumulasi, distribusi, atau transfer biasa ke exchange) untuk sinyal yang tidak lolos ke rapat kilat.
6. **Membaca isi keterbukaan informasi.**
   - BEI (`hedge/intel/official.py`) dan SEC 8-K/13D saat ini hanya dinilai dari judul dan perihal, kecuali laporan KSEI.
   - Usulan: unduh PDF/lampiran untuk aset pantauan dan posisi (pola `ksei.py` + `relay.get_bytes`), lalu AI meringkas angka pentingnya (nilai akuisisi, syarat rights issue, besar dividen). Hasilnya ke `IntelItem.summary`.
   - Anggaran job `intel`.
7. **`/tanya`: pertanyaan bebas.**
   - AI menjawab memakai data yang sudah dikumpulkan (harga, intel, whale, katalis).
   - Satu panggilan per pertanyaan. Tidak boleh menyebut harga masuk, TP, SL, atau porsi.

### Tanpa AI (gratis, dihitung kode)

8. **Alert sentimen turun** untuk aset yang dipegang (`db.user_position_keys`), rekomendasi terbuka, dan tesis.
   - Cerminan `sentiment_alert.py` dengan arah negatif dan batas harian sendiri.
9. **Rapor akurasi alert sentimen.**
   - Tiap minggu (`hedge/pipeline/weekly.py`) hitung return 1/3/5 hari setelah tiap alert dibanding indeks, lalu pakai hasilnya untuk menyetel `MIN_SCORE`.
   - Perlu riwayat alert baru: state `settings.sentiment_alerts` hanya menyimpan 3 hari terakhir untuk cooldown.

## Hal terbuka

- Jadwal RDG Bank Indonesia 2027 belum terbit. Tambahkan ke `data/macro_calendar.csv` begitu ada; sekarang baru 16 Des 2026.
- Kalender dunia ForexFactory (`nfs.faireconomy.media/ff_calendar_thisweek.json`) hanya mencakup minggu berjalan.
- Arus ETF Farside (`hedge/data/etf_flows.py`) belum terbukti bisa diambil dari runner GitHub. Cek log job pagi; kalau diblokir, cari alternatif gratis dan catat di runbook.
