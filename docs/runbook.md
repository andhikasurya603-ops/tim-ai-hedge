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
   - Groq: <https://console.groq.com/docs/models>. Default kode: `openai/gpt-oss-120b` (`llama-3.3-70b-versatile` sudah dicabut Groq, Desember 2026).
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
   npx supabase db push --remote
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
   Fase 2 menambah: `SEC_USER_AGENT`, `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `CRYPTOPANIC_TOKEN` (opsional), `IDX_RELAY_URLS`, `IDX_RELAY_SECRET` (lihat A.6).
   Fase 3 menambah: `ETHERSCAN_API_KEY`, `HELIUS_API_KEY` (lihat A.7).
   Opsional: `COINGECKO_API_KEY` (lihat A.8), `DEEPSEEK_API_KEY` (lihat A.9).
4. Tab *Variables* (opsional): `GEMINI_MODEL`, `GROQ_MODEL`.
5. *Settings → Actions → General → Workflow permissions*: pilih **Read and write** (dipakai workflow `keepalive`).

### 5. Token GitHub untuk `/cek`

1. <https://github.com/settings/personal-access-tokens/new> (Fine-grained).
2. *Repository access*: hanya repo ini. *Permissions → Repository → Actions*: **Read and write**. Lainnya biarkan.
3. Salin token → `npx supabase secrets set GITHUB_TOKEN=<token> GITHUB_REPO=<pemilik>/<repo>`.

### 6. Akun tambahan Fase 2 (intel & tesis)

Semua gratis, tanpa kartu. Tambahkan sebagai **GitHub Secrets** (A.4.3).

1. **SEC EDGAR** (`SEC_USER_AGENT`): tidak perlu daftar. SEC hanya meminta identitas di header.
   Isi dengan nama dan email, mis. `Andhika Hedge andhika@contoh.com`. Wajib ada tanda `@`; tanpa ini kolektor SEC dilewati.
2. **Reddit** (`REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`):
   1. Masuk Reddit → buka <https://www.reddit.com/prefs/apps> → *create another app*.
   2. Nama bebas, pilih tipe **script**, *redirect uri* isi `http://localhost:8080`.
   3. Kode di bawah nama app = `REDDIT_CLIENT_ID`. Nilai *secret* = `REDDIT_CLIENT_SECRET`.
   Tanpa kunci ini, sumber Reddit dilewati (tercatat di log, tidak mengganggu sumber lain).
3. **CryptoPanic** (opsional, `CRYPTOPANIC_TOKEN`): daftar di <https://cryptopanic.com/developers/api/> → salin *auth token*. Tanpa token, sumber ini dilewati.
4. **Relai BEI** (`IDX_RELAY_SECRET`, `IDX_RELAY_URLS`): situs BEI kadang memblokir IP runner GitHub. Relai meneruskan permintaan hanya ke domain BEI.
   1. Buat kata sandi acak (cara A.1.5). Ini `IDX_RELAY_SECRET`.
   2. Relai pertama (Supabase):
      ```
      npx supabase secrets set IDX_RELAY_SECRET=<rahasia>
      npx supabase functions deploy idx-relay --no-verify-jwt
      ```
      URL-nya: `https://<ref>.supabase.co/functions/v1/idx-relay`.
   3. Relai kedua (opsional, Cloudflare Workers gratis): dashboard Cloudflare → *Workers & Pages* → *Create Worker* → tempel isi `relay/cloudflare-worker.js` → *Deploy*. *Settings → Variables* → tambah secret `IDX_RELAY_SECRET` (nilai sama).
   4. GitHub Secret `IDX_RELAY_URLS` = daftar URL relai dipisah koma, mis. `https://<ref>.supabase.co/functions/v1/idx-relay,https://nama.akun.workers.dev`.
5. Terapkan skema baru dan deploy ulang fungsi yang berubah:
   ```
   npx supabase db push --remote
   npx supabase functions deploy bot --no-verify-jwt
   npx supabase functions deploy monitor --no-verify-jwt
   ```
   Skema `0003_intel.sql` menambah tabel intel, tesis, katalis, reputasi sumber, cache tokenomics, dan kuota AI harian.
6. Workflow baru otomatis aktif setelah di-push ke `main`: `intel` (tiap 30 menit) dan `evening` (17.05 WIB hari kerja = ringkasan sore, 20.00 WIB tiap hari = briefing malam).

### 7. Akun tambahan Fase 3 (on-chain, listing, whale)

Semua gratis, tanpa kartu. Tambahkan sebagai **GitHub Secrets** (A.4.3).

1. **Etherscan** (`ETHERSCAN_API_KEY`): daftar di <https://etherscan.io/register> → *API Keys* → *Add*. Satu kunci berlaku untuk Ethereum, Base, BSC, Arbitrum, dan Polygon (API V2). Kuota gratis ±100.000 panggilan/hari; kode memakai paling banyak 80% (`settings.onchain_budget`).
   Syarat kunci gratis: repo publik **wajib** mencantumkan atribusi Etherscan. Kalimatnya sudah ada di `README.md` ("Powered by Etherscan.io APIs"); jangan dihapus.
   Tanpa kunci ini, data EVM diambil lewat RPC publik gratis (lebih lambat, riwayat lebih pendek).
2. **Helius** (`HELIUS_API_KEY`): daftar di <https://dashboard.helius.dev> (paket *Free*) → salin *API Key*. Kuota gratis ±1 juta kredit/bulan; kode memakai paling banyak 80%.
   Tanpa kunci ini, koin Solana tidak dipantau on-chain (diberi tahu sekali lewat Telegram).
3. Terapkan skema dan deploy ulang fungsi:
   ```
   npx supabase db push --remote
   npx supabase functions deploy monitor --no-verify-jwt
   npx supabase functions deploy bot --no-verify-jwt
   ```
   Skema `0004_onchain.sql` menambah tabel kontrak token, label dompet, aktivitas dompet, listing exchange, kesehatan koin, kursor, dan `settings.market_alert` (ambang alert darurat pasar dan aturan ARB).
4. Workflow baru otomatis aktif setelah di-push ke `main`: `listing` (tiap 10 menit) dan `onchain` (tiap 15 menit).
5. Setelah uji asap Fase 3 (B.6) berhasil, nyalakan rekomendasi kilat:
   ```sql
   insert into settings (key, value) values ('flash_enabled', 'true')
   on conflict (key) do update set value = 'true';
   ```
   Sebelum ini dijalankan, listing baru dan sinyal on-chain hanya dicatat sebagai intel tanpa rapat kilat.

