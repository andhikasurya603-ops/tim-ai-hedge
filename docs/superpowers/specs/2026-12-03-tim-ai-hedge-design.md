# Tim AI Hedge Fund Pribadi — Saham Indo, Saham US & Crypto

Dokumen desain · Versi 5 · 3 Desember 2026 · Pemilik: Andhika

## 1. Maksud dan alasan

Andhika ingin tim AI yang bekerja seperti desk riset dan trading profesional ala Wall Street. Tim mencari peluang di saham Indonesia, saham US, dan crypto, dari aset paling aman sampai koin micin, memakai semua metode: fundamental, teknikal, mengikuti whale, berita, keterbukaan informasi, rumor, on-chain, tesis, dan whitepaper. Hasilnya rekomendasi beli lengkap dengan TP/SL, dan alert saat harga bergerak. Tujuan Andhika: keuntungan sebesar-besarnya.

Cara pikir profesional yang dipakai tim: keuntungan dikejar per rupiah risiko. Aset berisiko tinggi tetap diburu, tapi porsi modalnya kecil dan aturan keluarnya ketat.

Andhika memutuskan dan mengeksekusi sendiri lewat aplikasinya:
- Saham Indo: aplikasi sekuritas.
- Saham US: beli pecahan saham di Ajaib atau FLOQ.
- Crypto: Tokocrypto, FLOQ, Triv, dan Pintu.

Sistem ini penasihat, bukan robot yang mengeksekusi order. Proyek ini berdiri sendiri, terpisah dari Saham Terminal dan rencana-rencana sebelumnya.

## 2. Cakupan pasar

**Saham Indonesia (BEI)**
- Lapis 1: blue chip, likuid besar (setara LQ45/IDX30).
- Lapis 2: menengah.
- Lapis 3: kecil/lapis tiga, pergerakan liar, rawan "gorengan".

**Saham US** (dibeli pecahan, jadi harga per lembar tidak jadi penghalang)
- Lapis 1: mega/large cap (S&P 500, Nasdaq 100).
- Lapis 2: mid cap.
- Lapis 3: small cap. Penny stock di bawah US$1 tidak diambil (usulan Claude).
- Hanya saham yang tersedia di Ajaib atau FLOQ.

**Crypto: hanya koin yang sudah listing di Tokocrypto, FLOQ, Triv, atau Pintu**
- Majors: BTC, ETH, SOL dan sejenisnya.
- Altcoin: kapitalisasi menengah–besar.
- Micin: memecoin dan koin kapitalisasi kecil yang sudah listing di empat exchange itu.
- Koin baru: koin yang baru listing di empat exchange itu.
- Koin yang baru lahir di DEX ditunda ke masa depan (lihat §4).

Laporan selalu menyebut di aplikasi mana aset bisa dibeli.

## 3. Hasil yang diterima Andhika (Telegram)

- **Laporan pagi ±07.30 WIB**: maksimal 3 pilihan per pasar (saham Indo, saham US, crypto), plus seksi **Listing & Micin** untuk koin berisiko tinggi. Tiap pilihan berisi:
  - lapis, gaya (harian/swing/investasi), dan aplikasi tempat membeli
  - zona masuk, TP1, TP2, SL, rasio untung:rugi
  - skor keyakinan 1–10 dan porsi modal yang disarankan
  - ringkasan tesis, ringkasan debat bull vs bear, dan sumber-sumber yang dipakai

  Kalau tidak ada yang layak, laporan bilang "hari ini tidak ada".
