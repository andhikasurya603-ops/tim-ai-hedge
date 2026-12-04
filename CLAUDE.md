# Tim AI Hedge Fund Pribadi

Proyek milik Andhika: tim AI yang menganalisis saham Indonesia, saham US, dan crypto, lalu mengirim rekomendasi dan alert lewat Telegram, dan menjawab permintaan analisis (`/cek`). Tidak ada dashboard web/UI. Proyek ini berdiri sendiri; jangan mengambil kode atau aturan dari proyek lain (mis. Saham Terminal).

## Dokumen wajib baca

1. Desain (sumber kebenaran): `docs/superpowers/specs/2026-12-03-tim-ai-hedge-design.md`
2. Rencana, dikerjakan **berurutan**:
   1. `docs/superpowers/plans/2026-12-03-fase-1-fondasi.md`
   2. `docs/superpowers/plans/2026-12-03-fase-2-intel-tesis.md`
   3. `docs/superpowers/plans/2026-12-03-fase-3-onchain-listing.md`
   4. `docs/superpowers/plans/2026-12-03-fase-4-penyempurnaan.md`
3. Status terkini, cara uji/deploy, dan backlog yang menunggu persetujuan: `docs/lanjutan.md`

## Cara kerja

- Kerjakan rencana tugas demi tugas, berurutan, dengan TDD: tulis tes gagal → implementasi → tes lulus → commit.
- Fase berikutnya baru dimulai setelah fase sebelumnya:
  - seluruh tesnya lulus (`pytest -v` dan `deno test --permit-no-files --allow-env supabase/functions`)
  - uji asapnya berhasil
  - sudah ter-deploy
- Kalau skill `superpowers:executing-plans` atau `superpowers:subagent-driven-development` tersedia, pakai salah satunya.
- Nama fungsi, tabel, dan tipe di blok **Interfaces** sudah dikunci lintas fase; jangan diganti tanpa memperbarui rencana yang terdampak.
- Bagian "Amandemen review" di awal sebuah tugas mengalahkan teks tugas itu bila bertentangan.
- Kalau sebuah tugas butuh akun atau kunci API, berhenti dan minta Andhika mengikuti `docs/runbook.md`. Akun yang dibutuhkan:
  - Telegram, Supabase, GitHub, Gemini, Groq
  - Fase 2: SEC user agent, Reddit, opsional CryptoPanic
  - Fase 3: Etherscan, Helius
- Jangan pernah menulis kunci ke kode atau commit.
- Kalau sebuah sumber data gratis ternyata sudah berubah, berbayar, atau mati, jangan diganti dengan sumber berbayar. Pilih alternatif gratis, catat di runbook, dan beri tahu Andhika.

## Aturan tetap

- Semua teks untuk pengguna (Telegram, runbook) dalam bahasa Indonesia, angka format Indonesia (`Rp9.500`, `1:2,4`).
- Angka harga masuk, TP, SL, rasio, dan porsi modal selalu dihitung kode, tidak pernah oleh AI.
- Biaya Rp0: jangan menambah layanan berbayar atau yang butuh kartu. Satu-satunya pengecualian (disetujui Andhika, 4 Desember 2026): API DeepSeek sebagai penyedia AI utama, saldo prabayar, dibatasi anggaran panggilan harian dan batas biaya bulanan (Rp75.000 target, Rp100.000 maks; `settings.deepseek_cap`); Gemini dan Groq gratis tetap jadi cadangan.
- Kegagalan job tidak boleh diam: selalu kirim pemberitahuan ke Telegram.
- Rekomendasi crypto hanya untuk koin yang sudah bisa dibeli di Tokocrypto, FLOQ, Triv, atau Pintu.
- Rumor tidak pernah menjadi satu-satunya alasan rekomendasi.
- Aturan tidak pernah berubah tanpa persetujuan Andhika lewat tombol Telegram.