### 8. Kunci Demo CoinGecko (opsional, `COINGECKO_API_KEY`)

Tanpa kunci, CoinGecko tetap jalan dengan batas publik yang kecil (job on-chain pernah gagal mengambil alamat kontrak karena batas ini). Kunci Demo gratis, tanpa kartu: 10.000 panggilan/bulan, 100 per menit.

1. Buka <https://www.coingecko.com/en/api/pricing> → pilih **Demo** (gratis) → daftar dengan email.
2. Masuk ke *Developer Dashboard* → *Add New Key* → salin kunci (diawali `CG-`).
3. GitHub → *Settings → Secrets and variables → Actions → New repository secret*: nama `COINGECKO_API_KEY`, isi kuncinya.
4. Tidak perlu deploy ulang. Job berikutnya otomatis memakai kunci ini (header `x-cg-demo-api-key`).

Jangan kirim kuncinya lewat chat; cukup simpan di GitHub Secrets (dan `.env` lokal kalau perlu uji lokal).

### 9. DeepSeek (AI utama, berbayar kecil, `DEEPSEEK_API_KEY`)

Disetujui Andhika 4 Desember 2026. DeepSeek dipanggil lebih dulu; kalau gagal atau saldonya habis, analisis pindah ke Gemini lalu Groq (gratis). Saldo habis (HTTP 402) memicu pemberitahuan Telegram paling banyak sekali sehari. Biaya dibatasi jatah panggilan harian (`settings.ai_budget`, maksimal 190 panggilan/hari) dan saldo prabayar.

1. Daftar di <https://platform.deepseek.com> → *Top up* saldo (prabayar).
2. *API keys* → *Create new API key* → salin (diawali `sk-`). Jangan kirim kuncinya lewat chat.
3. Simpan di `.env` lokal: `DEEPSEEK_API_KEY=sk-...`.
4. GitHub → *Settings → Secrets and variables → Actions*:
   - *Secrets*: `DEEPSEEK_API_KEY`.
   - *Variables* (opsional): `DEEPSEEK_MODEL` (default `deepseek-flash`; pilihan lain `deepseek-v4-pro`, ±4× lebih mahal).
5. Pantau pemakaian dan saldo di dashboard DeepSeek (*Usage*).

**Batas biaya bulanan** (disetujui Andhika 4 Desember 2026: Rp75.000-100.000 per bulan). Kode menghitung biaya tiap panggilan dari jumlah token dan tarif resmi (`hedge/agents/ai_cost.py`; jam sibuk 08.00-11.00 dan 13.00-17.00 WIB Senin-Jumat, di luar itu tarif separuh) lalu menjumlahkannya per bulan di `settings.deepseek_spend`.
- Mulai **Rp75.000** (target): job terjadwal memakai Gemini/Groq gratis lebih dulu; `/cek` tetap DeepSeek. Pemberitahuan Telegram sekali.
- Pada **Rp100.000** (maks): DeepSeek tidak dipakai sampai tanggal 1 bulan berikutnya (WIB). Pemberitahuan Telegram sekali.
- Job `intel` di jam sibuk selalu memakai Gemini/Groq lebih dulu. Rapat pagi (06.30 WIB), ringkasan sore (17.05 WIB), briefing malam (20.00 WIB), dan rapor Minggu sudah di luar jam sibuk.
- Mengubah batas (mis. bulan depan):
  ```sql
  insert into settings (key, value) values ('deepseek_cap', '{"target_rp": 75000, "maks_rp": 100000}')
  on conflict (key) do update set value = excluded.value;
  ```
- Melihat biaya bulan ini: `select value from settings where key = 'deepseek_spend';`
- Angka ini taksiran kode (kurs USD/IDR harian); tagihan sebenarnya tetap di dashboard DeepSeek. Kalau tarif DeepSeek berubah, perbarui `PRICES_PEAK_USD` dan `PEAK_UTC` di `hedge/agents/ai_cost.py`.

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
4. **Fase 2** (lokal, kering; tidak mengirim Telegram dan tidak menulis status kolektor):
   ```
   .venv\Scripts\python scripts\smoke.py --dry-run --phase 2
   ```
   Harus tercetak `intel: N item baru dari ≥3 sumber`, satu ringkasan sore (hari bursa terakhir), dan briefing malam.
   Lalu di GitHub: *Actions → intel → Run workflow* dan *Actions → evening → Run workflow* (pilih `sore`/`malam`).
   Di Telegram: `/cek BBCA` dan `/cek ETH crypto` harus memuat seksi Berita & keterbukaan informasi, Rumor, Katalis, Tesis (dan Tokenomics untuk crypto). `/tesis BBCA` menampilkan tesis tersimpan.
6. **Fase 3** (lokal, kering; butuh `ETHERSCAN_API_KEY` dan `HELIUS_API_KEY` di environment untuk hasil lengkap):
   ```
   .venv\Scripts\python scripts\smoke.py --dry-run --phase 3
   ```
   Harus tercetak hasil `listing` (perubahan per exchange), `onchain` (koin dipantau, sinyal, boleh kosong), kuota Etherscan/Helius yang terpakai, dan cek kesehatan PEPE.
   Lalu di GitHub: *Actions → listing → Run workflow* dan *Actions → onchain → Run workflow*.
   Di Telegram: `/cek PEPE crypto` harus memuat seksi Kesehatan koin dan Whale; `/cek BBCA` memuat seksi Whale (arus asing).
   Laporan pagi berikutnya memuat seksi **🆕 Listing & Micin** (kalau ada listing baru 24 jam) dan **🐋 Whale**.