- **Ringkasan sore ±17.05 WIB** (digeser dari 16.30 agar di luar jam sibuk DeepSeek, 4 Desember 2026): hasil sesi BEI dan keterbukaan informasi penting hari itu.
- **Briefing malam ±20.00 WIB**: persiapan sesi US dan kabar crypto.
- **Rekomendasi kilat** (di luar jadwal): hanya untuk koin yang sudah bisa dibeli di salah satu dari empat exchange (baru listing), dan untuk sinyal intel yang sangat kuat. Pengumuman listing yang belum aktif diperdagangkan cuma jadi intel, bukan rekomendasi beli. Isinya sama lengkap dengan rekomendasi pagi, dan ikut dicatat di rapor.
- **Alert harga**: zona masuk tersentuh, TP1 (ambil sebagian, lalu SL digeser ke harga modal), TP2, trailing stop, SL, kedaluwarsa.
- **Alert darurat**:
  - whale atau dompet tim proyek membuang koin
  - BTC turun tajam dalam 1 jam
  - koin di-delist dari exchange
  - saham lapis 3 kena ARB atau suspensi
  - keterbukaan informasi atau rumor besar tentang aset yang sedang direkomendasikan atau sedang kamu pegang
- **Alert intel**: dompet anomali atau smart money mengakumulasi sebuah koin; rumor baru dengan skor kredibilitas.
- **Perintah bot**:
  - `/cek BBCA`, `/cek NVDA`, `/cek PEPE`: analisis lengkap tim dari segala aspek yang sudah aktif untuk satu aset, ditutup keputusan layak beli, tunggu, atau hindari. Aset yang tidak ada di aplikasimu tetap dianalisis, tapi diberi tanda tidak direkomendasikan.
  - `/modal 10jt`: rupiah atau lot per pilihan, sesuai lapis dan skor keyakinan.
  - `/beli` dan `/jual`: mencatat transaksi nyatamu.
  - `/tesis BBCA`: memo tesis lengkap.
- **Rapor mingguan**:
  - win rate dan untung/rugi per pasar, lapis, gaya, dan agent
  - kurva portofolio simulasi
  - evaluasi disiplin dari jurnal
  - usulan perubahan aturan beserta hasil backtest, menunggu persetujuanmu

## 4. Tujuan, bukan-tujuan, anti-tujuan

**Tujuan**
- Menemukan peluang terbaik di tiga pasar dan semua lapis dengan semua metode di atas.
- Setiap rekomendasi tercatat sampai selesai dan dinilai, sehingga tim terbukti dan makin pintar dari minggu ke minggu.
- Biaya Rp0 per bulan, tanpa kartu kredit/debit. Pengecualian (disetujui Andhika, 4 Desember 2026): API DeepSeek berbayar kecil (prabayar) sebagai penyedia AI utama, batas biaya Rp75.000-100.000 per bulan (`settings.deepseek_cap`).

**Bukan tujuan (untuk sekarang)**
- Eksekusi order otomatis.
- Berburu koin yang baru lahir di DEX dan membelinya lewat dompet sendiri. Ditunda; bisa ditambah sebagai fase baru nanti.
- Dipakai orang lain selain Andhika.
- Data tick-by-tick atau alert dalam hitungan detik. Juga tidak ada dashboard web atau UI: semua keluaran dan permintaan analisis lewat Telegram, supaya sistem tetap ringan.

**Anti-tujuan (gagal walau secara teknis jalan)**
- Angka harga masuk, TP, SL, atau porsi modal dikarang AI. Semua angka dihitung kode dari data.
- Rekomendasi hanya berdasar rumor. Rumor boleh memicu riset, tapi tidak boleh jadi satu-satunya alasan beli.
- Klaim tanpa sumber. Setiap fakta di laporan punya sumber yang bisa dibuka.
- Rekomendasi aset yang tidak bisa dibeli di aplikasi Andhika.
- Memaksa rekomendasi setiap hari.
- Sistem mati diam-diam (kuota habis, jadwal gagal, sumber rusak) tanpa pemberitahuan ke Telegram.
- Muncul tagihan.

## 5. Batasan

