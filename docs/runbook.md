# Runbook Tim AI Hedge Fund Pribadi

Panduan memasang, menjalankan, dan memperbaiki sistem. Semua layanan gratis dan tidak butuh kartu.
Jangan pernah menempel kunci API ke kode, commit, atau chat. Kunci hanya masuk ke GitHub Secrets dan Supabase Secrets/Vault.

## A. Persiapan (sekali saja)

### 1. Bot Telegram

1. Di Telegram, buka **@BotFather** → kirim `/newbot` → beri nama, mis. `Tim AI Hedge Andhika` → username berakhiran `bot`.
2. Simpan token yang diberikan BotFather. Ini `TELEGRAM_BOT_TOKEN`.
3. Kirim pesan apa saja (mis. `halo`) ke bot barumu.
4. Buka `https://api.telegram.org/bot<TOKEN>/getUpdates` di browser. Cari `"chat":{"id":123456789`. Angka itu `TELEGRAM_CHAT_ID`.
5. Buat satu kata sandi acak panjang untuk webhook, mis. dari PowerShell:
   `-join ((48..57)+(65..90)+(97..122) | Get-Random -Count 40 | % {[char]$_})`. Ini `TELEGRAM_WEBHOOK_SECRET`.
6. Buat satu lagi dengan cara yang sama untuk monitor. Ini `MONITOR_SECRET`.

### 2. Kunci AI

1. **Gemini**: buka <https://aistudio.google.com/apikey> → *Create API key* (cukup akun Google, tanpa kartu). Ini `GEMINI_API_KEY`.
2. **Groq**: daftar di <https://console.groq.com> → *API Keys* → *Create*. Ini `GROQ_API_KEY`.
3. Cek nama model yang masih berlaku (nama model sering berganti):
   - Gemini: <https://ai.google.dev/gemini-api/docs/models>. Default kode: `gemini-flash-latest`.
   - Groq: <https://console.groq.com/docs/models>. Default kode: `llama-3.3-70b-versatile`.
   Kalau berbeda, isi nama yang benar sebagai **variabel** GitHub `GEMINI_MODEL` dan `GROQ_MODEL` (langkah 4.4).

### 3. Supabase

1. Daftar di <https://supabase.com> (paket Free) → *New project*. Pilih region **Singapore**. Simpan password database.
2. Di *Project Settings → API*, catat:
   - **Project URL** → `SUPABASE_URL` (mis. `https://abcd1234.supabase.co`)
   - **service_role / secret key** → `SUPABASE_SERVICE_KEY` (rahasia, jangan dibagikan)
   - **Project ref** = bagian `abcd1234` dari URL.
3. Pasang Supabase CLI (butuh Node.js): di folder proyek jalankan `npx supabase --version`.
4. Masuk dan tautkan proyek:
   ```
   npx supabase login
   npx supabase link --project-ref <ref>
   ```
5. Buat tabel dan jadwal monitor:
   ```
   npx supabase db push
   ```
6. Simpan rahasia untuk pg_cron di **Vault** (menu *SQL Editor* di dashboard, jalankan):
   ```sql
   select vault.create_secret('https://<ref>.supabase.co', 'project_url');
   select vault.create_secret('<MONITOR_SECRET>', 'monitor_secret');
   ```
7. Simpan rahasia Edge Function:
   ```
   npx supabase secrets set TELEGRAM_BOT_TOKEN=... TELEGRAM_CHAT_ID=... TELEGRAM_WEBHOOK_SECRET=... MONITOR_SECRET=... GITHUB_REPO=<pemilik>/<repo> GITHUB_TOKEN=...
   ```
   (`GITHUB_TOKEN` dibuat di langkah 5. Boleh di-set belakangan.)
8. Deploy fungsi. Keduanya **tanpa verifikasi JWT**: `bot` dilindungi `secret_token` webhook, `monitor` dilindungi `MONITOR_SECRET`.
   ```
   npx supabase functions deploy monitor --no-verify-jwt
   npx supabase functions deploy bot --no-verify-jwt
   ```
