# Riset sumber data gratis (4 Desember 2026)

Semua endpoint di bawah diuji langsung pada 4 Desember 2026 dari jaringan rumah di Indonesia. Hasil dari server GitHub Actions (AS) bisa berbeda: Binance dan Bybit memblokir IP AS, sementara blokir ISP Indonesia (OKX, Bybit, MEXC, Binance) tidak berlaku di GitHub.

Aturan proyek tetap berlaku: biaya Rp0, tanpa kartu. Sumber yang butuh kunci gratis ditandai **kunci gratis**; pendaftarannya dilakukan Andhika.

## 1. Yang layak ditambahkan

| Sumber | Hasil uji | Batas gratis | Kegunaan untuk proyek ini |
|---|---|---|---|
| **Indodax** `indodax.com/tradingview/history_v2?symbol=BTCIDR&tf=1D&from=…&to=…` | 200, 401 candle harian IDR, data hari ini | ±180 permintaan/menit, tanpa kunci | **Harga crypto dalam rupiah yang segar.** Candle IDR Tokocrypto basi sejak November 2025, jadi sekarang harga IDR dihitung dari USDT × kurs. Indodax punya 446 pasangan dengan candle harian dan per jam. Indodax bukan aplikasi beli Andhika, jadi hanya dipakai sebagai sumber harga. |
| **Binance market data** `data-api.binance.vision/api/v3/klines` | 200 | Tanpa kunci | Riwayat panjang untuk ratusan koin. Bisa menaikkan cakupan backtest crypto (sekarang hanya 10 dari 30 koin punya ≥ 365 candle). **Belum diuji dari runner GitHub AS.** Kalau dibalas 451, lewatkan relai `idx-relay` (Tokyo). |
| **Binance Vision** `data.binance.vision/data/spot/{daily,monthly}/klines/…zip` | 200, ZIP berisi CSV | Tanpa kunci, unduhan massal | Arsip candle bertahun-tahun per koin. Cocok untuk mengisi cache parquet backtest sekali, lalu diperbarui harian. |
| **CoinGecko Demo** (`x-cg-demo-api-key`) | Tanpa kunci masih 200 | **Kunci gratis**: 10.000 panggilan/bulan, 100/menit, tanpa kartu | Job on-chain sempat gagal mengambil 7 alamat kontrak karena batas tanpa kunci. Kunci Demo menaikkan batasnya. |
| **GeckoTerminal** `api.geckoterminal.com/api/v2/…` | 200 | 30/menit, tanpa kunci | Pool DEX yang sedang ramai dan OHLCV pool. Berguna untuk koin micin dan listing DEX yang belum punya candle di exchange. |
| **DexScreener** `api.dexscreener.com/token-profiles/latest/v1`, `/token-boosts/top/v1` | 200 | 60/menit (profil, boost); ±300/menit (pair) | Sudah dipakai untuk pair. Profil dan boost (promosi berbayar) bisa dipakai sebagai sinyal hype: koin yang sedang di-boost perlu kehati-hatian ekstra. |
| **DefiLlama gratis** `api.llama.fi/protocols`, `coins.llama.fi`, `stablecoins.llama.fi`, `yields.llama.fi/pools`, `api.llama.fi/overview/{dexs,fees}` | Semua 200 tanpa kunci | Gratis; endpoint ringkasan besar (22–33 MB) | TVL dan pendapatan fee per protokol sebagai fundamental crypto. Pasokan stablecoin sebagai indikator likuiditas pasar crypto. Untuk fee per koin, pakai endpoint per protokol (`/summary/fees/<slug>`) supaya tidak mengunduh 33 MB. |
| **Fear & Greed** `api.alternative.me/fng/?limit=…` | 200 | Tanpa kunci, harian sejak 2018 | Suasana pasar crypto untuk rapat pagi. **Wajib atribusi** "alternative.me" di samping angkanya. |
| **Funding rate Gate** `api.gateio.ws/api/v4/futures/usdt/funding_rate` | 200 | Tanpa kunci | Funding positif tinggi = pasar terlalu panas. Binance, Bybit, dan OKX memblokir IP AS atau ISP, jadi Gate yang dipakai. |
| **Kurs cadangan** Frankfurter `api.frankfurter.app/latest?from=USD&to=IDR` dan `open.er-api.com/v6/latest/USD` | 200 | Tanpa kunci | Cadangan kurs USD/IDR kalau Yahoo `IDR=X` gagal. |

### RSS yang jalan dan belum dipakai

| Feed | Pasar | Catatan |
|---|---|---|
| Google News RSS `news.google.com/rss/search?q=<kata>&hl=id&gl=ID&ceid=ID:id` | IDX, crypto | Bisa dicari per kode emiten (mis. `q=BBCA`). Menggabungkan banyak media Indonesia, termasuk Bisnis.com yang RSS-nya mati. Tautan berupa pengalihan lewat news.google.com. |
| Detik Finance `finance.detik.com/rss` | IDX | 200 |
| Kontan Investasi `investasi.kontan.co.id/rss` | IDX | 200. Sebelumnya tercatat tidak terjangkau; sekarang jalan. |
| Liputan6 Bisnis `feed.liputan6.com/rss/bisnis` | IDX | 200 |
| Tempo Bisnis `rss.tempo.co/bisnis` | IDX | 200 |
| Okezone Ekonomi `sindikasi.okezone.com/index.php/rss/11/RSS2.0` | IDX | 200 |
| Blockchainmedia.id `blockchainmedia.id/feed/` | Crypto (bahasa Indonesia) | 200 |
| The Block `theblock.co/rss.xml`, Blockworks `blockworks.co/feed`, Bitcoin Magazine `bitcoinmagazine.com/feed` | Crypto | 200 |
| Seeking Alpha `seekingalpha.com/market_currents.xml`, Nasdaq `nasdaq.com/feed/rssoutbound?category=Stocks` | US | 200 |