- **Budget Rp0, tanpa kartu.** Ini menyingkirkan Oracle Cloud dan Firebase Cloud Functions (paket Blaze).
- **Kuota AI gratis terbatas** (Gemini API free tier; Groq free tier ±1.000 request dan 200.000 token per hari per model).
  - Penyaringan massal dikerjakan script.
  - Analisis mendalam (tesis, whitepaper, debat) cuma untuk shortlist, aset yang sedang direkomendasikan atau dipegang, dan permintaan `/cek`.
  - "Detail terkecil" untuk semua aset sekaligus tidak mungkin dengan kuota gratis.
- **Data saham gratis telat**: BEI ±15 menit.
- **Broker summary BEI tidak gratis.** Kode broker tidak ditampilkan real-time sejak 6 Desember 2021, dan datanya cuma ada di aplikasi sekuritas atau API berbayar. Di awal, whale saham Indo didekati lewat aliran dana asing dan anomali volume.
- **Rumor dari X/Twitter**: akses API-nya umumnya berbayar, jadi sumber rumor gratis diutamakan (§8). Dicek ulang saat membangun.
- **Data exchange crypto**:
  - Tokocrypto punya API publik untuk harga dan grafik.
  - FLOQ, Triv, dan Pintu belum terbukti punya API publik. Daftar koinnya diambil dari halaman publik (scraping) atau dicek berkala.
  - Untuk koin yang tidak ada di Tokocrypto, harga analisis dan alert memakai harga pasar global. Selisih dengan harga di aplikasi biasanya kecil, tapi bisa lebih besar di koin kecil.
- **Saham US di FLOQ**: per September 2026, FLOQ dan Ondo Finance baru menjajaki saham AS yang ditokenisasi. Ketersediaannya dicek saat membangun. Kalau belum ada, saham US mengikuti daftar di Ajaib.
- **Supabase free** berhenti kalau seminggu tanpa aktivitas database. Ini dicegah oleh pg_cron yang jalan tiap menit.
- **GitHub Actions**:
  - Jadwalnya bisa molor beberapa menit.
  - Repo dibuat publik supaya menitnya tidak terbatas. Repo privat cuma dapat sekitar 2.000 menit per bulan.
  - Kunci API disimpan di GitHub Secrets.

## 6. Pendekatan teknis

| Pendekatan | Trade-off | Keputusan |
|---|---|---|
| A. Server Oracle Cloud Always Free | Kontrol penuh; tapi wajib kartu, jatah gratis dipotong, server dirawat sendiri | Ditolak |
| B. GitHub Actions + Cloudflare Workers | Tanpa kartu; butuh database terpisah | Digantikan B' |
| Firebase | Scheduled functions wajib paket Blaze | Ditolak |
| **B'. GitHub Actions + Supabase + Telegram** | Dua layanan, Rp0, tanpa kartu; alert telat maks ±1 menit; tugas panjang di GitHub Actions | **Dipilih Andhika** |

- **GitHub Actions**: rapat pagi tim AI, ringkasan sore dan malam, pemindaian intel dan listing berkala, rekomendasi kilat, evaluasi mingguan, backtest.
- **Supabase**:
  - database: rekomendasi, tesis, intel, dompet, jurnal, posisi, portofolio simulasi
  - pg_cron + Edge Function untuk cek harga dan alert tiap menit
  - webhook bot Telegram untuk perintah dan tombol persetujuan
- **Telegram**: semua keluaran.

## 7. Struktur tim

**CIO (Kepala Investasi)** — AI. Memutuskan pilihan final dan porsi modal (dari tabel risiko di §11), boleh memveto rekomendasi analis, dan menulis laporan.