9. Pasang webhook Telegram ke fungsi `bot` dengan `secret_token` (PowerShell):
   ```
   Invoke-RestMethod -Method Post -Uri "https://api.telegram.org/bot<TOKEN>/setWebhook" -Body @{ url = "https://<ref>.supabase.co/functions/v1/bot"; secret_token = "<TELEGRAM_WEBHOOK_SECRET>"; allowed_updates = '["message","callback_query"]' }
   ```
   Cek: `https://api.telegram.org/bot<TOKEN>/getWebhookInfo` → `url` terisi, `last_error_message` kosong.

### 4. Repo GitHub (publik) dan Secrets

1. Buat repo **publik** baru (repo publik dapat menit Actions tak terbatas).
2. Push kode ini ke branch `main`.
3. *Settings → Secrets and variables → Actions → Secrets*, tambahkan:
   `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `GEMINI_API_KEY`, `GROQ_API_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.
4. Tab *Variables* (opsional): `GEMINI_MODEL`, `GROQ_MODEL`.
5. *Settings → Actions → General → Workflow permissions*: pilih **Read and write** (dipakai workflow `keepalive`).

### 5. Token GitHub untuk `/cek`

1. <https://github.com/settings/personal-access-tokens/new> (Fine-grained).
2. *Repository access*: hanya repo ini. *Permissions → Repository → Actions*: **Read and write**. Lainnya biarkan.
3. Salin token → `npx supabase secrets set GITHUB_TOKEN=<token> GITHUB_REPO=<pemilik>/<repo>`.

## B. Uji asap

1. Lokal, tanpa kirim apa pun (butuh `GEMINI_API_KEY`/`GROQ_API_KEY` di environment untuk bagian AI):
   ```
   .venv\Scripts\python scripts\smoke.py --dry-run
   .venv\Scripts\python scripts\smoke.py --dry-run --cek BBCA
   ```
   Harus tercetak laporan dengan tiga pasar (pilihan atau "hari ini tidak ada").
2. GitHub → *Actions → morning → Run workflow*. Pesan laporan pagi masuk Telegram.
3. Di Telegram: `/modal 10jt`, `/cek BBCA`, `/cek SOL` (harus bertanya pasar), `/cek BTC crypto`,
   `/beli BBCA 9.500 1lot`, `/posisi`, `/jual BBCA 9.600`.
4. Satu jam pasar buka: tabel `events` terisi kalau ada level tersentuh, `settings.monitor_heartbeat` selalu baru, log fungsi `monitor` bersih.

## C. Pemeriksaan rutin

Di *SQL Editor*:

```sql
-- job terakhir (morning, cek): ok atau error
select job, started_at, finished_at, ok, error from runs order by started_at desc limit 20;
-- alert terakhir
select at, kind, price, message from events order by at desc limit 30;
-- rekomendasi terbuka
select created_at, market, symbol, style, status, entry_low, entry_high, sl, tp1, tp2 from recommendations
where status in ('menunggu','aktif','tp1') order by created_at desc;
-- monitor hidup? (harus < 2 menit lalu)
select value from settings where key = 'monitor_heartbeat';
-- riwayat pg_cron
select status, return_message, start_time from cron.job_run_details order by start_time desc limit 10;
```

## D. Kalau X rusak, lakukan Y

