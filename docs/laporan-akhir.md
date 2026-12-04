# Laporan akhir Tim AI Hedge Fund Pribadi (Fase 1–4)

Ditulis 4 Desember 2026. Semua fase selesai, lulus tes, lulus uji asap, dan sudah terpasang di produksi.

## Status

- Tes: 400 tes pytest dan 77 tes deno lulus. Workflow `tests` di GitHub sukses.
- Produksi (Supabase "hedge ai", Tokyo): migrasi 0001–0008 terpasang. Fungsi `bot`, `monitor`, dan `idx-relay` ter-deploy.
- GitHub: `main` berisi semua fase. Workflow `weekly` sudah dijalankan manual dan sukses.
- Uji tombol Fase 4: tombol **Setuju** ditekan, aturan versi 2 dibuat oleh `andhika` dengan isi sama persis dengan versi 1. Usulan uji tercatat `disetujui`.

## Temuan deploy dan sumber data

- **Hak akses Supabase proyek baru**: tabel tidak otomatis bisa diakses `service_role`. Diperbaiki dengan migrasi `0005_grants.sql`.
- **Groq**: model `llama-3.3-70b-versatile` dihapus Groq. Diganti `openai/gpt-oss-120b` (gratis).
- **Reddit**: pembuatan app API ditutup, RSS menolak. Sumber dilewati.
- **CryptoPanic**: API kini berbayar. Sumber dilewati.
- **Tokocrypto**: membalas HTTP 451 ke server GitHub (AS). Sudah diperbaiki: daftar pasar lewat relai `idx-relay` di Tokyo (teruji 200). Candle IDR Tokocrypto sendiri basi sejak November 2025, jadi harga crypto memakai Gate × kurs. Usulan pengganti: candle IDR Indodax (lihat `docs/riset-sumber-data.md`).
- **AI 429**: run intel pertama kena batas Gemini dan Groq sekali, lalu memakai aturan kata kunci. Sementara, tidak perlu tindakan.
- **CoinGecko**: 7 alamat kontrak gagal diambil di run on-chain pertama (batas tanpa kunci). Usulan: kunci Demo gratis.
- **Region Supabase Tokyo**: dipilih saat pembuatan proyek; relai BEI dan Tokocrypto berjalan dari sana.

## Hal yang perlu Andhika ketahui

- **`flash_enabled`** harus dinyalakan setelah uji asap Fase 3 (runbook A.7.5). Rapat kilat belum aktif sebelum itu.
- **Daftar koin FLOQ tidak lengkap**: tambahkan koin yang kurang ke `data/crypto_listings_manual.csv`.
- **Dompet exchange Indonesia** belum punya label publik terverifikasi; whale ke Tokocrypto/Indodax/Pintu belum terbaca sebagai "ke exchange".
- **Aturan ARB sementara 7%** berakhir 31 Desember 2026; setelah itu tabel rentang harga normal dipakai otomatis.
- **Arbitrum**: RPC publicnode kini meminta token untuk `eth_getLogs`; dipakai RPC resmi `arb1.arbitrum.io/rpc`.
- **Backtest 3 bulan aturan sekarang**: 280 transaksi, rata-rata −0,09R, max drawdown 39,92%. Reviewer memastikan angkanya konsisten (bukan salah hitung). Artinya aturan angka saja (tanpa penilaian AI) sedikit merugi dalam 3 bulan terakhir.
- **Keputusan untuk Andhika**: ambang cek kesehatan koin, anomali on-chain, bobot kredibilitas rumor, dan SL gaya harian tidak bisa diuji backtest. Sekarang usulan untuk parameter itu hanya muncul sebagai temuan tanpa tombol. Kalau mau tetap bisa disetujui lewat tombol berlabel "tanpa backtest", perlu keputusan Andhika.


## Keputusan yang saya ambil

Disalin apa adanya dari catatan kerja tiap fase, berurutan. Tiap baris memuat alasannya dan apa akibatnya kalau keputusan itu salah.


### Fase 1 — Fondasi

- Ruling: Python 3.12 venv (.venv) used though system default is 3.14 — plan stack says 3.12 — none.
- Ruling: Docker daemon not running locally; DB tests (T10) skip locally when SUPABASE_URL unset, run in CI via supabase start — DB tests unverified locally until CI runs.
- Task 5: Ruling: Tokocrypto /IDR klines (ccxt parse error KeyError 0; raw cloudme endpoint data stops 2025-11-29, www.tokocrypto.com klines returns empty) — keep Tokocrypto as first source via raw endpoint with staleness check (last bar >3 days old → skip), then global /USDT via ccxt gate→kucoin→okx — cost if wrong: crypto prices from global market, small spread vs app.
- Task 5: Ruling: USDT→IDR conversion uses yfinance IDR=X daily series instead of Tokocrypto USDT/IDR (no working klines) — same fx source as fx_to_idr elsewhere — cost: USDT≈USD assumption (<1% off).
- Task 5: Ruling: test renamed test_crypto_prefers_tokocrypto_then_global (amendment drops CoinGecko for OHLC).
- Task 5: Ruling: crypto days capped 365 with ccxt since-paging (both amendments satisfied); stocks up to 800.
- Task 6: Ruling: BEI site behind Cloudflare challenge (blocked for scripts) — idx_universe order: BEI → yfinance screener (exchange JKT, 839 saham, mcap langsung) → cache_loader → data/idx_manual.csv — cost: Yahoo may miss a few newly listed emiten.
- Task 6: Ruling: mcap IDX/US taken directly from screeners (yfinance JKT, Nasdaq screener) per run instead of weekly shares×close cache — screeners give mcap in 1-4 calls so no rate-limit issue — cost: none vs plan intent.
- Task 6: Ruling: US universe = Nasdaq screener (NYSE/Nasdaq/AMEX) price ≥ $1 and mcap ≥ $300M, ∩ Ajaib list — approximates S&P500+N100+R2000 with one free call (iShares CSV endpoint returns HTML) — cost: a few non-index names included.
- Task 6: Ruling: listings = scraped ∪ manual CSV per exchange; live[exchange]=False when scrape fails/empty — FLOQ page only exposes part of its list via SSR so manual CSV supplements — cost: delisted coin stays until CSV edited.
- Task 6: Ruling: stablecoins (USDT, USDC, DAI, ...) excluded from crypto_universe — not trade opportunities — cost: none.
- Task 6: Ruling: FLOQ tokenized US stocks (xxxON) not used as US venue in Fase 1; US availability = Ajaib — cost: venue list may omit FLOQ for some US names.
- Task 9: Ruling: added analyze_market() flow + wrapper schemas (TechViews/FundViews/Arguments/CioPicks) — LLM returns one object per call; flow function is what tests of rule ordering need — cost: none.
- Task 10: Ruling: Supabase CLI 3.5 generates supabase/config.jsonc (not config.toml); bot verify_jwt=false set there — cost: none (CLI reads jsonc).
- Task 12: Ruling: insert_recommendation takes kwargs fx_at_entry/expires_at/price_source beyond locked (pick, sizing) — amendment requires storing quote_ccy/fx — cost: none (additive).
- Task 13: Ruling: trailing stop starts the bar AFTER TP1 (on TP1 bar stop = entry only) and TP is not evaluated on the fill bar — intra-bar order unknown, conservative; matches 'TP1 lalu SL ke harga modal' — cost: trailing a bar later.
- Task 10: Ruling: DB tests written first but RED not observed (Docker off at write time; first run already GREEN after migration) — cost: tests unproven to fail; RLS/check assertions are direct SQL so low risk.
- Task 14: Ruling: monitor auth = verify_jwt false + 'Authorization: Bearer MONITOR_SECRET' (secret in Vault 'monitor_secret' + function secret) instead of service key in Vault — works with new sb_secret_ keys (not JWT) — cost: one more secret to set.
- Task 14: Ruling: positions.alert_status column added (0002) to track alert lifecycle of user positions without touching qty_open/status — prevents repeated alerts every minute — cost: none.
- Task 14: Ruling: sim TP1 closes half (IDX: floor to whole lots; 1-lot position keeps all) — cost: small sim PnL difference.
- Task 15: Ruling: bot always returns HTTP 200 after secret check (errors reported to Telegram) — prevents Telegram re-delivering a failing update forever — cost: none.
- Ruling: Andhika (chat 2026-12-03) asked to continue through all phases before deploy — CLAUDE.md gate 'deploy before next phase' relaxed by user; Fase 2–4 built and unit-tested, deploy/smoke with real keys still pending — cost: integration issues surface later.
- Final: Ruling: declined-to-judge exchange holiday calendars — out of scope per plan; on holidays the monitor just sees no new candles — cost: expiry counts holidays as trading days (rec expires earlier)
- Final: Ruling: Fase 1 deploy + real-key smoke not done — needs Andhika's accounts (runbook A/B); user asked to continue all phases anyway — cost: integration bugs surface only at deploy