**Desk Riset**
- *Makro & Sentimen*: membaca suku bunga, rupiah, IHSG, indeks US, dominasi BTC, dan sentimen pasar. Hasilnya sikap hari itu (agresif, normal, atau bertahan), yang mengubah jumlah dan porsi rekomendasi.
- *Fundamental Saham Indo* dan *Fundamental Saham US*: laba, arus kas, utang, valuasi, kualitas manajemen, katalis. Penilaian juga dilihat dari kacamata beberapa investor legendaris (gaya Buffett, Graham, Lynch) dalam panggilan AI yang sama, pola yang dipinjam dari proyek open source AI Hedge Fund.
- *Tokenomics & Whitepaper*: membaca whitepaper dan dokumen proyek, yaitu kegunaan token, suplai, jadwal unlock/vesting, distribusi, tim, audit, dan red flag.
- *Event-driven*: laporan keuangan, dividen, aksi korporasi, IPO, listing koin, token unlock, jadwal FOMC dan data inflasi (kalender katalis).
- *Penjaga Tesis*: menyusun dan memperbarui tesis tiap aset (§9).

**Desk Intel**
- *Pemburu Berita & Keterbukaan Informasi* (§8).
- *Pemburu Rumor* (§8): setiap rumor diberi skor kredibilitas dan dicek silang.
- *Pelacak Rotasi*: sektor saham dan narasi crypto mana yang sedang dimasuki uang.

**Desk Trading**
- *Teknikal & Momentum*: tren, breakout, volume, struktur pasar, untuk semua pasar.
- *Whale Tracker*:
  - Saham US: Form 4 (orang dalam), 13D/13G, 13F.
  - Saham Indo: aliran dana asing dan anomali volume. Broker summary dipakai kalau nanti ada sumbernya.
  - Crypto: dompet besar dan dompet anomali (§10).
- *Desk Listing & Micin*: memantau pengumuman dan listing baru di empat exchange, memecoin yang sudah listing, volume, narasi, dan pergerakan whale.

**Komite**
- *Bull* dan *Bear*: memperdebatkan tiap kandidat yang lolos. CIO yang memutuskan.

**Desk Risiko**
- *Risk Manager* (script): zona masuk, TP1/TP2, SL, trailing, porsi modal (§11).
- *Cek Kesehatan Koin* (script): konsentrasi holder, jadwal unlock dekat, likuiditas di exchange, dan keamanan kontrak token (mis. GoPlus).
- *Auditor* (AI, mingguan): membedah rekomendasi yang kalah per agent, mengusulkan aturan baru, dan menilai disiplin dari jurnal.
- *Backtester* (script): menguji usulan aturan pada data historis sebelum diajukan ke Andhika.

## 8. Mesin intel: berita, keterbukaan informasi, rumor

**Sumber (kandidat gratis, ketersediaannya dicek saat membangun)**
- Saham Indo: keterbukaan informasi emiten di situs BEI, RSS media keuangan Indonesia, forum dan komunitas publik.
- Saham US: SEC EDGAR (8-K untuk kejadian material, Form 4, 13D/13G, 13F) lewat endpoint resmi tanpa API key; RSS media keuangan; Reddit.
- Crypto: pengumuman listing di Tokocrypto, FLOQ, Triv, Pintu, dan exchange global besar; blog dan akun resmi proyek; agregator berita crypto; Reddit; kanal Telegram publik.

**Aturan**
- Setiap item disimpan dengan sumber, waktu, aset terkait, dan ringkasan.
- Berita resmi (keterbukaan informasi, filing SEC, pengumuman resmi proyek atau exchange) diberi label **Fakta resmi**.
- Rumor diberi label **Rumor** dan skor kredibilitas. Skornya dihitung dari rekam jejak sumber, jumlah sumber independen, dan kecocokan dengan data harga, volume, atau on-chain.
- Item penting tentang aset yang sedang direkomendasikan atau dipegang memicu alert darurat.

## 9. Tesis dan whitepaper

Setiap aset yang pernah masuk shortlist, direkomendasikan, dipegang, atau di-`/cek` punya **tesis hidup** di database. Isinya:
- Kenapa aset ini bisa naik: cerita utama dan katalisnya.
- Risiko utama.
- **Syarat tesis gugur**, misalnya laba turun dua kuartal, dompet tim proyek menjual, atau ada jadwal unlock besar. Kalau syaratnya terpenuhi, kamu dapat alert.
- Untuk crypto, ringkasan whitepaper: masalah yang diselesaikan, kegunaan token, suplai dan jadwal unlock, distribusi, tim, audit, dan red flag.
- Riwayat perubahan tesis, beserta sumber tiap perubahan.