7. Satu jam pasar buka: tabel `events` terisi kalau ada level tersentuh, `settings.monitor_heartbeat` selalu baru, log fungsi `monitor` bersih.
8. **Fase 4** (lokal, kering; tidak mengirim Telegram dan tidak menulis DB):
   ```
   .venv\Scripts\python scripts\smoke.py --dry-run --phase 4
   ```
   Harus tercetak `backtest selesai dalam N detik` beserta hasil backtest 3 bulan (sampel 30 aset per pasar), lalu rapor mingguan versi kering.
   Lalu di GitHub: *Actions → weekly → Run workflow*. Rapor mingguan masuk Telegram.
   **Uji tombol** (sekali, setelah migrasi 0006–0008 terpasang). Nilai uji sama dengan aturan sekarang, jadi versi baru isinya tidak berubah. Di Supabase → *SQL Editor*:
   ```sql
   insert into rule_proposals (params_diff, rationale, base_version)
   values ('{"MIN_RR.default": 2.0}', 'Uji tombol', (select max(version) from rules)) returning id;
   ```
   Kirim pesan uji dengan tombol (ganti `<ID>` dengan hasil di atas), dari folder proyek (butuh `TELEGRAM_BOT_TOKEN` dan `TELEGRAM_CHAT_ID` di environment):
   ```
   .venv\Scripts\python -c "from hedge.notify import telegram; telegram.send('Uji tombol usulan', reply_markup={'inline_keyboard': [[{'text': 'Setuju', 'callback_data': 'rp:<ID>:ok'}, {'text': 'Tolak', 'callback_data': 'rp:<ID>:no'}]]})"
   ```
   Tekan **Setuju**: bot membalas "✅ Usulan disetujui…". Tekan lagi: "Usulan ini sudah diproses atau kedaluwarsa." Cek `select version, created_by from rules order by version;` → versi bertambah satu dengan `created_by = andhika` (isinya sama dengan versi sebelumnya).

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
-- Fase 2: intel terbaru, kuota AI hari ini, tesis, kegagalan per sumber intel
select fetched_at, kind, source, importance, credibility, title from intel_items order by fetched_at desc limit 30;
select value from settings where key in ('ai_budget', 'ai_used');
select market, symbol, version, updated_at from theses order by updated_at desc limit 20;
select job, started_at, ok, error from runs where job like 'intel%' order by started_at desc limit 20;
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
| "⚠️ Sumber intel Keterbukaan Informasi BEI gagal" | IP runner diblokir BEI, relai mati, atau format JSON BEI berubah | Cek `IDX_RELAY_URLS`/`IDX_RELAY_SECRET` (A.6.4), log fungsi `idx-relay`. Kalau format berubah, perbaiki `parse_idx_announcements` di `hedge/intel/official.py`. Alert diulang paling cepat 6 jam sekali. |
| "⚠️ Sumber intel SEC EDGAR gagal" | `SEC_USER_AGENT` kosong/tanpa email, atau SEC membatasi (HTTP 403/429) | Isi secret dengan format `Nama email@domain`. Kode sudah membatasi ±8 permintaan/detik. |
| "⚠️ Sumber intel BEI gagal: hasil terpotong" | Lebih dari 3.000 pengumuman sejak keberhasilan terakhir (biasanya setelah job mati berhari-hari) | Kursor tidak dimajukan supaya tidak ada yang dianggap terbaca. Jalankan `python -m hedge.intel.official --backfill` dari komputer rumah, atau tunggu: celah > 7 hari dilewati otomatis. |
| "⚠️ Sumber intel <id> gagal: gagal 6 kali berturut-turut" | Feed berita/rumor mati, pindah alamat, atau jadi berbayar | Cari alamat feed baru yang gratis dan ganti di `data/sources.yaml` (bagian G), atau hapus barisnya. Jangan ganti dengan sumber berbayar. |
| "⚠️ Job intel berjalan dengan gangguan: ..." | Satu langkah job intel gagal (mis. penilaian AI, tesis, simpan klaster); job tetap jalan | Lihat daftar langkah di pesan. Maks sekali per 6 jam. Kalau yang gagal "Simpan intel", job ditandai gagal penuh dan kursor tidak maju. |
| Berita dari satu media hilang | RSS media itu pindah alamat atau mati | Buka alamatnya di browser. Ganti `url` atau hapus barisnya di `data/sources.yaml` (bagian G). |
| Reddit/CryptoPanic tidak pernah muncul | kunci belum diisi | Isi secret di A.6. Tanpa kunci sumber itu sengaja dilewati. |
| "Kuota AI ... habis" / `/cek` membalas kuota habis | jatah harian di `settings.ai_budget` terpakai | Tunggu reset 00.00 WIB, atau naikkan angka di `ai_budget` (bagian I) bila kuota Gemini/Groq masih cukup. |
| "⚠️ Job intel/evening tidak jalan" (dari monitor) | workflow gagal atau dimatikan GitHub | *Actions → intel/evening*, baca log, *Run workflow*. Lihat bagian E kalau *disabled*. |
| Ringkasan sore tidak datang | hari libur bursa (tidak ada candle IHSG) | Normal: ringkasan sore sengaja dilewati saat libur. Briefing malam tetap jalan. |
| "⚠️ Kuota Etherscan/Helius hampir habis (≥ 80%)" | pemantauan on-chain memakai banyak panggilan (banyak koin dipantau) | Otomatis: job `onchain` turun ke tiap 60 menit sampai reset (Etherscan 00.00 WIB, Helius awal bulan). Untuk menurunkan frekuensi permanen lihat bagian J. |
| "⚠️ Kuota Etherscan hari ini habis" | anggaran harian terpakai | Otomatis pindah ke RPC publik gratis sampai 00.00 WIB. Tidak perlu tindakan. |
| "⚠️ Kuota Helius bulan ini habis" / "HELIUS_API_KEY belum di-set" | anggaran bulanan terpakai / kunci kosong | Koin Solana berhenti dipantau sampai awal bulan. Isi kunci (A.7.2) bila belum. |
| "⚠️ Job on-chain berjalan dengan gangguan: ..." | satu langkah job `onchain` gagal (harga, kontrak, explorer) | Lihat langkah di pesan. Maks sekali per 6 jam. Kalau berulang, buka log *Actions → onchain*. |
| "⚠️ Daftar koin X tiba-tiba kehilangan banyak koin sekaligus" | halaman exchange sedang maintenance atau hanya tampil sebagian | Otomatis: status listing/delist exchange itu tidak diubah selama > 20% koin aktifnya hilang. Kalau berlangsung berjam-jam, cek halaman exchange dan fungsi di `hedge/data/listings.py`. |
| "⚠️ Daftar koin X gagal diambil; pemantau listing exchange itu dijeda" | halaman daftar koin exchange berubah | Pemantau listing exchange itu berhenti sementara (tidak ada alarm palsu "delist"). Perbaiki fungsi di `hedge/data/listings.py`. |
| "⚠️ Job onchain/listing basi" (dari monitor) | workflow gagal, `GITHUB_TOKEN` monitor bermasalah, atau jadwal GitHub tidak memicu | *Actions → onchain/listing*, baca log, *Run workflow*. Lihat `settings.cron_dispatched` (penjadwal cadangan di `monitor` memicu semua workflow terjadwal lewat `workflow_dispatch` setiap menit dari `pg_cron`). Lihat bagian E kalau *disabled*. |
| "🚨 BTC turun X% dalam 1 jam" terlalu sering/jarang | ambang `btc_drop_1h` atau `cooldown_h` | Ubah `settings.market_alert` (bagian J). |
| Alert ARB untuk saham papan akselerasi/pemantauan khusus salah batas | papan saham tidak diketahui monitor (default papan utama) | Isi `boards` di `settings.market_alert` (bagian J). |
| Seksi Whale /cek: "Arus asing: data BEI tidak tersedia" | situs BEI memblokir dan relai mati | Sama dengan baris BEI di atas (cek relai A.6.4). |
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
- **Tokocrypto dari GitHub Actions** (dicek 4 Desember 2026): server Tokocrypto membalas HTTP 451 untuk IP AS (runner GitHub), sehingga deteksi listing Tokocrypto sempat mati. Daftar pasar (`/open/v1/common/symbols`) dan klines kini dicoba langsung dulu, lalu lewat relai Supabase `idx-relay` (region Tokyo, sudah lolos). Daftar host yang boleh direlai ada di `supabase/functions/idx-relay/index.ts` dan `hedge/data/relay.py` (harus sama). Workflow `cek`, `listing`, `morning`, `onchain`, `intel`, `evening`, dan `weekly` memakai secret `IDX_RELAY_URLS` dan `IDX_RELAY_SECRET`.
- **Situs BEI**: diproteksi Cloudflare sehingga tidak bisa diambil script. Daftar emiten dan kapitalisasi pasar diambil dari screener Yahoo Finance (bursa JKT); cadangan `data/idx_manual.csv`.
- **Daftar holdings ETF iShares**: endpoint CSV kini mengembalikan halaman HTML. Universe saham US diambil dari screener Nasdaq (harga ≥ US$1, kapitalisasi ≥ US$300 juta), lalu disaring daftar Ajaib.
- **FLOQ**: halaman `/pasar` hanya menampilkan sebagian koin tanpa API publik. Tambahkan koin FLOQ lain ke `data/crypto_listings_manual.csv` bila perlu.
- **Ajaib**: daftar saham AS diambil dari `ajaib.co.id/saham-amerika/aset?page=N`.
- Dari jaringan rumah Indonesia, beberapa exchange global (Binance, KuCoin, OKX) diblokir ISP; GitHub Actions dan Supabase tidak terpengaruh. Gate dapat diakses dari keduanya.
- **Keterbukaan informasi BEI**: `www.idx.co.id` diproteksi Cloudflare; JSON resmi yang sama tersedia terbuka di `https://www.idx.id/primary/ListedCompany/GetAnnouncement`. Kode mencoba langsung lebih dulu, lalu lewat relai (A.6.4). Tidak pernah memakai media sebagai pengganti fakta resmi.
- **Indeks sektoral IDX**: data yfinance untuk indeks sektor BEI hanya 1 baris. Rotasi dan ringkasan sore memakai ringkasan indeks resmi `idx.id` (`GetIndexSummary`).
- **Pengumuman exchange**: halaman pengumuman Tokocrypto/Pintu/Triv/FLOQ tidak bisa dibaca script (404/JS-only) dan Binance memblokir runner AS. Penggantinya: (a) selisih daftar koin harian keempat exchange lokal (koin baru/hilang) dan (b) API pengumuman resmi KuCoin. Pengumuman maintenance/delisting dari exchange lokal tidak tertangkap.
- **Token unlock**: API `/emissions` DefiLlama kini berbayar (HTTP 402). Dipakai dataset terbuka `defillama-datasets.llama.fi/emissions/<slug>`, hanya untuk koin yang bisa dibeli. Persentase suplai beredar "tidak diketahui" bila datanya tidak ada (tidak dianggap nol).
- **Narasi crypto**: kategori CoinGecko tidak punya perubahan 7 hari; kode menyimpan snapshot harian (30 hari) dan memakai perubahan 24 jam sampai riwayat cukup.
- **Media**: RSS Bisnis.com (403) dan Kontan (tidak terjangkau) tidak dipakai. Subreddit Indonesia `r/finansial` belum terverifikasi; kalau 404, sumber itu dilewati dengan peringatan di log.
- **13F**: dicatat bahwa manajer besar (`data/sec_13f_managers.csv`) menyerahkan 13F. Ringkasan pemegang institusi per saham US (porsi institusi, 5 pemegang terbesar, perubahan jumlah saham di laporan 13F terakhir) diambil gratis dari Yahoo lewat `yfinance` (dicek 4 Desember 2026).
- **Laporan kepemilikan KSEI** (dicek 4 Desember 2026): lampiran PDF pengumuman "Laporan Kepemilikan" di `www.idx.co.id` ditolak untuk script (403). Berkas yang sama diambil dari `www.idx.id` (langsung, lalu relai). Job intel mengurai maks 25 PDF per jalan: pemilik, hak suara sebelum dan sesudah, perubahan lembar, harga rata-rata transaksi, direksi/komisaris, pengendali. Baris transaksi di PDF bisa terpotong pergantian halaman, jadi angka utama selalu selisih kepemilikan resmi (sebelum vs sesudah); harga rata-rata hanya dari baris yang terbaca. PDF gagal dibaca: pengumuman tetap tampil sebagai judul.
- **Arus asing BEI** (dicek 4 Desember 2026): `https://www.idx.co.id/primary/TradingSummary/GetStockSummary?date=YYYYMMDD` (gratis, tanpa kunci; lewat relai yang sama dengan keterbukaan informasi). Kolom `ForeignBuy`/`ForeignSell` dalam **lembar**; nilai rupiah dihitung kode = lembar × harga rata-rata hari itu (`Value`/`Volume`). Akhir pekan/libur: data kosong.
- **Groq** (dicek 4 Desember 2026): model `llama-3.3-70b-versatile` sudah tidak tersedia. Diganti `openai/gpt-oss-120b` (gratis, mendukung mode JSON); variabel GitHub `GROQ_MODEL` sudah diisi nilai ini.
- **Supabase proyek baru** (dicek 4 Desember 2026): tabel di schema `public` tidak lagi otomatis bisa diakses `service_role` (gejala: `permission denied for table settings`, monitor membalas 500). Migrasi `0005_grants.sql` memberi hak hanya ke `service_role`; `anon`/`authenticated` tetap tanpa akses.
- **Reddit** (dicek 4 Desember 2026): pembuatan app API baru ditutup ("Max clients have been reached"; harus lewat pendaftaran dan persetujuan Reddit). RSS publik Reddit juga menolak (404/429). `REDDIT_CLIENT_ID`/`REDDIT_CLIENT_SECRET` dibiarkan kosong; sumber Reddit dilewati otomatis. Kalau suatu saat Reddit menyetujui pendaftaran gratis, isi kedua secret itu.
- **CryptoPanic** (dicek 4 Desember 2026): API kini berbayar. `CRYPTOPANIC_TOKEN` dibiarkan kosong; sumber ini dilewati. Berita crypto tetap dari RSS media dan kanal Telegram publik.
- **Supabase CLI**: `npx supabase db push` kini menarget database lokal; untuk proyek online wajib `--remote`.
- **GoPlus Security** (cek kesehatan koin): API publik tanpa kunci. Kalau gagal, cek kesehatan dianggap **tidak lolos** (aman).
- **RPC publik EVM** (cadangan tanpa kunci Etherscan, dicek 4 Desember 2026): publicnode Arbitrum kini meminta token untuk `eth_getLogs`, jadi Arbitrum memakai RPC resmi gratis `arb1.arbitrum.io/rpc` (publicnode sebagai cadangan). publicnode Ethereum hanya menyimpan log ±1–2 hari terakhir: kalau job `onchain` mati lebih lama tanpa `ETHERSCAN_API_KEY`, celah itu dilewati. Daftar RPC ada di `PUBLIC_RPC` (`hedge/onchain/evm.py`); RPC di daftar dicoba berurutan.
- **Router DEX / bot MEV**: router atau agregator DEX yang meneruskan token dari pool bisa terbaca sebagai pembeli "akumulasi berulang". Router umum (1inch, 0x, Uniswap, PancakeSwap) sudah ada di `data/dex_contracts.csv` dan diperlakukan seperti pool. Kalau sinyal seperti itu muncul berulang dari alamat kontrak lain, cek di explorer; kalau memang router/agregator/bot, tambahkan ke `data/dex_contracts.csv` (kolom `chain,address,name`). Jangan masukkan router ke `exchange_wallets.csv`: penjualan lewat router akan terbaca sebagai kiriman ke exchange.