| Gejala | Penyebab umum | Perbaikan |
|---|---|---|
| "⚠️ Laporan pagi belum terkirim" | workflow `morning` gagal atau jadwal GitHub dimatikan | Buka *Actions → morning*, baca log. Kalau workflow tertulis *disabled*, lihat bagian E. Jalankan ulang dengan *Run workflow*. |
| "⚠️ Monitor harga mati" | pg_cron berhenti, Vault kosong, atau `MONITOR_SECRET` beda | Cek `cron.job_run_details`. Samakan `monitor_secret` di Vault dengan secret fungsi. Deploy ulang `monitor`. |
| "Analisis AI tidak tersedia" | kuota Gemini/Groq habis atau nama model kadaluarsa | Tunggu reset kuota harian. Kalau berulang, cek nama model (A.2.3) dan perbarui variabel `GEMINI_MODEL`/`GROQ_MODEL`. |
| Laporan menyebut "Crypto: data gagal" | Exchange global (Gate/KuCoin/OKX) memblokir runner | Cek log. Urutan exchange ada di `GLOBAL_EXCHANGES` (`hedge/data/prices.py`) dan `fetchBar` (`supabase/functions/_shared/prices.ts`). Pilih exchange gratis lain yang bisa diakses. |
| "Daftar koin X gagal diambil, memakai CSV cadangan" | Halaman Tokocrypto/FLOQ/Triv/Pintu berubah | Perbaiki fungsi `_tokocrypto/_floq/_triv/_pintu` di `hedge/data/listings.py`, atau perbarui `data/crypto_listings_manual.csv` (kolom `exchange,symbol`). |
| "Saham US dilewati: daftar saham Ajaib tidak tersedia" | Halaman Ajaib berubah dan `data/us_available.csv` kosong | Perbaiki `_ajaib_us()` atau isi `data/us_available.csv` (satu simbol per baris). |
| Daftar emiten IDX memakai cache/CSV | situs BEI (Cloudflare) dan screener Yahoo gagal | Tidak darurat. Perbarui `data/idx_manual.csv` sesekali. |
| Bot diam | webhook mati atau secret beda | `getWebhookInfo` (A.3.9). Pasang ulang webhook. Pastikan `TELEGRAM_WEBHOOK_SECRET` sama di Supabase dan di `setWebhook`. |
| `/cek` dibalas "GitHub dispatch gagal" | token kedaluwarsa / izin kurang | Buat ulang token (A.5), set lagi secret `GITHUB_TOKEN`. |
| Supabase di-pause | proyek tidak aktif seminggu | Tidak terjadi selama pg_cron jalan tiap menit. Kalau terjadi: *Restore project* di dashboard. |

## E. Mengaktifkan ulang workflow GitHub yang dimatikan

GitHub mematikan jadwal (cron) di repo publik yang 60 hari tanpa aktivitas. Workflow `keepalive` membuat commit kecil tiap bulan untuk mencegahnya. Kalau tetap mati:

1. Buka repo → *Actions*.
2. Pilih workflow yang bertanda *This scheduled workflow is disabled* (`morning`, `keepalive`, dst.).
3. Klik **Enable workflow**.
4. Jalankan sekali dengan *Run workflow* untuk memastikan.

## F. Catatan sumber data (dicek 3 Desember 2026)

Sesuai aturan proyek, sumber yang berubah/mati diganti alternatif **gratis**:

- **Tokocrypto**: endpoint candle `/IDR` publik tidak lagi diperbarui (data berhenti 29 November 2025; `ccxt` juga gagal mengurai). Kode tetap mencoba Tokocrypto lebih dulu, tapi kalau datanya basi otomatis pindah ke harga global `/USDT` (Gate → KuCoin → OKX) dikali kurs USD/IDR Yahoo (`IDR=X`). Daftar koin Tokocrypto (`load_markets`) masih berfungsi.
- **Situs BEI**: diproteksi Cloudflare sehingga tidak bisa diambil script. Daftar emiten dan kapitalisasi pasar diambil dari screener Yahoo Finance (bursa JKT); cadangan `data/idx_manual.csv`.
- **Daftar holdings ETF iShares**: endpoint CSV kini mengembalikan halaman HTML. Universe saham US diambil dari screener Nasdaq (harga ≥ US$1, kapitalisasi ≥ US$300 juta), lalu disaring daftar Ajaib.
- **FLOQ**: halaman `/pasar` hanya menampilkan sebagian koin tanpa API publik. Tambahkan koin FLOQ lain ke `data/crypto_listings_manual.csv` bila perlu.
- **Ajaib**: daftar saham AS diambil dari `ajaib.co.id/saham-amerika/aset?page=N`.
- Dari jaringan rumah Indonesia, beberapa exchange global (Binance, KuCoin, OKX) diblokir ISP; GitHub Actions dan Supabase tidak terpengaruh. Gate dapat diakses dari keduanya.