Tesis diperbarui otomatis setiap ada intel baru tentang aset itu.

## 10. On-chain: dompet anomali dan smart money

Bagian ini untuk koin yang sudah listing di empat exchange. Token-token itu tetap hidup on-chain, jadi pergerakan dompetnya bisa dilacak.
- **Dompet anomali**: ada tiga pola yang dicari:
  - dompet yang membeli koin yang sama berulang kali dalam rentang waktu tertentu
  - sekelompok dompet baru yang membeli serempak
  - dompet tim proyek atau orang dalam yang bergerak

  Kalau terdeteksi, kamu dapat alert intel, dan Desk Listing & Micin memakainya sebagai bahan analisis.
- **Arus ke exchange**: whale yang memindahkan koin dalam jumlah besar ke exchange sering jadi tanda mau menjual.
- **Daftar smart money**: dompet dengan rekam jejak untung yang terbukti, dinilai ulang berkala. Kamu dapat alert kalau mereka mengakumulasi koin yang tersedia di aplikasimu.
- Jaringan yang dipantau mengikuti tempat token itu berada (mis. Ethereum, Solana, BSC, Base). Sumber data on-chain gratis (explorer atau RPC free tier) dipilih saat membangun.

## 11. Risiko, porsi modal, dan siklus rekomendasi

**Porsi risiko per posisi** (usulan Claude; persen modal yang hilang kalau kena SL)

| Kelompok | Batas risiko |
|---|---|
| Saham lapis 1 / crypto majors | maks 2% |
| Saham lapis 2 / altcoin | maks 1,5% |
| Saham lapis 3 | maks 1% |
| Micin / koin baru | maks 0,5% per posisi; total paparan micin maks 10% modal |

Skor keyakinan tinggi boleh memakai batas atas, skor rendah setengahnya. Porsi dihitung dari modal di `/modal`; modal awal portofolio simulasi Rp10 juta. Kalau lot BEI (100 lembar) membuat posisi melebihi batas risiko, laporan menyebutnya dan menyarankan dilewati atau dikecilkan.

**Syarat minimum**
- Rasio untung:rugi minimal 1:2. Untuk micin dan koin baru minimal 1:3.
- Saham lapis 3 dan saham US small cap harus punya likuiditas harian minimum.
- Koin micin dan koin baru harus lolos Cek Kesehatan Koin. Angka batasnya diputuskan builder, dan nanti bisa diubah lewat usulan Auditor.

**Siklus rekomendasi**
- menunggu → aktif (zona masuk tersentuh)
- TP1: sebagian posisi ditutup, SL digeser ke harga modal
- lalu berakhir di TP2, trailing stop, SL, atau kedaluwarsa
- Kalau harga tidak pernah menyentuh zona masuk dalam batas waktu, statusnya **tidak terisi** dan dicatat terpisah.

**Batas waktu**: trading harian sampai akhir sesi (crypto 24 jam); swing 10 hari bursa; investasi 90 hari.

**Penilaian TP/SL** memakai harga tertinggi dan terendah sejak pengecekan sebelumnya.

**Posisi nyata**: kalau kamu mencatat `/beli`, alert dan batas total micin mengikuti posisimu di harga belimu. Tanpa `/beli`, alert mengikuti rekomendasi.

## 12. Belajar dan terbukti

- **Portofolio simulasi**: modal virtual mengikuti semua rekomendasi sesuai porsi yang disarankan, lalu digambarkan sebagai kurva untung/rugi.
- **Jurnal**: transaksi nyatamu dibandingkan dengan rekomendasi.
- **Rapor per agent**: kontribusi tiap agent terhadap rekomendasi yang menang dan yang kalah.
- **Perubahan aturan**: Auditor mengusulkan → Backtester menguji → kamu setuju atau tolak lewat tombol Telegram → aturan berlaku dan versinya dicatat.