- **Harga crypto rupiah** (dicek 4 Desember 2026): sumber pertama kini **Indodax** (`indodax.com/tradingview/history_v2`, candle harian dan per jam IDR, gratis tanpa kunci). Indodax hanya dipakai sebagai sumber harga, bukan tempat beli. Koin yang tidak ada di Indodax, datanya basi (lebih dari 3 hari), atau pasarnya tipis (nilai transaksi harian median < Rp100 juta) pindah ke Tokocrypto lalu harga global × kurs. Harga global kini dicoba dari **Binance market data** (`data-api.binance.vision`, tanpa kunci, riwayat sampai 800 hari) lebih dulu, lalu Gate → KuCoin → OKX. Indodax dan Binance market data ikut dalam daftar host relai (dari runner AS dicoba langsung dulu; kalau diblokir, lewat relai Tokyo yang sudah diuji 200).
- **Kurs USD/IDR cadangan** (dicek 4 Desember 2026): kalau Yahoo `IDR=X` gagal, kurs diambil dari `open.er-api.com` lalu Frankfurter. Snapshot makro (agent Makro, porsi saham US) juga memakai cadangan ini.
- **CoinGecko**: semua panggilan lewat `hedge/data/coingecko.py`. Kunci Demo gratis opsional (A.8).
- **Suasana pasar crypto** (laporan pagi): Fear & Greed dari `api.alternative.me/fng` (wajib menyebut sumber "alternative.me", sudah tercetak di laporan), funding rate BTC dari Gate (`api.gateio.ws/api/v4/futures/usdt/funding_rate`; Binance/Bybit/OKX memblokir IP AS), pasokan stablecoin dari DefiLlama (`stablecoins.llama.fi/stablecoincharts/all`). Sumber yang gagal disebut di "Sumber yang gagal".
- **Boost DexScreener** (`api.dexscreener.com/token-boosts/{top,latest}/v1`): koin micin atau listing baru yang sedang dipromosikan berbayar diberi peringatan di laporan pagi. Dicocokkan lewat alamat kontrak di tabel `token_contracts`, jadi koin yang kontraknya belum tersimpan tidak terdeteksi.
- **Derivatif per koin** (seksi Whale crypto): funding, open interest, likuidasi, dan rasio akun long:short dari Gate (`/futures/usdt/contracts/{KOIN}_USDT` dan `/contract_stats`). Koin tanpa kontrak futures di Gate: seksi dilewati.
- **Berita per kode aset**: Google News RSS dicari per kode (IDX `"KODE" saham`, US `"KODE" stock` atau nama perusahaan untuk kode ≤ 2 huruf, crypto `"Nama" crypto`) untuk rapat pagi (maks 40 aset) dan `/cek`.
- **DefiLlama TVL dan fee** (agent Tokenomics dan `/cek`): daftar protokol `api.llama.fi/lite/protocols2` (disimpan sehari di `data/cache/`), jaringan `/v2/chains`, fee dan pendapatan `/summary/fees/<slug>` atau `/overview/fees/<chain>`. Dicocokkan lewat id CoinGecko; koin yang bukan protokol/jaringan DeFi tidak punya data ini.
- **Whitepaper**: kalau CoinGecko tidak punya link whitepaper, kode mencari di beranda resmi proyek (urutan: whitepaper/litepaper, halaman tokenomics, docs). Halaman docs ikut membaca satu sub-halaman tokenomics. Link GitHub `blob` diubah ke berkas mentah.
- **Arus ETF spot AS** (BTC, ETH, SOL; seksi Whale crypto): tabel harian Farside Investors (`farside.co.uk/btc/`, `/eth/`, `/sol/`, gratis tanpa kunci, US$ juta). Satu kali unduh per koin per hari. Exchange netflow on-chain (CryptoQuant, Glassnode, Arkham, Whale Alert) berbayar atau butuh akun, jadi tidak dipakai; arus ETF yang menjadi jejak dana institusi untuk koin native. Kalau Farside memblokir runner, baris "ETF spot: data Farside gagal" muncul dan seksi lain tetap jalan.
- Riset lengkap sumber gratis (yang jalan dan yang mati): `docs/riset-sumber-data.md`.