### Fase 2 — Intel & tesis

- Ruling: Fase 2 started before Fase 1 deploy at Andhika's explicit request (chat) — cost: integration issues later.
- Task 1: Ruling: ai_budget seeded {"morning":34,"morning_cio":6,...} — amend says CIO reserve is 6 of morning's 40; split keeps take_budget simple — cost: changing morning total means editing two keys.
- Task 1: Ruling: budget.take fails OPEN on DB error (logs warning) and returns True without SUPABASE_URL — a DB hiccup must not kill analysis; Gemini/Groq own limits still cap usage — cost: a DB outage can overspend the self-imposed budget.
- Task 1: Ruling: intel_for/catalysts_between(keys=...) exclude macro rows with symbol null — callers add macro catalysts separately — cost: caller forgetting macro rows.
- Task 1: Ruling: ask_json skips a provider whose key env is empty BEFORE taking budget — avoids burning quota on missing keys.
- Task 2: Ruling: BEI JSON via www.idx.id first (open), then www.idx.co.id (Cloudflare), then relays (env IDX_RELAY_URLS + IDX_RELAY_SECRET) — step 2 (HTML page) skipped: keterbukaan-informasi page is JS-rendered, holds no data; step 4 (transparency.idx.co.id) not implemented: no documented data API found — cost: one fewer fallback path when all others blocked.
- Task 2: Ruling: KSEI >1% captured as BEI announcement item tagged data.jenis=kepemilikan (title match); per-holder before/after percentages NOT parsed (lives in PDF attachments) — cost: thesis/importance sees "ownership report filed", not the numbers.
- Task 2: Ruling: exchange announcement pages (Tokocrypto CMS 404, Pintu/Triv/FLOQ JS-only, Gate 403) replaced by (a) diff of daily coin lists already scraped (listing_changes, snapshot in settings.listing_snapshot, first snapshot silent) and (b) KuCoin official announcements API as the global exchange (Binance blocks US runners) — cost: delisting/maintenance notices from local exchanges not captured; KuCoin fixture synthesized from documented schema (blocked locally).
- Task 2: Ruling: test_idx_relay_rejects_non_whitelisted_domain implemented as Deno test of supabase/functions/idx-relay (relay is TS); Python side only relays to BEI hosts. Cloudflare worker in relay/cloudflare-worker.js is untested copy of the same logic — cost: worker drift.
- Task 2: Ruling: 13F holdings not parsed (CUSIP→ticker mapping heavy); item = manager filed 13F, no asset link; sec_13f() called quarterly by job — cost: no per-stock 13F signal.
- Task 2: Ruling: SEC ticker map cached in data/cache/ (gitignored); on Actions refetched each run (1 req/30 min) — fine for SEC fair use.
- Task 3: Ruling: selectolax 1.x removed the Modest backend — using selectolax.lexbor everywhere.
- Task 3: Ruling: short (≤3) or common-word symbols match on full name alone or $SYM; ALL-CAPS titles only match symbols in parentheses/$ (otherwise every word is a "code"); sources without a market search all markets — cost: a few missed short tickers mentioned by symbol only.
- Task 3: Ruling: Bisnis.com RSS 403 and Kontan RSS unreachable → not listed; IDX feeds = CNBC Indonesia, Antara bursa, IDX Channel, Telegram cnbcindonesia. Indonesian subreddit r/finansial unverified (Reddit blocks unauthenticated checks) — cost: that source may 404 and get skipped with a warning.
- Task 3: Ruling: db.recent_intel/update_stories/seed_reputation/source_reputation added here (consumed by T4/T5); their DB test was written in the same step as the code (not watched RED).
- Task 4: Ruling: market_confirms uses ATR of bars BEFORE the latest (latest bar's own range would dilute a 2-ATR move); LLMUnavailable also falls back to keywords; when AI says "rendah" but a high-risk keyword (suspensi/gagal bayar/hack/delist/akuisisi) hits, importance is raised to "tinggi" — cost: occasional over-alert on keyword false positives.
- Task 5: Ruling: assess (importance+direction) runs BEFORE credibility (market_confirms needs direction); AI assess only for items matched to an asset, others get keyword rules — saves intel budget.
- Task 5: Ruling: stale-job checks (monitor) only for jobs that have at least one row in runs, checked every 10 minutes, re-alert every 6h — avoids false alarms before a job is deployed — cost: a job that never ran once is not flagged (morning has its own check).
- Task 5: Ruling: news-source warnings (e.g. Reddit creds missing) are logged only, not sent each run; BEI/SEC/KuCoin failures alert via report_failure (6h dedup).
- Task 5: Ruling: thesis update/invalidation and run_flash are lazy imports (Task 8 / Fase 3); flash also gated by settings.flash_enabled (absent = off).
- Task 6: Ruling: DefiLlama /emissions API is now paid (402) → free dataset defillama-datasets.llama.fi/emissions/<slug>, downloaded only for slugs equal to CoinGecko ids of buyable coins (max 80); pct_circ None when circulating supply unknown — cost: protocols whose slug ≠ coingecko id are missed.
- Task 6: Ruling: yfinance IDX sector indices (IDXENERGY.JK…) return 1 row → sector closes from official idx.id GetIndexSummary per day (≈21 trading days walked back, via official._idx_get incl. relays).
- Task 6: Ruling: CoinGecko categories have no 7d change → daily snapshot history in settings.rotation_crypto_hist (30 days); falls back to 24h change until history exists.
- Task 6: Ruling: macro_calendar.csv holds only FOMC 2026 dates (known); US CPI and 2027 FOMC not guessed — Andhika fills yearly (runbook); BPS inflation release computed as first weekday of month (perkiraan).
- Task 6: Ruling: corporate-action catalysts only when a future date appears in the disclosure text; otherwise not a catalyst — cost: misses disclosures whose date is only in the PDF.
- Task 7: Ruling: per amendment whitepaper limit 20.000 chars (not 60.000), cache in tokenomics_cache (not theses.body); job passed as keyword and applied via budget.job(job). tokenomics_view raises BudgetExhausted/LLMUnavailable to the caller.
- Task 8: Ruling: thesis sources are set by CODE to the URLs present in inputs (AI-invented URLs dropped); RuleParams ignores unknown keys (AI price numbers discarded) and level_from is an enum (sl/entry_low/entry_high/tp1).
- Task 8: Ruling: invalidation dedup = thesis_history row with change_reason 'gugur:<kind>' for the CURRENT thesis version — a thesis rewrite re-arms its rules — cost: a re-written thesis with the same still-true rule alerts again once.
- Task 8: Ruling: run_check → update_thesis wiring (amendment) done in Task 9 with the rest of /cek integration. Intel job updates theses with job "intel" and stops on BudgetExhausted.
- Task 8: Ruling: unlock_besar default threshold 2% of circulating within 14 days; unknown pct never triggers.
- Task 9: Ruling: AI schema CioPicks holds CioPickRaw (no validator); each pick is validated into CioPick after parsing and dropped alone if its reasons are all rumor OR empty (spec: "minimal satu alasan bukan rumor") — cost: a model that omits reasons yields zero picks.
- Task 9: Ruling: inside analyze_market, BudgetExhausted in fundamental/tokenomics/debate is soft (noted, skipped) so the reserved CIO budget can still decide; BudgetExhausted in macro/technical/CIO stops the meeting and markets already analyzed are still reported with "Kuota AI habis di tengah rapat"; LLMUnavailable keeps Fase 1 behaviour (no picks).
- Task 9: Ruling: morning theses updated AFTER the report is sent (report never delayed), skipped in dry run; /cek --dry-run does not write theses. Thesis inputs for morning built from data already fetched (no extra DB reads).
- Task 9: Ruling: /cek with quota exhausted or AI down shows code-computed levels for swing style (labelled "bukan rekomendasi", no porsi), intel, catalysts and stored thesis; /cek does not fetch rotation (≈21 idx.id requests per call).
- Task 9: Ruling: report "Katalis 7 hari ke depan" = macro + picks + open recommendations + user positions (max 15 lines); "Rotasi" = top 3 / bottom 2 per group by rel5+rel20; both shown even when AI is down.
- Task 10: Ruling: IHSG/sector day data from official idx.id GetIndexSummary (row Date must equal today, else holiday → skip); Yahoo ^JKSE daily candle as fallback; both failing raises → runlog alerts Telegram. Verified live: 17 Aug 2026 → None (skipped).
- Task 10: Ruling: open-rec status uses recommendations.last_price kept by the monitor (no extra price fetch); "katalis besok" = next weekday, IDX + macro rows; skipped summaries still record an ok run (stale-job check stays quiet on holidays).
- Task 11: Ruling: found while smoking — run_intel(dry_run) let collectors write settings (intel_last_ok, listing_snapshot), runs rows and Telegram failure alerts; a dry run against prod would have advanced BEI backfill and swallowed listing diffs. Fixed: official.ReadOnlyState swapped in during dry run (test_dry_run_never_writes_collector_state_or_alerts RED→GREEN).
- Task 11: Ruling: smoke --phase 2 prints the last trading day's afternoon summary when today has no IHSG row yet (morning/weekend), so the "one afternoon summary printed" check is meaningful any time.
- Final: Ruling: I4 fix = items from the same source are never linked directly, and items whose asset lists are both non-empty and disjoint are never linked; a cheap word-overlap prefilter (≥ half the words of the shorter title) runs before SequenceMatcher — cost if wrong: two outlets' headlines with ≥0,8 char similarity but <50% shared words are counted as separate stories (independent_sources lower, rumor credibility slightly lower).
- Final: Ruling: test_no_duplicate_alert_same_story changed — second BEI filing with near-identical title is now a separate event (I4); test now checks the same story reported by another source (cnbcid) is not re-alerted. Cost if wrong: a BEI re-upload of the same filing alerts twice.
- Final: Ruling: I1 design — collector cursors (intel_last_ok, listing_snapshot) are held in _DeferredState and flushed only after upsert_intel succeeds; a save failure raises so runlog.guard alerts and marks the run failed; partial failures send one "⚠️ Job intel berjalan dengan gangguan" at most every 6 h (settings.intel_fail_alert_job); alerts whose send failed are retried for 2 h from stored items (alerted=false, importance tinggi). Cost if wrong: a persistent partial failure is re-announced every 6 h.
- Final: Ruling: found by I1 — test_intel_job fixture never patched thesis.check_invalidations, so every test run had a silent "Tesis: KeyError" (real DB call without env). Fixture now patches thesis.update_thesis/check_invalidations.
- Final: Ruling: I2 dedup key = market|symbol|kind|params (settings.thesis_rule_state); cleared when the rule evaluates false or the asset is no longer tracked; theses_history logging kept (thesis_triggered no longer used for dedup). Evaluator exceptions are counted in the log, not alerted — cost if wrong: a rule whose data source is down for days is silently unevaluated (the source failure itself is reported by its own job).
- Final: Ruling: I5 threshold — open-market Form 4 trades (code P/S) totalling ≥ US$1 juta are "tinggi" (P → positif, S → negatif); final importance = max(keyword rule, AI) so AI cannot downgrade a code rule. Cost if wrong: mega-cap routine 10b5-1 sales ≥ US$1 juta alert for held US stocks.
- Final: Ruling: Fase 1 test_network_error_returns_none asserted the symbol IS in the log; reversed to "not in log" — public-repo log rule (CLAUDE/spec) wins over the Fase 1 test. Cost if wrong: debugging a single failing price fetch needs a local run.
- Final: Ruling: declined — KuCoin reachability from GitHub US runners: refused from the home ISP only; runners are in the US where KuCoin serves; failures are now reported (I8/report_failure) — cost if wrong: KuCoin listing announcements missing with a ⚠️ every 6 h.
- Final: Ruling: declined — Atom regex coverage of SEC current feed: tested on fixture only; shape change shows as zero items, not an error — cost if wrong: US filings for non-focus tickers silently missing (focus tickers use submissions API).
- Final: Ruling: declined — Reddit volumes: per-subreddit limit 25 posts/run is within Reddit's free 100 QPM — cost if wrong: Reddit 429 reported as source failure.
- Final: Ruling: declined — Fase 1 llm.py log line prints provider name + 200 chars of invalid JSON (could echo AI text about picks); left as is because it only fires on malformed output and helps debugging — cost if wrong: fragments of AI analysis text in public logs. (Follow-up candidate.)
- Final: Ruling: declined — AI self-labels Reason.kind; a model could label a rumor "fundamental". Mitigation is the prompt plus the code rule; no machine check of ref vs intel kind — cost if wrong: a rumor-driven pick passes the rumor rule.

### Fase 3 — On-chain & listing

- Ruling: Fase 3 started without Fase 1/2 deploy — Andhika's instruction "lanjutkan sampe semua fase"; deploy/smoke with real keys blocked on accounts — cost: integration issues surface only at deploy.
- Pre-flight: T1 → all (tables/config names locked); T3 (adapters) → T6 (QuotaNear/QuotaExhausted/UnsupportedChain consumed); T4 → T5 (run_flash signature): plan text `run_flash(symbol)` vs amendment `run_flash(market, symbol, reason, *, dry_run)` — Ruling: amendment wins; Fase 2 intel lazily imports `hedge.pipeline.flash.run_flash` but plan file is `hedge/listing/flash.py` — Ruling: implement in hedge/listing/flash.py and fix the intel import. T5 health uses T2 is_excluded; T6 → T7 (wallet_activity, labels); T8 adds Reason.kind "whale" to locked CioPick schema (plan-sanctioned extension).
- Task 1: Ruling: ARB verified 4 Dec 2026 (news of SK Kep-00157/BEI/10-2026): temporary asymmetric ARB 7% for price > Rp10 until 31 Dec 2026, Rp1 nominal for Rp1–10; after that assumed normal bands 35/25/20% and acceleration/full-call-auction 10% — stored in settings.market_alert.arb (editable without deploy) and arbLimit(prevClose, board, rules, at) in _shared/idx.ts — cost: if BEI extends or changes rules after 31 Dec, alerts use wrong limit until settings updated (runbook).
- Task 1: Ruling: onchain budget = settings.onchain_budget {"etherscan": 80000/day, "helius": 800000/month} (80% of free tier 100k/day, 1M/month); take_onchain resets Etherscan per WIB day and Helius per WIB month; token_contracts gets extra `monitored` flag for "tidak terpantau".
- Task 2: Ruling: exchange_wallets.csv holds 13 Ethereum addresses whose public Etherscan name tag was checked on 4 Dec 2026 (Binance 14/16/17/8/1, Coinbase 1/12/10, OKX, Kraken, Bybit, Gate, KuCoin); one candidate (0x21a3…) and Solana addresses could not be verified → left out; Indonesian exchanges have no verifiable public labels — cost: their wallets may be counted as whales until Andhika adds them.
- Task 2: Ruling: label `tim` from team_wallets.csv now; deployer (Etherscan getcontractcreation) and GoPlus creator/owner are added in Task 3/5 once the Etherscan adapter and GoPlus client exist (both write wallets.label='tim' via labels.remember).
- Task 3: Ruling: QuotaNear semantics — quota.check(provider) raises QuotaNear BEFORE work when usage ≥ 80% of settings.onchain_budget; the caller switches to slow mode (warns once) and retries with allow_near=True; ≥100% or take_onchain false → QuotaExhausted. Adapters take quota per HTTP call (Etherscan 1/call; Helius credits per method table).
- Task 3: Ruling: Solana per amendment = balance deltas of the 20 largest token accounts (getTokenLargestAccounts + getMultipleAccounts jsonParsed = 2 credits/run/mint); cursor (last_block_or_sig) stores the JSON snapshot; transfers carry via="saldo" with unknown counterparty ("") — cost: no tx hashes, small holders invisible, accounts entering/leaving top-20 ignored.
- Task 3: Ruling: public RPC fallback = publicnode.com endpoints (bsc-dataseed returned "limit exceeded", mainnet.base.org 429); eth_getLogs in 2.000-block chunks, max 20 chunks/run; log timestamps linearly interpolated between first/last block — cost: ±seconds error on windows.
- Task 4: Ruling: local exchanges' announcement pages are not script-readable (Fase 2 finding), so announcements(now) returns {} and new coins are detected when they appear in the market list; `diumumkan` path implemented and tested for when a source exists — cost: no early "diumumkan" stage in practice.
- Task 4: Ruling: delist with no remaining venue sets recommendations.force_exit_reason='delist'; monitor (lifecycle.ts) closes the rec at last_price as kedaluwarsa (or tidak_terisi if never filled) with a delist message — rec is not closed by Python, so the simulated position closes in one place.
- Task 4: Ruling: flash dedup key written even while settings.flash_enabled is false (coins listed before Task 5 lands are not flashed later) — cost: a listing during the rollout window gets no flash meeting.
- Task 4: Ruling: Fase 2 intel `_flash` imported hedge.pipeline.flash inside try/except ImportError (silent no-op forever); now imports hedge.listing.flash directly (Task 5) — only reached when flash_enabled.
- Task 4: Ruling: listing.yml needs only Supabase, AI and Telegram secrets; timeout 9 min (cron every 10 min, concurrency group listing, no cancel).
- Task 5: Ruling: GoPlus capability flags (is_mintable, is_blacklisted, transfer_pausable) block only while the contract has an owner; renounced owner (0x0/dead/empty) → flag recorded, not blocking. Live check 4 Dec 2026: PEPE reports blacklist+pause capability with renounced owner — blocking it would reject a major meme coin. Added cannot_sell_all/cannot_buy to the block list. Cost if wrong: a token whose owner is hidden behind a proxy passes.
- Task 5: Ruling: GoPlus unavailable for a coin that has a contract → health NOT ok (fails closed: micin cannot be judged safe); native coins (no supported contract) judged on volume + unlock only (per brief).
- Task 5: Ruling: top10 = sum of GoPlus top-holder percents (of total supply) for the first 10 holders that are not exchange/burn/pool (labels + DexScreener pools); volume 24h = Σ close×volume of the last 24 hourly candles in IDR (fetch_hourly, no new API).
- Task 5: Ruling: run_flash(market, symbol, reason, *, dry_run=False, now=None): crypto → tier MICIN always (amendment), venues from crypto_listings (no venue → None, nothing sent); non-crypto (intel trigger) → asset's own tier from db.load_assets, no health check, expiry end of session. Every non-recommendation outcome (health fail, < 48 candles, RR, AI quota, CIO no) sends one short "ℹ️ Rapat kilat" line so a flash trigger is never silent; health fail is also stored as intel (source cek_kesehatan).
- Task 5: Ruling: flash meeting = technical_views + debate (bull, bear) + cio_decide under budget.job("intel") = exactly 4 AI calls; AI-proposed style ignored (always harian).
- Task 5: Ruling: settings.flash_enabled is turned on at the END of Fase 3 (Task 9) per amendment, not now.
- Task 6: Ruling: classify(transfers, labels, symbol="") — extra keyword `symbol` (Transfer carries no symbol); labels is a callable (chain, address) → label. Mint/burn (zero/dead address) ignored; Solana balance deltas: increase = beli, decrease = transfer (destination unknown, never counted as a sell or exchange inflow).
- Task 6: Ruling: one Signal per address for akumulasi_berulang / dompet_tim_bergerak / whale_ke_exchange; volume_24h and circulating in token units (volume from hourly candles, circulating from CoinGecko cached one day in settings.onchain_supply); circulating unknown → whale_ke_exchange not evaluated.
- Task 6: Ruling: "dompet berumur < 7 hari" = age from the wallet's FIRST on-chain transaction (Etherscan txlist asc, 1 call, only when ≥ 5 distinct buyers in the last hour, cached in wallets with label lainnya/first_seen); Solana or unknown age → not fresh (no Helius history paging). Cost: Solana fresh-wallet clusters are never detected.
- Task 6: Ruling: re-alert control = intel hash per (explorer address URL, kind, WIB date) → each address/kind alerts at most once a day; intel alerts for akumulasi/dompet_baru on any monitored coin; tim/whale emergency only for open recs or held coins, otherwise intel only.
- Task 6: Ruling: quota — any provider ≥ 80% → warn once per period (WIB day for Etherscan, WIB month for Helius) and only runs starting in minute 0–14 of each hour do work (others return skipped, still a successful run); Etherscan exhausted or no ETHERSCAN_API_KEY → EVM falls back to publicnode RPC (no quota), warning once per day; Helius exhausted/missing → Solana coins skipped with one warning per period. Etherscan UnsupportedChain → RPC; RPC also unsupported → token_contracts.monitored=false ("tidak terpantau").
- Task 6: Ruling: monitor stale-job check adds onchain and listing (no ok run in 1 h); deno test added.
- Task 7: Ruling: exits counted for FIFO = "jual" (to a DEX pool) and "ke_exchange" (sent to a CEX, treated as sold that day); one sell that closes ≥ 1 lot = one pair; realized_return = total PnL / cost of the lots sold; sells with no recorded buy are ignored. Prices = daily close (fetch_daily) on the transaction date.
- Task 7: Ruling: weekly refresh keyed by ISO week in WIB (settings.smart_money_refreshed_week), triggered by the first run_onchain of the week (Monday 00.00 WIB onward); labels exchange/pool/burn/tim are never overwritten; dropped wallets become label "lainnya" with a note. New db.activity_since(since) (all symbols, paginated).
- Task 7: Ruling: "🧠 Smart money membeli X" only for coins listed in Tokocrypto/FLOQ/Triv/Pintu, from activities seen in THIS run, deduped per (address, day) via intel hash; crypto_listings scraped only when a smart-money buy exists.
- Task 8: Ruling: kolom ForeignBuy/ForeignSell GetStockSummary BEI dalam lembar, bukan rupiah — nilai asing = lembar × harga rata-rata hari itu (Value/Volume, fallback Close) — kalau salah: angka net asing meleset beberapa persen dari nilai resmi.
- Task 8: Ruling: arus asing harian disimpan di settings `idx_flow_YYYYMMDD` (tanpa tabel baru, Interfaces terkunci); hari berjalan tidak disimpan — kalau salah: baris settings bertambah ±1 per hari bursa (±20 KB), perlu dibersihkan manual kelak.
- Task 8: Ruling: ARB memakai papan "utama" kecuali `settings.market_alert.boards[sym]` diisi; batas dibulatkan ke atas ke fraksi harga BEI; dicek tiap 5 menit, sekali per hari per saham; data dari Yahoo chart range=1d (chartPreviousClose + regularMarketDayLow) — kalau salah: saham papan akselerasi/pemantauan khusus memakai batas papan utama sampai papan diisi.
- Task 8: Ruling: BTC turun 1 jam = close/open gabungan candle 1 menit 60 menit terakhir (fetchBar BTC, IDR) — kalau salah: penurunan tajam lalu pantul di dalam jam yang sama tidak memicu alert.
- Task 8: Ruling: alert darurat pasar di runMonitor hanya jalan bila dependensi `fetchIdxDay` diberikan (handler produksi memberikannya) — kalau salah: tidak ada; tes monitor lama tetap hermetis.
- Task 8: Ruling: 13F per saham — item 13F (Fase 2) tidak terhubung ke ticker karena isi kepemilikan tidak diurai; us_whale_view menulis "tidak ada data 13F" sampai ada item 13F yang tertaut — kalau salah: seksi 13F praktis selalu kosong.
- Task 8: Ruling: tes Fase 1 test_check_full_sections_in_order diubah (baris penutup fase dihapus sesuai rencana; urutan kini memuat "Whale") — kalau salah: tidak ada.
- Task 8: Ruling: whale view juga ikut ke input agent fundamental (lewat extra() yang sama dengan intel/katalis), selain teknikal dan CIO — kalau salah: beberapa token AI ekstra per kandidat.
- Task 9: Ruling: `flash_enabled` tidak dinyalakan otomatis; runbook A.7.5 menyuruh Andhika menyalakannya setelah uji asap Fase 3 — rencana bilang "Fase 3 selesai" dan selesai butuh deploy + uji asap yang hanya bisa Andhika lakukan — kalau salah: rapat kilat tetap mati sampai SQL dijalankan.
- Task 9: Ruling: uji asap Step 4 "dengan kunci asli" tidak bisa (ETHERSCAN/HELIUS belum ada); dijalankan tanpa kunci (jalur RPC publik) + paksa PEPE dipantau — kalau salah: jalur Etherscan/Helius belum teruji live.
- Task 9: Ruling: uji asap menemukan publicnode Arbitrum menolak eth_getLogs tanpa token → ganti RPC resmi gratis arb1.arbitrum.io (dicatat di runbook F), tambah belah rentang getLogs dan isolasi kegagalan per jaringan (commit 8c4eb49) — kalau salah: tidak ada; sebelum perbaikan satu jaringan gagal menghapus semua transfer koin itu.
- Task 9: Ruling: README.md baru dibuat untuk atribusi Etherscan (syarat kunci gratis) — kalau salah: tidak ada.
- Task 9: Ruling: seksi Whale laporan pagi menampilkan net asing 3 beli + 3 jual terbesar seluruh BEI hari bursa terakhir yang selesai — kalau salah: rencana tidak menyebut jumlah; mudah diubah.
- Final: Ruling: Minor #10 (kursor maju sebelum simpan) dinaikkan ke fix pass — efeknya data on-chain hilang permanen saat DB gangguan — test_cursor_not_advanced_when_insert_fails RED→GREEN
- Final: Ruling: Minor #12b (kunci Etherscan kosong diam saja) dinaikkan — ledger T6 menjanjikan peringatan — test_missing_etherscan_key_warns_once RED→GREEN
- Final: Ruling: Minor #13 (tanggal intel UTC) dinaikkan — ruling T6 bilang per tanggal WIB — test_intel_url_date_is_wib RED→GREEN
- Final: Ruling: Minor #14 (label DB mengalahkan CSV) dinaikkan — exchange yang Andhika tambahkan tetap dihitung pembeli — tercakup test_csv_chain_alias_and_csv_beats_db
- Final: Ruling: Minor #15 (alasan kilat "onchain" Bahasa Inggris) dinaikkan — aturan teks Indonesia — test_onchain_flash_reason_indonesian RED→GREEN
- Final: Ruling: Minor #17 (seed listing baris per baris) dinaikkan — ±1.600 permintaan bisa melewati batas 9 menit job pertama — test_upsert_listings_batched RED→GREEN
- Final: Ruling: daftar router DEX (data/dex_contracts.csv) dari alamat publik yang dikenal, diverifikasi hanya "berisi kode kontrak" di tiap jaringan, bukan identitasnya — kalau salah: alamat kontrak lain dikecualikan sebagai pool (tidak pernah dihitung pembeli).
- Final: Ruling: dompet exchange Solana (on-curve) tetap belum berlabel — tidak ada sumber label gratis terverifikasi — kalau salah: inflow ke exchange Solana bisa terbaca sebagai "transfer"/beli.
- Final: Ruling: Declined-to-judge ARB 7% sementara (SK Kep-00157/BEI/10-2026) — dicek web saat Fase 3 T1 (CNBC Indonesia, Bisnis.com, Bareksa) — kalau salah: nilai di settings.market_alert.arb bisa diubah tanpa deploy.
- Final: Ruling: Declined-to-judge ForeignBuy/ForeignSell dalam lembar — diverifikasi live 3 Des (ForeignBuy ≤ Volume, Value/Volume ≈ Close) — kalau salah: angka asing meleset faktor harga.
- Final: Ruling: Declined-to-judge satuan GoPlus/Helius dan cakupan free tier Etherscan — diverifikasi live saat T3/T5 (PEPE top10 25%) — kalau salah: cek kesehatan gagal tertutup (tidak lolos), aman.
- Final: Ruling: Declined-to-judge batas micin hanya menghitung posisi user — perilaku Fase 1 yang sama dengan rapat pagi — kalau salah: paparan micin dari rekomendasi yang belum dibeli tidak dihitung.
- Final: Ruling: Declined-to-judge announcements() selalu kosong — sudah ruling T4 (halaman pengumuman tidak bisa dibaca script) — kalau salah: tahap "diumumkan" tidak pernah terjadi.
- Final: Ruling: Declined-to-judge alert BTC/ARB dobel saat run monitor tumpang tindih — pg_cron tiap menit, fungsi selesai < 1 menit — kalau salah: sesekali alert dobel.
- Final: Ruling: Declined-to-judge koin < 24 candle 1 jam gagal cek kesehatan "volume tidak tersedia" sebelum pesan 48 candle — alasan tetap disebut — kalau salah: tidak ada.

### Fase 4 — Belajar dari hasil

- Ruling: Fase 4 dimulai tanpa deploy Fase 1–3 — Andhika: "lanjutkan sampe semua fase" — kalau salah: uji asap/tombol Telegram Fase 4 menunggu akun.
- Task 1: Ruling: tes Fase 1 test_no_price_field_from_outside diperbarui untuk parameter `rules` — amandemen T1 menambah parameter itu; `rules` hanya membawa pengali ATR & rasio minimal, bukan harga — kalau salah: tidak ada (tes tetap menjaga input harga).
- Task 1: Ruling: monitor TS tidak memanggil loadRules; level/SL/trail_mult sudah dibekukan per rekomendasi saat insert (lebih kuat dari baca ulang versi), loadRules + supabaseRulesFetcher tersedia di _shared/rules.ts dan Rec.rule_version ditambahkan — kalau salah: perlu panggilan loadRules di monitor bila kelak ada angka aturan yang dibaca saat pemantauan.
- Task 1: Ruling: tes tanpa DB memakai versi 1 (conftest autouse mengganti rules._fetch); load_rules menyimpan cache per proses — kalau salah: job panjang yang melintasi persetujuan aturan tetap memakai versi lama sampai job berikutnya (disengaja: satu job = satu versi).
- Task 1: Ruling: migrasi Fase 4 dinamai 0006_learning.sql (bukan 0005) — 0005_grants.sql sudah diterapkan ke produksi saat deploy (hak service_role) — kalau salah: tidak ada; rencana menyebut 0005 hanya sebagai nama.
- Task 2: Ruling: fixture 18 kasus dihitung tangan dari aturan Fase 1 T13; tes Deno langsung hijau karena lifecycle.ts adalah acuan (paritas dibuktikan oleh RED→GREEN sisi Python) — kalau salah: tidak ada.
- Task 3: Ruling: universe_sample berlaku per pasar (sampel acak ber-seed per pasar dari tabel assets) — rencana tidak menyebut; per pasar menjaga tiap pasar terwakili — kalau salah: backtest 3 pasar memakai ≤450 aset (lebih lama, tetap gratis).
- Task 3: Ruling: gaya sederhana = breakout → harian, selain itu → swing (investasi tidak disimulasikan); harian di candle harian hidup 1 candle; swing 10 candle; kedaluwarsa memakai step(None) di close candle terakhir — kalau salah: hasil harian sedikit berbeda dari monitor intraday (keterbatasan candle harian).
- Task 3: Ruling: modal simulasi dalam IDR, saham US memakai kurs tetap USD_IDR=16.000; penilaian utama (avg R, drawdown) tidak bergantung kurs — kalau salah: nilai rupiah kurva simulasi US sedikit meleset.
- Task 3: Ruling: R terealisasi backtest memakai aturan amandemen T4 (0,5×R TP1 + 0,5×R keluar) supaya backtest dan atribusi konsisten; pyarrow ditambah ke dependensi untuk cache parquet — kalau salah: tidak ada.
- Task 3: Ruling: syarat candle dihitung dari jumlah baris data (len), bukan baris non-NaN — kalau salah: tidak ada untuk data nyata (fetch tidak mengembalikan NaN).
- Task 4: Ruling: check.py tidak diubah — amandemen: /cek tidak menulis agent_opinions; tidak ada bagian lain T4 yang menyentuh /cek — kalau salah: tidak ada.
- Task 4: Ruling: arah whale = IDX asing_net_5h (cadangan 1h), US form4_90h.bersih_usd, crypto smart_money_beli_7h>0 → dukung, sinyal on-chain berjudul "exchange"/"tim memindahkan" → tolak, sinyal lain → dukung; tanpa data whale → agent whale tidak dicatat — kalau salah: statistik agent whale bias.
- Task 4: Ruling: tokenomics memakai TokenomicsView.score (≥7 dukung, ≤4 tolak); debat yang dilewati (bull/bear "-") tidak dicatat sebagai pendapat — kalau salah: n agent bull/bear lebih kecil.
- Task 4: Ruling: disiplin — "dipegang setelah alert SL" = masih terbuka atau ditutup > 24 jam setelah event sl/trailing posisi itu; "jual sebelum TP1 tanpa alasan" hanya untuk posisi yang punya rec_id dan tanpa event sl/trailing/tp2/kedaluwarsa sebelum ditutup; selisih zona dalam persen (+ di atas zona, − di bawah) — kalau salah: angka disiplin lebih longgar/ketat.
- Task 4: Ruling: reputasi — rumor dinilai sekali (data.reputasi), menunggu 14 hari kecuali sudah ada fakta resmi; rumor netral/tanpa arah ditandai "netral" tanpa mengubah hits/misses; cek harga ±2 ATR memakai fetch_daily 60 hari (rumor yang terlambat dinilai > ±45 hari jadi netral) — kalau salah: sebagian rumor lama tidak menambah misses.
- Task 4: Ruling: rapat kilat memanggil db.insert_opinions langsung (bukan attribution.write_opinions) supaya memakai objek db modul flash; kegagalan atribusi hanya dicatat di log (rekomendasi tetap terkirim), di morning masuk daftar kegagalan laporan — kalau salah: pendapat kilat yang gagal ditulis tidak terlihat di Telegram.
- Task 5: Ruling: decide_proposal dibuat di migrasi baru 0007_decide_proposal.sql (bukan 0006) — 0006 sudah diterapkan lokal dan migrasi yang diterapkan tidak diedit — biaya kalau salah: satu file migrasi ekstra.
- Task 5: Ruling: usulan 'menunggu' > 7 hari ditandai 'kedaluwarsa' oleh decide_proposal saat tombol ditekan dan oleh submit_proposals (expire_proposals) sebelum usulan baru — spec hanya menyebut status kedaluwarsa tanpa pemicu — biaya kalau salah: status lama tetap 'menunggu' sampai ada aksi.
- Task 5: Ruling: params_diff menyimpan seluruh bobot grup yang ikut dinormalkan, bukan hanya satu kunci — decide_proposal menerapkan diff apa adanya lewat jsonb_set, jadi bobot harus sudah berjumlah 1 — biaya kalau salah: diff lebih panjang di pesan.
- Task 5: Ruling: Auditor memakai Rules._group untuk params lengkap dan payload AI memuat batas_parameter (tanpa RISK_PCT); AI gagal/kuota habis → temuan "Auditor AI tidak tersedia", tanpa usulan — kegagalan AI tidak boleh mematikan rapor mingguan — biaya kalau salah: minggu itu tanpa usulan.
- Task 5: Ruling: commands.ts tidak diubah; callback_query ditangani di bot/index.ts (handleCallback) — commands.ts hanya untuk perintah teks — biaya kalau salah: tidak ada.
- Task 5: Ruling: decide_proposal dicabut dari public/anon/authenticated, hanya service_role — fungsi security definer yang mengubah aturan tidak boleh bisa dipanggil kunci anon — biaya kalau salah: tidak ada.
- Task 6: Ruling: rapor dikirim sebagai 2 pesan + 1 foto (statistik → kurva PNG → disiplin/Auditor/reputasi/keterbatasan), lalu tiap usulan aturan sebagai pesan terpisah dengan tombolnya — inline keyboard melekat ke satu pesan, jadi usulan tidak bisa digabung ke rapor — biaya kalau salah: urutan pesan sedikit berbeda dari daftar brief (usulan setelah catatan keterbatasan; tiap pesan usulan memuat catatan itu juga).
- Task 6: Ruling: kurva memakai equity_snapshots.sim_equity 12 minggu terakhir; kurang dari 2 titik → tanpa foto — brief tidak mengatur data kosong — biaya kalau salah: minggu awal tanpa gambar.
- Task 6: Ruling: --dry-run tidak menulis reputasi dan tidak mengirim usulan, tapi Auditor tetap memanggil AI kalau ≥5 rekomendasi selesai — mode kering untuk smoke tidak boleh mengubah DB — biaya kalau salah: smoke memakai 1 jatah AI evening.
- Task 6: Ruling: AuditResult ditambah field backtest (hasil backtest aturan sekarang) supaya submit_proposals tidak menjalankan backtest 18 bulan dua kali — tambahan, tidak mengubah field yang dikunci — biaya kalau salah: tidak ada.
- Task 6: Ruling: weekly.yml timeout 90 menit — backtest Auditor 18 bulan × 3 pasar × 150 aset — biaya kalau salah: job dibatalkan dan Telegram mengabari lewat if: failure().
- Task 7: Ruling: smoke --phase 4 dijalankan ke DB lokal yang diisi salinan tabel assets produksi (3.726 simbol, read-only dari produksi) — DB lokal tidak punya semesta aset dan produksi belum punya tabel rules; hasil: backtest 3 bulan 37 detik, 280 transaksi, rapor kering tercetak — biaya kalau salah: tidak ada (produksi tidak ditulis).
- Task 7: Ruling: Step 4 (uji tombol Setuju di Telegram) dipindah ke langkah deploy Fase 4 setelah review akhir — butuh migrasi 0006/0007 dan bot baru di produksi — biaya kalau salah: Task 7 tercatat selesai sebelum uji tombol; uji tombol dicatat terpisah di ledger saat deploy.
- Task 7: Ruling: runbook K memuat urutan deploy "migrasi dulu, baru kode" — load_rules membaca tabel rules; kode Fase 4 tanpa migrasi akan gagal — biaya kalau salah: tidak ada.
- Final: Ruling: perbaikan Tokocrypto 451 (relai idx-relay diperluas ke www.tokocrypto.com dan cloudme-toko.2meta.app) dikerjakan di cabang fase-4-learning atas permintaan Andhika, bukan cabang terpisah — checkout sedang dipakai review; ikut deploy bersama Fase 4 — biaya kalau salah: Fase 4 dan perbaikan ini tidak bisa di-deploy terpisah. Fungsi idx-relay sudah di-deploy ke produksi (kompatibel ke belakang) dan teruji dari Tokyo: Tokocrypto 200, BEI 200.
- Final: Ruling: Important 1 diperbaiki dengan mengecualikan harian dari backtest Auditor, bukan simulasi candle 1 jam — candle 60m yfinance hanya ±730 hari dan crypto per jam butuh ratusan panggilan tambahan per run; pengecualian jujur dan murah — biaya kalau salah: aturan gaya harian tidak pernah dioptimasi Auditor.
- Final: Ruling: Important 3 — parameter yang tidak bisa di-backtest tidak dikirim bertombol (spec §11 mengizinkan usulan ambang kesehatan, rencana mewajibkan usulan lolos backtest); dipilih jalur paling aman: temuan saja, ubah manual lewat SQL — biaya kalau salah: Andhika harus mengubah ambang itu manual; perlu keputusan Andhika apakah mau tombol "tanpa backtest".


## Temuan kecil yang ditunda

Tidak diperbaiki; menunggu keputusan Andhika.


### Fase 1 — Fondasi

- Final: minor (deferred): morning insert_recommendation not wrapped (partial inserts, no report; guard notifies)
- Final: minor (deferred): picks with units=0 (batas_micin/lot_melebihi_risiko) still saved & alerted
- Final: minor (deferred): ValidationError text (≤200 chars AI output) in public Actions log
- Final: minor (deferred): split_message hard cut >4096 can split an HTML entity/tag
- Final: minor (deferred): guard + workflow if:failure() send two failure messages
- Final: minor (deferred): /cek AS parsed as market word; /jual ignores market; 1,5lot accepted for IDX
- Final: minor (deferred): /cek shows sizing when decision Hindari / no CIO pick

### Fase 2 — Intel & tesis

- Final: minor (deferred): 13F never collected — filed date < since in the daily 06.00 window.
- Final: minor (deferred): SEC current feed count=100 without paging (busy days drop filings for non-focus tickers).
- Final: minor (deferred): whitepaper downloaded whole before the size cap.
- Final: minor (deferred): rumor credibility not recomputed as a story gains sources.
- Final: minor (deferred): model omitting reasons yields zero picks without a report note.
- Final: minor (deferred): format_alert builds href with esc instead of fmt_link.
- Final: minor (deferred): unlock alert prints a raw float.
- Final: minor (deferred): /tesis shows an ISO date.
- Final: minor (deferred): morning.yml lacks IDX relay secrets.
- Final: minor (deferred): runbook §I table says "tidak jalan" where code sends "basi"; §I overclaims thesis updates for assets without intel.
- Final: minor (deferred): evening AI paragraph may restate numbers in English format.
- Final: minor (deferred): dry run consumes AI quota.

### Fase 3 — On-chain & listing

- Final: minor (deferred): jalur dry run menulis metadata ke DB (pool, supply, umur dompet, kontrak) dan memakai kuota take() nyata.
- Final: minor (deferred): paging Etherscan yang kena batas 10×1.000 melompati sisa transfer di blok terakhir (lanjut dari last+1, bukan last).
- Final: minor (deferred): QuotaNear yang terlewati di tengah run tidak dicoba ulang dengan allow_near; sisa kontrak run itu dilewati dan tercatat gangguan.
- Final: minor (deferred): Etherscan dicoba tiap run untuk jaringan di luar free tier sebelum pindah RPC (hasil UnsupportedChain tidak di-cache).
- Final: minor (deferred): sinyal dompet_baru_serempak memakai alamat terkecil sebagai kunci dedup; klaster yang membesar bisa memberi alert beberapa kali sehari.

### Fase 4 — Belajar dari hasil

- Final: minor (deferred): rapor menulis "N usulan … yang lolos dikirim terpisah" walau mungkin tidak ada yang lolos; hasil backtest usulan yang gagal hanya di log.
- Final: minor (deferred): parameter di pesan usulan memakai kunci mentah (SL_ATR_MULT.swing), bukan label Indonesia.
- Final: minor (deferred): disiplin — posisi harian yang dijual saat sesi berakhir ditandai "dijual sebelum TP1"; semua posisi terbuka dilabeli "Posisi baru" tiap minggu.
- Final: minor (deferred): backtest — ekuitas hanya realized (drawdown terlalu kecil vs mark-to-market), tanpa batas total eksposur terbuka, apply_micin_cap tidak dipakai. Drawdown 39,92% smoke konsisten dengan −0,09R × 280 transaksi, bukan bug hitung.
- Final: minor (deferred): tombol Setuju/Tolak lama tetap terlihat setelah diputuskan (belum editMessageReplyMarkup).
- Final: minor (deferred): reputasi hanya menengok 21 hari; kalau satu job mingguan gagal, rumor lebih tua tidak pernah dinilai.
- Final: minor (deferred): import HEALTH tak terpakai di risk/health.py; tanggal rapor mingguan format ISO, bukan fmt_day; rules.ts loadRules tidak dipakai produksi.