## 13. Fase pembangunan (usulan Claude)

Setiap fase sudah bisa dipakai sendiri.

1. **Fase 1 — Fondasi**:
   - data harga tiga pasar dan daftar aset di aplikasimu
   - Pemindai lapis 1–3, Teknikal, Fundamental, Makro, Bull vs Bear, CIO, Risk Manager
   - laporan pagi dan alert harga lengkap
   - portofolio simulasi, skor keyakinan
   - perintah `/cek`, `/modal`, `/beli`, `/jual`
2. **Fase 2 — Intel & Tesis**: berita, keterbukaan informasi, SEC EDGAR, rumor dengan skor kredibilitas, kalender katalis, tesis hidup, analis whitepaper, ringkasan sore dan malam, pelacak rotasi, alert darurat dari berita.
3. **Fase 3 — On-chain & Listing**: Desk Listing & Micin, rekomendasi kilat untuk listing baru, Cek Kesehatan Koin, dompet anomali, arus ke exchange, daftar smart money, alert darurat on-chain.
4. **Fase 4 — Penyempurnaan**: rapor per agent, Auditor, Backtester, alur persetujuan aturan, evaluasi jurnal.
5. **Nanti (opsional)**: berburu koin baru di DEX, broker summary BEI bila ada sumbernya.

## 14. Keputusan kecil yang diambil Claude (silakan cek)

- **Jam laporan**: pagi ±07.30, sore ±17.05, malam ±20.00 WIB.
- **Rekomendasi kilat** cuma untuk listing baru dan sinyal intel yang sangat kuat. Selebihnya mengikuti jadwal.
- **Modal**: modal awal portofolio simulasi Rp10 juta. Porsi dihitung dalam persen dan bisa diubah lewat `/modal`.
- **Harga crypto**: dari Tokocrypto (pasangan IDR) kalau koinnya ada di sana. Kalau tidak, dari harga pasar global yang dikonversi ke Rupiah.
- **Aturan BEI**: harga dibulatkan ke fraksi harga yang berlaku. Kalau satu lot melebihi batas risiko, laporan menandainya.
- **Saham US**: penny stock (di bawah US$1) tidak diambil.
- **Alert mengikuti posisi nyata** dari `/beli`. Fitur ini dimajukan ke Fase 1.
- **Persetujuan aturan** lewat tombol Setuju/Tolak di Telegram.
- **Repo GitHub publik**, dengan kunci API di GitHub Secrets dan data di Supabase.
- **Sumber tidak resmi boleh dipakai** (scraping halaman publik untuk pemakaian pribadi), dengan penanganan kalau sumbernya rusak atau diblokir.
- **Perawatan** oleh Andhika dibantu Claude Code. Desainnya dibuat sesederhana mungkin, dengan panduan perbaikan berbahasa Indonesia.
- **Angka porsi risiko** di §11 dan **urutan fase** di §13.
- **Tanpa dashboard web/UI** sesuai permintaan Andhika: semua lewat Telegram supaya ringan.
- **Open source dipakai polanya, bukan dipasang utuh**: struktur debat dan peran dari TradingAgents, persona investor dari AI Hedge Fund. TradingAgents utuh bisa dicoba untuk `/cek` mendalam di Fase 2 kalau kuota AI cukup.

## 15. Diserahkan ke builder

Builder bebas memutuskan:
- bahasa pemrograman dan struktur repo
- skema database
- indikator dan ambang pemindai, serta angka batas Cek Kesehatan Koin
- prompt tiap agent dan pembagian kuota antar model AI
- format pesan Telegram
- sumber data spesifik untuk tiap kebutuhan, selama gratis dan tanpa kartu
- cara mengambil daftar aset di FLOQ, Triv, Pintu, dan Ajaib
- cara retry dan cadangan saat kuota habis atau sumber rusak
- pencatatan versi aturan