## G. Sumber berita & rumor (`data/sources.yaml`)

Tiap baris satu sumber: `id` (unik, dipakai di skor reputasi), `type` (`rss`, `reddit`, `telegram_public`, `cryptopanic`), alamat (`url` untuk RSS, `name` untuk subreddit/kanal Telegram publik), `market` (`IDX`/`US`/`CRYPTO`), `default_kind` (`berita` atau `rumor`), dan `prior` (reputasi awal 0–1).

- **Menambah**: salin satu baris yang mirip, ganti `id` dan alamatnya. Pastikan feed bisa dibuka tanpa login. Pakai `prior` 0,5 untuk sumber baru yang belum terbukti.
- **Menghapus**: hapus barisnya. Riwayat item lama tetap tersimpan.
- Uji tanpa kirim apa pun: `.venv\Scripts\python scripts\smoke.py --dry-run --phase 2`. Sumber baru harus muncul di daftar `intel: ... dari N sumber`.
- Jangan menambah sumber berbayar atau yang butuh kartu.
- Feed tambahan 4 Desember 2026: Google News RSS (`gnews_ihsg`, `gnews_kripto`; tautannya lewat news.google.com), Detik Finance, Kontan Investasi, Liputan6 Bisnis, Okezone Ekonomi, Seeking Alpha, Nasdaq, Blockchainmedia.id, The Block, Bitcoin Magazine. Tempo Bisnis dan Blockworks tidak dipasang: feed-nya masih 200 tapi berhenti diperbarui (terakhir 26 November 2026 dan Januari 2026).