## 2. Yang tidak bisa dipakai (gratis)

| Sumber | Hasil uji | Alasan |
|---|---|---|
| CryptoCompare / CoinDesk Data | 401 "API key required" | Tier gratis tanpa kunci dihentikan (CoinDesk, Mei 2026). |
| CoinCap v2 | Tidak tersambung | API lama sudah mati; versi baru butuh kunci. |
| DexPaprika | 402 "Monthly limit reached for unauthenticated use" | Tanpa kunci sudah habis; perlu kunci gratis. Tidak perlu: GeckoTerminal dan DexScreener sudah cukup. |
| CoinPaprika riwayat OHLCV | 402 | Riwayat berbayar. Ticker harian masih gratis. |
| Stooq | Halaman tantangan JavaScript | Tidak bisa diambil script lagi. |
| CryptoPanic | Berbayar | Sudah dicatat di runbook F. |
| Reddit | App API ditutup | Sudah dicatat di runbook F. |
| RSS Bisnis.com, Investor.id, Kompas Money, Yahoo Finance | 404 | Alamat feed berubah atau dihapus. Pakai Google News RSS sebagai gantinya. |
| RSS Emitennews | 500 | Server bermasalah saat diuji. |
| RSS CryptoSlate | 403 | Memblokir script. |
| FRED CSV `fredgraph.csv` | Timeout dari jaringan rumah | Belum tentu mati; FRED API resmi butuh **kunci gratis**. |
| mempool.space | Timeout dari jaringan rumah | Kemungkinan blokir ISP; tidak dibutuhkan proyek ini. |

## 3. Tetap seperti sekarang

- **Yahoo Finance** (harga saham IDX/US, fundamental): 200.
- **Screener Nasdaq** (universe US): 200.
- **BEI** lewat relai: 200 dari Tokyo.
- **Pintu**: 200.
- **Gate** (harga global crypto): 200.
- **SEC EDGAR**: 403 dari uji ini hanya karena User-Agent uji tidak berisi kontak. Job memakai `SEC_USER_AGENT`, jadi tidak terdampak.

## 4. Status pemasangan (4 Desember 2026)

| Sumber | Status |
|---|---|
| Indodax (harga IDR) | Terpasang, sumber harga crypto pertama. Lewat relai Tokyo: 200. |
| Binance market data (`data-api.binance.vision`) | Terpasang untuk harga global dan riwayat sampai 800 hari. Lewat relai Tokyo: 200. |
| Binance Vision (ZIP) | Belum. Riwayat 800 hari dari market data sudah cukup untuk backtest 12 bulan. |
| CoinGecko Demo | Kode siap; aktif setelah Andhika mengisi secret `COINGECKO_API_KEY` (runbook A.8). |
| Kurs cadangan (open.er-api, Frankfurter) | Terpasang. |
| Fear & Greed, funding Gate, stablecoin DefiLlama | Terpasang sebagai seksi "Suasana pasar crypto" di laporan pagi dan masukan agent Makro. |
| RSS baru | 11 feed terpasang. Tempo Bisnis dan Blockworks tidak: feed berhenti diperbarui. |
| DexScreener boost | Terpasang sebagai peringatan untuk micin dan listing baru. |
| GeckoTerminal | Tidak dipasang. Rekomendasi crypto hanya untuk koin di Tokocrypto, FLOQ, Triv, atau Pintu; pool DEX yang belum listing di sana tidak bisa direkomendasikan. |
| DefiLlama TVL dan fee per protokol | Terpasang di agent Tokenomics dan `/cek` (selalu diambil segar walau analisis AI dari cache). |
| Derivatif per koin (Gate) | Terpasang di seksi Whale crypto: funding, open interest, likuidasi, rasio long:short. |
| Google News RSS per kode aset | Terpasang untuk rapat pagi (maks 40 aset) dan `/cek`. |
| Pemegang institusi saham US (Yahoo/yfinance) | Terpasang di seksi Whale saham US. |
| Whitepaper dari beranda resmi | Terpasang: dicari kalau CoinGecko tidak punya link whitepaper. |
| Laporan kepemilikan KSEI (PDF via `www.idx.id`) | Terpasang di job intel (maks 25 PDF per jalan) dan seksi Whale IDX. |
| Arus ETF spot AS (Farside) untuk BTC/ETH/SOL | Terpasang di seksi Whale crypto. Exchange netflow on-chain tidak dipasang: semua penyedia berbayar atau butuh akun. |

## 5. Urutan yang disarankan (saat riset)

1. **Indodax sebagai sumber harga IDR utama** untuk koin yang ada di sana; cadangan tetap Gate × kurs. Dampak terbesar: harga dan level di rekomendasi crypto memakai harga pasar rupiah sungguhan.
2. **Binance (`data-api.binance.vision` + Binance Vision) untuk riwayat panjang backtest crypto**, setelah diuji dari runner GitHub (pakai relai Tokyo kalau 451).
3. **Kunci Demo CoinGecko** (Andhika daftar, gratis tanpa kartu), simpan sebagai secret `COINGECKO_API_KEY`.
4. **Fear & Greed + funding rate Gate + pasokan stablecoin DefiLlama** sebagai seksi suasana pasar crypto di laporan pagi.
5. **Google News RSS per emiten** dan feed Indonesia baru (Detik, Kontan, Liputan6, Tempo, Okezone, Blockchainmedia.id) di `data/sources.yaml`.
6. **GeckoTerminal + profil/boost DexScreener** untuk micin dan listing DEX.