## H. Kalender makro tahunan (`data/macro_calendar.csv`, tiap Januari)

Kolom: `date,market,kind,title,source_url`. `kind` salah satu `fomc`, `inflasi`, `lainnya`.

1. **FOMC**: salin tanggal hari kedua tiap rapat dari <https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm>, `market` = `US`, `kind` = `fomc`.
2. **Inflasi AS (CPI)**: tanggal rilis dari <https://www.bls.gov/schedule/news_release/cpi.htm>, `market` = `US`, `kind` = `inflasi`.
3. **Inflasi Indonesia**: tidak perlu diisi. BPS merilis di hari kerja pertama tiap bulan dan kode menambahkannya otomatis sebagai perkiraan. Kalau BPS memakai tanggal lain, tulis baris manual (`market` = `IDX`, `kind` = `inflasi`).
4. **BI-Rate (RDG Bank Indonesia)**: BI menetapkan jadwal RDG setahun penuh, biasanya diumumkan akhir Desember (cari siaran pers "Bank Indonesia Tetapkan Jadwal Rapat Dewan Gubernur Bulanan Tahun 2027" di <https://www.bi.go.id>). Tulis tanggal **hari kedua** tiap RDG (hari pengumuman), `market` = `IDX`, `kind` = `lainnya`, judul "Pengumuman BI-Rate (hasil RDG Bank Indonesia ...)".
5. Commit dan push. File saat ini berisi FOMC 2026 dan BI-Rate Desember 2026; CPI AS, FOMC 2027, dan RDG BI 2027 sengaja belum diisi supaya tidak menebak tanggal.

Makro dunia lain (data tenaga kerja, CPI, PDB, keputusan bank sentral AS/Eropa/Tiongkok/Jepang/Inggris) diambil otomatis dari kalender ForexFactory minggu berjalan (`nfs.faireconomy.media/ff_calendar_thisweek.json`, gratis tanpa kunci, hanya dampak tinggi). Kalender minggu depan tidak tersedia di sana, jadi acara Senin baru diingatkan Minggu malam.

## I. Tesis, kuota AI, dan aturan rumor

- **Tesis hidup** dibuat atau diperbarui saat: (1) aset terpilih di rapat pagi, (2) kamu menjalankan `/cek`, (3) ada intel baru untuk aset yang punya tesis, rekomendasi terbuka, atau posisimu. Aset yang hanya masuk shortlist pagi **tidak** otomatis dibuatkan tesis (hemat kuota). Lihat dengan `/tesis KODE`.
- **Syarat gugur** dicek mesin tiap job intel. Level harga untuk syarat "harga tutup di bawah" diambil dari rekomendasi (atau dari stop loss posisimu bila tidak ada rekomendasi), bukan dari AI, dan memakai harga penutupan hari bursa terakhir yang sudah selesai. Tiap syarat memberi alert sekali selama kondisinya terpenuhi (tidak terulang walau tesis ditulis ulang), lalu siap memberi alert lagi setelah kondisinya pulih. Status ini ada di `settings.thesis_rule_state`.
- **Kuota AI harian** (reset 00.00 WIB) ada di `settings.ai_budget`: `morning` 34, `morning_cio` 6 (cadangan khusus CIO), `cek` 60, `intel` 80, `evening` 10. Pemakaian hari ini di `settings.ai_used`. Ubah angka dengan SQL `update settings set value = '{...}' where key = 'ai_budget';`.
- **Rumor** tidak pernah jadi satu-satunya alasan: pilihan CIO yang semua alasannya rumor dibuang otomatis.
- **Alert sentimen naik** (📈, dari job intel, tanpa tombol persetujuan): aset yang kabar positifnya menumpuk 48 jam terakhir. Skor: fakta resmi tinggi 3 / sedang 2, berita dan on-chain tinggi 2 / sedang 1, rumor kredibel 0,5 (maks 1, tidak pernah cukup sendirian), kabar negatif mengurangi; syarat skor ≥ 3. Harga 5 hari naik dengan volume ≥ 1,2× menambah urutan. Maks 5 per hari, 2 per job, satu aset sekali per 3 hari, tidak dikirim 22.00–06.00 WIB; crypto hanya koin yang bisa dibeli di aplikasimu. Status di `settings.sentiment_alerts`. Ini bukan rekomendasi: pakai `/cek` untuk level.
- **Pengingat kalender** (⏰, pesan terpisah setelah briefing malam 20.00 WIB): acara malam itu sampai lusa, tiap acara sekali (`settings.calendar_reminded`). Sentimen: dividen dan listing positif, unlock token negatif (kode); acara lain dinilai satu panggilan AI (anggaran `evening`) dari perkiraan vs angka sebelumnya dan berita; tanpa dasar "belum diketahui".
- **Perintah ringan**: `/whale KODE` dan `/berita KODE` menampilkan data hitungan kode lalu satu panggilan AI untuk bacaan tim (arah pemain besar / sentimen berita); `/berita` yang isinya hanya rumor selalu "belum jelas", dan tanpa berita maupun katalis tidak memanggil AI. `/whitepaper KODE` memakai penilaian tokenomics tersimpan 30 hari (diulang besoknya bila whitepaper gagal dibaca) ditambah satu panggilan AI untuk kesimpulan kesehatan proyek; `/bandingkan A B` satu panggilan AI. Semua memakai anggaran `cek` (±Rp50–170 per perintah). Bila AI mati atau kuota habis, data kode tetap terkirim; `/biaya` dibaca langsung oleh bot. Semua kecuali `/biaya` jalan lewat workflow `cek` (input `mode`).


## J. On-chain, listing, dan whale (Fase 3)

- **Kuota on-chain.** Anggaran harian Etherscan dan bulanan Helius ada di `settings.onchain_budget` (default 80% kuota gratis). Pemakaian di `settings.onchain_used`. Pada ≥ 80% anggaran, job `onchain` otomatis hanya jalan sekali per jam (run menit ke-15/30/45 dilewati) dan kamu diberi tahu sekali.
- **Menurunkan frekuensi permanen** (kalau kuota sering hampir habis): ubah jadwal di `.github/workflows/onchain.yml`, mis. `*/15 * * * *` → `*/30 * * * *`, lalu push. Atau kecilkan anggaran:
  ```sql
  update settings set value = '{"etherscan": 50000, "helius": 500000}' where key = 'onchain_budget';
  ```
  Koin yang dipantau hanya: posisimu, rekomendasi terbuka, shortlist pagi, dan listing baru 7 hari. Jadi jumlahnya ikut kecil kalau shortlist kecil.
- **Memperbarui `data/exchange_wallets.csv`** (dompet exchange yang tidak dihitung sebagai pembeli/whale):
  1. Buka alamat di explorer (Etherscan/BscScan/Basescan/Arbiscan/Polygonscan/Solscan) dan pastikan labelnya nama exchange (mis. "Binance 8").
  2. Tambah satu baris `chain,address,exchange` (chain memakai nama platform CoinGecko: `ethereum`, `base`, `binance-smart-chain`, `arbitrum-one`, `polygon-pos`, `solana`; singkatan `bsc`, `arbitrum`, `polygon` juga diterima).
  3. Commit dan push. Label dibaca ulang setiap job jalan.
  Dompet exchange Indonesia (Tokocrypto, Indodax, Pintu, dll.) belum punya label publik yang terverifikasi; tambahkan sendiri bila kamu tahu alamatnya dari sumber resmi.
- **Label CSV menang atas label otomatis**: alamat di `exchange_wallets.csv`, `dex_contracts.csv`, atau `team_wallets.csv` selalu memakai label CSV walau tabel `wallets` menyimpan label lain (mis. smart money).
- **Solana**: pemantauan memakai perubahan saldo 20 akun terbesar. Akun milik program (PDA: vault pool AMM, otoritas program) dilewati otomatis. Dompet exchange di Solana belum punya label; tambahkan manual ke `exchange_wallets.csv` (chain `solana`) bila kamu tahu alamatnya dari sumber resmi.
- **Smart money** dihitung seminggu sekali dari riwayat beli → jual dompet 90 hari (minimal 5 pasangan, menang ≥ 60%). Daftar ini **kosong beberapa minggu pertama** setelah job `onchain` berjalan, karena riwayat aktivitas baru mulai dikumpulkan. Alert "🧠 Smart money membeli" baru muncul setelah itu.
- **Alert darurat pasar** (monitor, tiap menit) dibaca dari `settings.market_alert`:
  ```json
  {"btc_drop_1h": -0.05, "cooldown_h": 6,
   "arb": {"temp_pct": 0.07, "temp_until": "2026-12-31", "bands": [[200, 0.35], [5000, 0.25], [null, 0.20]], "acceleration_pct": 0.10},
   "boards": {"KODE": "akselerasi"}}
  ```
  - `btc_drop_1h`: ambang turun BTC dalam 60 menit (−0,05 = −5%); `cooldown_h`: jeda minimal antar alert BTC.
  - `arb`: aturan Auto Rejection Bawah BEI. Aturan sementara 7% berlaku sampai **31 Desember 2026**; setelah itu tabel rentang harga normal dipakai otomatis. Kalau BEI mengubah aturan, perbarui nilai ini (tanpa deploy).
  - `boards` (opsional): papan saham selain papan utama (`akselerasi`, `pemantauan_khusus`, `pengembangan`).
  - Alert ARB hanya untuk saham yang direkomendasikan (masih terbuka) atau kamu pegang, sekali per hari per saham, dicek tiap 5 menit saat bursa buka. Alert suspensi dikirim job intel (bukan monitor) supaya tidak dobel.
- **Arus asing BEI** (seksi Whale) diambil dari ringkasan perdagangan harian BEI. Hari bursa yang sudah selesai disimpan di `settings` dengan kunci `idx_flow_YYYYMMDD` supaya tidak diunduh ulang. Baris lama boleh dihapus kapan saja:
  ```sql
  delete from settings where key like 'idx_flow_%' and key < 'idx_flow_' || to_char(now() - interval '60 days', 'YYYYMMDD');
  ```

## K. Belajar dari hasil (Fase 4)

### Membaca rapor mingguan (Minggu ±19.00 WIB)

Rapor datang sebagai beberapa pesan berurutan:

1. **Statistik**: per pasar · lapis · gaya, berapa rekomendasi yang selesai, persen menang, dan rata-rata R.
   - R = untung/rugi dibagi jarak harga masuk ke SL. `+1R` berarti untung sebesar risiko awal, `-1R` berarti kena SL penuh.
   - Separuh posisi dianggap dijual di TP1, sisanya di harga keluar terakhir.
   - **Per agent**: persen menang dan rata-rata R saat agent itu *mendukung*, lalu persen menang saat agent itu *menolak*. Agent yang bagus: angka saat mendukung tinggi, angka saat menolak rendah.
2. **Gambar kurva** portofolio simulasi 12 minggu (dari `equity_snapshots`). Belum muncul kalau datanya kurang dari 2 hari.
3. **Disiplin jurnal**: posisi yang kamu beli tanpa rekomendasi, yang masih ditahan lebih dari 24 jam setelah alert SL, yang dijual sebelum TP1 tanpa alert, dan rata-rata selisih harga belimu dari zona masuk (+ = beli lebih mahal).
4. **Auditor**: temuan minggu ini. Auditor baru mengusulkan perubahan kalau ada minimal 5 rekomendasi yang selesai.
5. **Reputasi sumber rumor**: berapa rumor yang terbukti dan yang meleset minggu ini.
6. Catatan "Backtest tidak mencakup penilaian AI." Backtest hanya menguji aturan angka (pemindai, SL, TP, RR), bukan pilihan AI.
7. **Usulan perubahan aturan** (kalau ada), satu pesan per usulan dengan tombol **Setuju** / **Tolak**.
   - Usulan hanya dikirim kalau backtest 18 bulan menunjukkan rata-rata R lebih baik dan max drawdown tidak lebih dari 1,2× aturan sekarang.
   - Tombol berlaku 7 hari. Setelah itu usulan kedaluwarsa.
   - Kalau aturan sudah berubah sejak usulan dibuat (mis. usulan lain sudah kamu setujui), usulan itu dibatalkan otomatis. Tiap usulan di-backtest dari aturan tertentu, jadi tidak boleh ditumpuk di atas aturan lain.
   - Backtest hanya menguji gaya swing. Gaya harian butuh data per jam, jadi tidak ikut.
   - Usulan untuk parameter yang tidak bisa di-backtest (cek kesehatan koin, anomali on-chain, bobot kredibilitas rumor, SL harian) hanya muncul sebagai temuan tanpa tombol. Kalau setuju, ubah lewat SQL seperti contoh "Mengembalikan aturan" (salin versi terbaru lalu ubah nilainya).
   - Menekan Setuju membuat versi aturan baru. Rekomendasi yang masih terbuka tetap memakai aturan lamanya sampai selesai.

Kalau ada bagian yang gagal, rapor menyebutnya di baris "⚠️ Bagian yang gagal". Kalau seluruh job gagal, Telegram mendapat pesan "Workflow weekly gagal" atau "Job weekly gagal".

### Mengembalikan aturan ke versi sebelumnya

Aturan tidak pernah diubah di tempat. Setiap versi tersimpan di tabel `rules`. Untuk kembali ke versi `N`, salin versi itu menjadi versi terbaru. Di Supabase → *SQL Editor*:

```sql
-- lihat daftar versi
select version, created_at, created_by, note from rules order by version;

-- jadikan isi versi 1 sebagai versi terbaru (ganti 1 dengan N)
insert into rules (version, params, created_by, note)
select (select max(version) from rules) + 1, params, 'andhika', 'Kembali ke versi ' || version
from rules where version = 1;
```

Job berikutnya langsung memakai versi terbaru. Rekomendasi yang masih terbuka tidak terpengaruh.

### Yang tidak bisa diubah Auditor

- `RISK_PCT` (risiko per transaksi), porsi modal maksimum, dan batas eksposur micin hanya bisa diubah manual lewat `hedge/config.py`, lalu commit dan push.
- Auditor hanya boleh menyentuh parameter di `hedge/rules.py` → `TUNABLE`, di dalam batasnya. Usulan di luar itu dibuang sebelum dikirim.

### Pasang Fase 4 di produksi

Urutan penting: **migrasi dulu, baru kode**. Kode Fase 4 membaca tabel `rules`.

1. `npx supabase db push --remote` (memasang `0006_learning.sql`, `0007_decide_proposal.sql`, dan `0008_proposal_base_version.sql`).
2. Deploy ulang fungsi bot: `npx supabase functions deploy bot --no-verify-jwt`. Lalu fungsi monitor dengan cara yang sama.
3. Pastikan webhook menerima tombol: `getWebhookInfo` harus menampilkan `allowed_updates` berisi `callback_query`. Kalau belum, jalankan ulang `setWebhook` di A.3 (dengan `secret_token` dan `allowed_updates = '["message","callback_query"]'`).
4. Push kode ke `main`. Workflow `weekly` aktif otomatis.

## L. Fitur pemantauan manual, portofolio, sentimen, dan ergonomi Telegram

- **Posisi manual (`/beli` dengan `sl`/`tp`, `/sl`, `/batal`):** `/beli BBCA 9.500 1lot sl 9.100 tp 10.300` menyimpan `stop_current`, `tp1_target`, dan `tp2_target` (migrasi `0009`). Monitor tetap memperbarui harga terakhir dan mengirim alert SL/TP walaupun tidak ada rekomendasi terbuka. Geser SL dengan `/sl KODE HARGA`, hapus posisi salah catat dengan `/batal [KODE]`.
- **Daftar pantauan (`/pantau`):** `/pantau BBCA`, `/pantau hapus BBCA`, `/pantau` disimpan di `settings.watchlist` dan ikut masuk fokus `morning`, `intel`, `onchain`, hasil laporan keuangan, PDF keterbukaan, serta alert sentimen turun.
- **Perintah AI tambahan:** `/portofolio` (eksposur, risiko terbuka, korelasi ≥ 0,70 + tinjauan AI) dan `/tanya <pertanyaan>` (berbasis data tersimpan, dengan pagar kode anti angka entry/TP/SL/porsi). Keduanya berjalan lewat workflow `cek` (anggaran `cek`).
- **Penjelasan alert monitor:** saat kena SL/TP/trailing/BTC turun −5%/ARB, `monitor` memicu workflow `cek` mode `alert_explain` (cooldown 30 menit di `settings.explain_cooldown`) tanpa menyimpan kunci AI di Supabase.
- **Menu perintah Telegram:** setelah deploy `bot`, jalankan `python scripts/set_bot_commands.py` sekali agar menu `/` di Telegram menampilkan semua perintah.
- **Pagar risiko portofolio:** batas total risiko terbuka 8% modal (`MAX_TOTAL_RISK_PCT`), rem drawdown otomatis (ekuitas turun ≥ 10% dari puncak → ukuran risiko dipotong separuh), dan estimasi biaya transaksi pulang-pergi di backtest (`ROUNDTRIP_FEE_PCT`).
- **Rapor akurasi sentimen:** setiap alert sentimen naik/turun dicatat di tabel `sentiment_alert_history`; `weekly` mengevaluasi return 1/3/5 hari dibanding indeks (IHSG/SPY/BTC) dan menampilkan saran penyetelan `MIN_SCORE`.
- **Arsitektur 3-tahap `/cek` pro trader:** indikator kode kini memuat tren mingguan (Weekly+Daily), posisi 52 minggu, deteksi overextended (> 2,5 ATR dari EMA20), dan kekuatan relatif 20 hari vs indeks; makro di-cache 4 jam (`settings.macro_cache`, ikut diisi rapat pagi). Panggilan AI `/cek` turun dari 7 menjadi 3 tahap: Analis Teknikal+Fundamental (`deepseek-flash`), Bear independen lintas-model (`Gemini`/`Groq` gratis dulu, cadangan `deepseek-flash`), dan Hakim Akhir Bull+CIO+Tesis Hidup (`deepseek-v4-pro`, otomatis turun ke `deepseek-flash` bila RR gagal, aset tidak tersedia, atau biaya bulanan ≥ 75% target).



