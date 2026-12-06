// Edge Function `bot`: webhook Telegram. Deploy dengan --no-verify-jwt; dilindungi secret_token webhook.
import { promoteToRecommendation } from "../_shared/promote.ts";
import { type Market, MAX_TOTAL_RISK_PCT, openRiskIdr, sizePosition, type Tier } from "../_shared/sizing.ts";
import { esc, fmtIdr, fmtNum, fmtPrice } from "../_shared/telegram.ts";
import { HELP, parseCommand } from "./commands.ts";

// deno-lint-ignore no-explicit-any
type Row = Record<string, any>;

export interface BotDb {
  getSetting(key: string): Promise<unknown>;
  setSetting(key: string, value: unknown): Promise<void>;
  assetsBySymbol(symbol: string): Promise<{ symbol: string; market: string; tier: string }[]>;
  openRecs(): Promise<Row[]>;
  recById?(id: string): Promise<Row | null>;
  openUserPositions(): Promise<Row[]>;
  insertPosition(row: Row): Promise<string>;
  updatePosition(id: string, patch: Row): Promise<void>;
  deletePosition?(id: string): Promise<void>;
  micinExposure(): Promise<number>;
  thesesBySymbol(symbol: string): Promise<Row[]>;
  /** Fungsi Postgres decide_proposal: 'disetujui' | 'ditolak' | 'sudah_diproses'. */
  decideProposal?(id: string, ok: boolean): Promise<string>;
  recentChecks?(limit: number): Promise<Row[]>;
  insertRecommendation?(row: Row): Promise<string>;
}

export interface BotDeps {
  db: BotDb;
  chatId: string;
  send(chatId: string, text: string, replyMarkup?: unknown): Promise<void>;
  /** mode: "cek" (bawaan) atau perintah ringan (whale, berita, whitepaper, bandingkan, screen). */
  dispatchCek(symbol: string, market: string | null, mode?: string): Promise<void>;
  usdIdr(): Promise<number>;
  now?(): Date;
  answerCallback?(callbackId: string, text: string): Promise<void>;
  clearMarkup?(chatId: string, messageId: number): Promise<void>;
}

const PROPOSAL_DATA = /^rp:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}):(ok|no)$/;
const REC_DATA = /^rec:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/i;
const ACTION_DATA = /^act:(cek|berita|whale):(IDX|US|CRYPTO):([A-Z0-9._-]+)$/;
const SCREEN_DATA = /^scr:(IDX|US|CRYPTO):(harian|pullback|breakout|rebound|swing|investasi|micin)$/;
const PROMOTE_DATA = /^prom:(cek|screen):(IDX|US|CRYPTO):([A-Z0-9._-]+)$/;
export const ALREADY_DONE = "Usulan ini sudah diproses atau kedaluwarsa.";
export const RULES_CHANGED =
  "Aturan sudah berubah sejak usulan ini dibuat, jadi usulan ini dibatalkan. Tunggu usulan baru dari Auditor.";

/** Tombol Setuju/Tolak usulan aturan (Fase 4) & tombol aksi cepat (Cek/Berita/Whale). Hanya pemilik. */
async function handleCallback(cq: Row, deps: BotDeps): Promise<void> {
  let answer = "";
  try {
    const owner = String(cq.from?.id) === String(deps.chatId) && String(cq.message?.chat?.id) === String(deps.chatId);
    if (!owner) {
      answer = "Tidak diizinkan.";
      return;
    }
    const raw = String(cq.data ?? "");
    const scr = SCREEN_DATA.exec(raw);
    if (scr) {
      const [, market, strat] = scr;
      await deps.dispatchCek(strat, market, "screen");
      answer = `🔎 Screener ${MARKET_LABEL[market] ?? market} (${strat}) sedang dijalankan (±1–3 menit).`;
      await deps.send(deps.chatId, answer);
      return;
    }
    const act = ACTION_DATA.exec(raw);
    if (act) {
      const [, mode, market, symbol] = act;
      await deps.dispatchCek(symbol, market, mode);
      answer = mode === "cek"
        ? `Tim sedang menganalisis ${symbol} (±2–5 menit).`
        : `${TASK_LABEL[mode] ?? mode} ${symbol} sedang disiapkan (±1–3 menit).`;
      await deps.send(deps.chatId, answer);
      return;
    }
    const prom = PROMOTE_DATA.exec(raw);
    if (prom) {
      const [, origin, market, symbol] = prom;
      const res = await promoteToRecommendation(deps.db, {
        origin: origin as "cek" | "screen",
        symbol,
        market: market as Market,
        usdIdr: deps.usdIdr,
        now: deps.now ? deps.now() : new Date(),
      });
      answer = res.message;
      await deps.send(deps.chatId, res.ok ? `🚀 ${esc(res.message)}` : `⚠️ ${esc(res.message)}`);
      return;
    }
    const rm = REC_DATA.exec(raw);
    if (rm) {
      const rec = deps.db.recById ? await deps.db.recById(rm[1]) : null;
      if (!rec) {
        answer = "Detail rekomendasi tidak ditemukan.";
        await deps.send(deps.chatId, answer);
        return;
      }
      await deps.send(deps.chatId, formatFullRec(rec));
      answer = `Detail ${rec.symbol} dikirim.`;
      return;
    }
    const m = PROPOSAL_DATA.exec(raw);
    if (!m || !deps.db.decideProposal) {
      answer = "Tombol tidak dikenal.";
      return;
    }
    const res = await deps.db.decideProposal(m[1], m[2] === "ok");
    answer = res === "disetujui"
      ? "✅ Usulan disetujui. Aturan versi baru berlaku untuk rekomendasi berikutnya; rekomendasi yang masih terbuka tetap memakai aturannya sendiri."
      : res === "ditolak"
      ? "❌ Usulan ditolak. Aturan tidak berubah."
      : res === "aturan_berubah"
      ? RULES_CHANGED
      : ALREADY_DONE;
    await deps.send(deps.chatId, answer);
    const mid = cq.message?.message_id;
    if (deps.clearMarkup && typeof mid === "number") {
      try {
        await deps.clearMarkup(deps.chatId, mid);
      } catch (_e) { /* abaikan bila pesan sudah terlalu lama / sudah diedit */ }
    }
  } finally {
    if (deps.answerCallback && cq.id) await deps.answerCallback(String(cq.id), answer.slice(0, 190));
  }
}

const MARKET_LABEL: Record<string, string> = { IDX: "saham Indo", US: "saham US", CRYPTO: "crypto" };
const MARKET_ARG: Record<string, string> = { IDX: "saham", US: "us", CRYPTO: "crypto" };
const ccyOf = (market: string) => (market === "US" ? "USD" : "IDR");

function units(qty: number, market: string): string {
  if (market === "IDX") return `${fmtNum(Math.floor(qty / 100))} lot (${fmtNum(qty)} lembar)`;
  const s = fmtNum(qty, qty < 1 ? 6 : 4).replace(/,?0+$/, "");
  return `${s} ${market === "US" ? "lembar" : "koin"}`;
}

function pct(x: number): string {
  return `${x >= 0 ? "+" : ""}${fmtNum(x * 100, 2)}%`;
}

const RULE_NAME: Record<string, string> = {
  laba_turun_2q: "laba turun 2 kuartal", unlock_besar: "unlock token besar", intel_negatif_resmi: "kabar resmi negatif",
  harga_tutup_di_bawah: "harga tutup di bawah level", lainnya: "lainnya (dipantau manual)",
};

function fmtIsoDateId(iso: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return iso;
  const mon = BULAN[Number(m[2]) - 1];
  return mon ? `${Number(m[3])} ${mon} ${m[1]}` : iso;
}

function formatFullRec(r: Row): string {
  const ccy = String(r.quote_ccy ?? ccyOf(String(r.market ?? "IDX")));
  const p = (x: unknown) => fmtPrice(Number(x), ccy);
  const exp = r.expires_at ? fmtIsoDateId(String(r.expires_at).slice(0, 10)) : "-";
  const venues = Array.isArray(r.venues) && r.venues.length ? r.venues.join(", ") : "-";
  const src = Array.isArray(r.sources) && r.sources.length ? r.sources.join("; ") : "-";
  const lines = [
    `<b>📄 Detail Lengkap: ${esc(r.symbol)}</b> (${MARKET_LABEL[r.market] ?? esc(r.market)} · ${esc(r.style ?? "")})`,
    `Status: ${esc(r.status ?? "-")} · Keyakinan: ${r.conviction ?? "-"}/10 · Beli di: ${esc(venues)}`,
    `Zona masuk: ${p(r.entry_low)}–${p(r.entry_high)}`,
    `TP1: ${p(r.tp1)} · TP2: ${p(r.tp2)} · SL: ${p(r.sl)} · Rasio 1:${fmtNum(Number(r.rr ?? 0), 1)}`,
    `Tenggat: ${esc(exp)} · Risiko modal: ${fmtNum(Number(r.risk_pct ?? 0) * 100, 2)}%`,
    "",
    `<b>Tesis:</b> ${esc(String(r.thesis ?? "-"))}`,
    `🐂 <b>Bull:</b> ${esc(String(r.bull ?? "-"))}`,
    `🐻 <b>Bear:</b> ${esc(String(r.bear ?? "-"))}`,
    `Sumber: ${esc(src)}`,
  ];
  return lines.join("\n");
}

function formatThesis(t: Row): string {
  const b = (t.body ?? {}) as Row;
  const list = (xs: unknown) => (Array.isArray(xs) ? xs : []).map((x) => `• ${esc(String(x))}`);
  const tgl = t.updated_at ? fmtIsoDateId(String(t.updated_at).slice(0, 10)) : "";
  const lines = [`<b>Tesis ${esc(t.symbol)}</b> (${MARKET_LABEL[t.market] ?? esc(t.market)}) · versi ${t.version}` +
    (tgl ? ` · diperbarui ${esc(tgl)}` : ""), "", esc(String(b.story ?? "-"))];
  const cat = list(b.catalysts), risk = list(b.risks);
  if (cat.length) lines.push("", "<b>Katalis</b>", ...cat);
  if (risk.length) lines.push("", "<b>Risiko</b>", ...risk);
  const rules = (Array.isArray(t.invalidation) ? t.invalidation : []) as Row[];
  if (rules.length) {
    lines.push("", "<b>Syarat gugur</b>",
      ...rules.map((r) => `• ${esc(String(r.description ?? ""))} <i>(${esc(RULE_NAME[r.kind] ?? r.kind)})</i>`));
  }
  const src = (Array.isArray(b.sources) ? b.sources : []).slice(0, 6);
  if (src.length) lines.push("", `Sumber: ${src.map((s: unknown) => esc(String(s))).join(" · ")}`);
  return lines.join("\n");
}

async function resolveMarket(deps: BotDeps, symbol: string, market: string | null, recs: Row[]) {
  if (market) return { market };
  const fromRecs = [...new Set(recs.filter((r) => r.symbol === symbol).map((r) => r.market as string))];
  if (fromRecs.length === 1) return { market: fromRecs[0] };
  const fromAssets = [...new Set((await deps.db.assetsBySymbol(symbol)).map((a) => a.market))];
  const all = [...new Set([...fromRecs, ...fromAssets])];
  if (all.length === 1) return { market: all[0] };
  if (all.length > 1) {
    return { ask: `${esc(symbol)} yang mana: ${all.map((m) => MARKET_LABEL[m]).join(" atau ")}?` +
      ` Ulangi dengan menambah pasar, mis. ${all.map((m) => `<code>${esc(symbol)} ${MARKET_ARG[m]}</code>`).join(" / ")}` };
  }
  return { market: null };
}

const TASK_LABEL: Record<string, string> = {
  whale: "🐋 Data whale", berita: "📰 Berita", whitepaper: "📄 Tokenomics & whitepaper", bandingkan: "⚖️ Perbandingan",
  portofolio: "📊 Tinjauan portofolio", tanya: "💬 Jawaban tim AI", rapor: "📈 Rekam jejak sistem",
  screen: "🔎 Screener",
};
const BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"];

/** Jam sibuk DeepSeek: 01-04 dan 06-10 UTC, Senin-Jumat (sama dengan hedge/agents/ai_cost.py). */
export function isPeak(d: Date): boolean {
  const day = d.getUTCDay(), h = d.getUTCHours();
  return day >= 1 && day <= 5 && ((h >= 1 && h < 4) || (h >= 6 && h < 10));
}

/** Balasan /biaya: taksiran biaya DeepSeek bulan ini (dicatat kode Python di settings.deepseek_spend). */
async function costText(db: BotDb, now: Date): Promise<string> {
  const wib = new Date(now.getTime() + 7 * 3600_000);
  const month = `${wib.getUTCFullYear()}-${String(wib.getUTCMonth() + 1).padStart(2, "0")}`;
  const spend = (await db.getSetting("deepseek_spend") ?? {}) as Row;
  const cap = { target_rp: 75_000, maks_rp: 100_000, ...((await db.getSetting("deepseek_cap") ?? {}) as Row) };
  const rp = spend.bulan === month ? Number(spend.rp ?? 0) : 0;
  const next = BULAN[(wib.getUTCMonth() + 1) % 12];
  const status = rp >= cap.maks_rp
    ? `🛑 Batas tercapai: DeepSeek berhenti sampai 1 ${next}; semua analisis memakai Gemini/Groq gratis.`
    : rp >= cap.target_rp
    ? "Lewat target: job terjadwal memakai Gemini/Groq dulu; /cek tetap DeepSeek sampai batas maksimum."
    : "DeepSeek dipakai lebih dulu (job intel di jam sibuk memakai Gemini/Groq dulu).";
  const peak = isPeak(now)
    ? "Sekarang jam sibuk DeepSeek (tarif penuh). Lebih hemat di luar 08.00–11.00 dan 13.00–17.00 WIB."
    : "Sekarang di luar jam sibuk DeepSeek (tarif separuh).";
  return [
    `<b>💸 Biaya DeepSeek</b> · ${BULAN[wib.getUTCMonth()]} ${wib.getUTCFullYear()}`,
    `Terpakai: ${fmtIdr(rp)} (target ${fmtIdr(cap.target_rp)}, maks ${fmtIdr(cap.maks_rp)})`,
    status, peak,
    "<i>Taksiran kode dari jumlah token; tagihan resmi ada di dashboard DeepSeek.</i>",
  ].join("\n");
}

async function menuText(db: BotDb, now: Date): Promise<string> {
  const wib = new Date(now.getTime() + 7 * 3600_000);
  const month = `${wib.getUTCFullYear()}-${String(wib.getUTCMonth() + 1).padStart(2, "0")}`;
  const spend = (await db.getSetting("deepseek_spend") ?? {}) as Row;
  const cap = { target_rp: 75_000, maks_rp: 100_000, ...((await db.getSetting("deepseek_cap") ?? {}) as Row) };
  const rp = spend.bulan === month ? Number(spend.rp ?? 0) : 0;
  const peak = isPeak(now)
    ? "jam sibuk DeepSeek (tarif penuh; lebih hemat di luar 08.00–11.00 & 13.00–17.00 WIB)"
    : "di luar jam sibuk DeepSeek (tarif separuh)";
  return [
    "<b>📋 Daftar Perintah & Perkiraan Biaya</b>",
    "",
    "<b>🟢 Gratis (Rp0 · langsung dibalas bot)</b>",
    "• <code>/menu</code> (atau <code>/daftar</code>) — tampilkan panduan & biaya ini",
    "• <code>/posisi</code> — daftar posisi terbuka & untung/rugi",
    "• <code>/modal 10jt</code> — atur modal untuk hitung porsi",
    "• <code>/beli BBCA 9.500 1lot [sl 9.100 tp 10.300]</code> — catat beli (+ SL/TP manual)",
    "• <code>/jual BBCA 9.600 [1lot]</code> — catat jual & hitung PnL",
    "• <code>/sl BBCA 9.600</code> — ubah level stop loss posisi terbuka",
    "• <code>/batal [BBCA]</code> — hapus posisi terakhir yang salah catat",
    "• <code>/pantau [BBCA | hapus BBCA]</code> — kelola watchlist pribadi",
    "• <code>/tesis BBCA</code> — baca tesis terakhir yang tersimpan",
    "• <code>/biaya</code> — rincian pemakaian & batas DeepSeek bulan ini",
    "• <code>/rapor</code> — rekam jejak sistem: menang, expectancy R, kalibrasi keyakinan, vs IHSG/S&P/BTC (±1 menit)",
    "",
    "<b>🟡 Ringan — 1 panggilan AI (±Rp50–170 · ±1–3 menit)</b>",
    "• <code>/whale BBCA</code> — jejak pemain besar + bacaan tim AI",
    "• <code>/berita BBCA</code> — berita, keterbukaan, katalis + bacaan AI",
    "• <code>/whitepaper SOL</code> — tokenomics & whitepaper crypto (cache 30 hari) + AI",
    "• <code>/bandingkan BBCA BBRI</code> — bandingkan dua aset berdampingan",
    "• <code>/screen [idx|us|crypto] [pullback|breakout|harian|investasi]</code> — screener strategi + kurasi CIO",
    "• <code>/portofolio</code> — tinjauan risiko, konsentrasi & korelasi posisi nyata",
    "• <code>/tanya ...</code> — tanya bebas ke tim AI berbasis data tersimpan",
    "",
    "<b>🔵 Analisis Lengkap — 3 tahap pro (±Rp150–280 · ±Rp75–140 off-peak · ±1–2 menit)</b>",
    "• <code>/cek BBCA</code> — Weekly+Daily, Analis (flash), Bear lintas-model (gratis), CIO+Tesis (v4-pro) + zona masuk, TP, SL & porsi modal",
    "",
    `<b>💸 Status DeepSeek (${BULAN[wib.getUTCMonth()]} ${wib.getUTCFullYear()}):</b>`,
    `Terpakai ${fmtIdr(rp)} · target ${fmtIdr(cap.target_rp)} · maks ${fmtIdr(cap.maks_rp)}`,
    `Saat ini: ${peak}.`,
    "<i>Tip: tambah kata pasar bila simbol sama (mis. <code>SOL crypto</code> / <code>NVDA us</code>).</i>",
  ].join("\n");
}

export async function handleUpdate(update: Row, deps: BotDeps): Promise<void> {
  if (update?.callback_query) {
    await handleCallback(update.callback_query, deps);
    return;
  }
  const m = update?.message;
  if (!m?.text || String(m.chat?.id) !== String(deps.chatId)) return;
  const reply = (t: string) => deps.send(deps.chatId, t);
  const parsed = parseCommand(m.text);
  if ("error" in parsed) {
    await reply(`${esc(parsed.error)}\nContoh: <code>${esc(parsed.usage)}</code>`);
    return;
  }
  const db = deps.db;

  switch (parsed.cmd) {
    case "menu":
      await reply(await menuText(db, deps.now ? deps.now() : new Date()));
      return;

    case "bantuan":
      await reply(esc(HELP));
      return;

    case "modal": {
      await db.setSetting("capital", parsed.amount);
      const lines = [`Modal disimpan: ${fmtIdr(parsed.amount)}.`];
      const recs = await db.openRecs();
      if (recs.length) lines.push("", "Porsi untuk rekomendasi yang masih terbuka:");
      for (const r of recs) {
        const s = sizePosition(parsed.amount, r.market as Market, r.tier as Tier, r.conviction,
          (r.entry_low + r.entry_high) / 2, r.sl, r.fx_at_entry ?? 1);
        lines.push(`• <b>${esc(r.symbol)}</b>: ${units(s.units, r.market)} ≈ ${fmtIdr(s.value)}` +
          (s.flag === "lot_melebihi_risiko" ? " ⚠️ 1 lot melebihi batas risiko" : ""));
      }
      await reply(lines.join("\n"));
      return;
    }

    case "screen_menu":
      await deps.send(
        deps.chatId,
        "<b>🔎 Pilih Pasar & Strategi Screener</b>\n<i>Kode menyaring teknikal/fundamental + pra-cek R:R, lalu Kepala Tim mengkurasi kandidat terbaik:</i>",
        {
          inline_keyboard: [
            [{ text: "🇮🇩 IDX Pullback", callback_data: "scr:IDX:pullback" }, { text: "🇮🇩 IDX Breakout", callback_data: "scr:IDX:breakout" }],
            [{ text: "🇮🇩 IDX Rebound", callback_data: "scr:IDX:rebound" }, { text: "🇮🇩 IDX Harian", callback_data: "scr:IDX:harian" }],
            [{ text: "🇮🇩 IDX Investasi", callback_data: "scr:IDX:investasi" }, { text: "🇺🇸 US Swing", callback_data: "scr:US:swing" }],
            [{ text: "🇺🇸 US Rebound", callback_data: "scr:US:rebound" }, { text: "🇺🇸 US Investasi", callback_data: "scr:US:investasi" }],
            [{ text: "🪙 Crypto Swing", callback_data: "scr:CRYPTO:swing" }, { text: "🪙 Crypto Rebound", callback_data: "scr:CRYPTO:rebound" }],
            [{ text: "🪙 Crypto Harian", callback_data: "scr:CRYPTO:harian" }, { text: "🧪 Crypto Micin", callback_data: "scr:CRYPTO:micin" }],
          ],
        },
      );
      return;

    case "cek": {
      const res = await resolveMarket(deps, parsed.symbol, parsed.market, []);
      if ("ask" in res) {
        await reply(res.ask!);
        return;
      }
      await deps.dispatchCek(parsed.symbol, res.market);
      await reply(`Tim sedang menganalisis <b>${esc(parsed.symbol)}</b>, ±2–5 menit.`);
      return;
    }

    case "tugas": {
      let market = parsed.market;
      if (parsed.mode !== "bandingkan" && parsed.mode !== "portofolio" && parsed.mode !== "tanya"
          && parsed.mode !== "rapor" && parsed.mode !== "screen") {
        const res = await resolveMarket(deps, parsed.symbol, parsed.market, []);
        if ("ask" in res) {
          await reply(res.ask!);
          return;
        }
        market = res.market as typeof market;
      }
      await deps.dispatchCek(parsed.symbol, market, parsed.mode);
      const what = parsed.mode === "bandingkan"
        ? parsed.symbol.replace(",", " vs ")
        : parsed.mode === "portofolio"
        ? "posisimu"
        : parsed.mode === "rapor"
        ? "sejak awal"
        : parsed.mode === "screen"
        ? `${MARKET_LABEL[market ?? "IDX"] ?? market} · ${parsed.symbol}`
        : parsed.mode === "tanya"
        ? `“${parsed.symbol.slice(0, 60)}”`
        : parsed.symbol;
      await reply(`${TASK_LABEL[parsed.mode]} <b>${esc(what)}</b> sedang disiapkan, ±1–3 menit.`);
      return;
    }

    case "biaya":
      await reply(await costText(db, deps.now ? deps.now() : new Date()));
      return;

    case "tesis": {
      const all = (await db.thesesBySymbol(parsed.symbol))
        .filter((t) => !parsed.market || t.market === parsed.market);
      if (!all.length) {
        await reply(`Belum ada tesis. Coba /cek ${esc(parsed.symbol)} dulu.`);
        return;
      }
      if (all.length > 1) {
        const ms = all.map((t) => t.market as string);
        await reply(`${esc(parsed.symbol)} yang mana: ${ms.map((m) => MARKET_LABEL[m]).join(" atau ")}? ` +
          `Ulangi dengan menambah pasar, mis. ${ms.map((m) => `<code>/tesis ${esc(parsed.symbol)} ${MARKET_ARG[m]}</code>`).join(" / ")}`);
        return;
      }
      await reply(formatThesis(all[0]));
      return;
    }

    case "beli": {
      const recs = await db.openRecs();
      const res = await resolveMarket(deps, parsed.symbol, parsed.market, recs);
      if ("ask" in res) {
        await reply(res.ask!);
        return;
      }
      if (!res.market) {
        await reply(`Pasar ${esc(parsed.symbol)} tidak diketahui. Tambahkan pasar, mis. ` +
          `<code>/beli ${esc(parsed.symbol)} 120 1 us</code> atau <code>... crypto</code>.`);
        return;
      }
      const market = res.market;
      if (parsed.lots && market !== "IDX") {
        await reply("Satuan lot hanya untuk saham Indo. Untuk saham US/crypto tulis jumlah unit.");
        return;
      }
      const qty = parsed.lots ? parsed.qty * 100 : parsed.qty;
      const rec = recs.find((r) => r.symbol === parsed.symbol && r.market === market) ?? null;
      const asset = (await db.assetsBySymbol(parsed.symbol)).find((a) => a.market === market);
      const tier = rec?.tier ?? asset?.tier ?? null;
      const fx = market === "US" ? (rec?.fx_at_entry ?? await deps.usdIdr()) : 1;
      const slVal = parsed.sl ?? rec?.sl ?? null;
      const tp1Val = parsed.tp1 ?? rec?.tp1 ?? null;
      const tp2Val = parsed.tp2 ?? rec?.tp2 ?? null;
      await db.insertPosition({
        source: "user", rec_id: rec?.id ?? null, symbol: parsed.symbol, market, tier, qty, qty_open: qty,
        entry_price: parsed.price, quote_ccy: ccyOf(market), fx_at_entry: fx, status: "aktif",
        stop_current: slVal, ...(parsed.tp1 != null ? { tp1_target: parsed.tp1 } : {}),
        ...(parsed.tp2 != null ? { tp2_target: parsed.tp2 } : {}),
        high_since: parsed.price, tp1_hit: false, realized_pnl: 0,
        last_price: parsed.price, opened_at: new Date().toISOString(),
      });
      const p = (x: number) => fmtPrice(x, ccyOf(market));
      const lines = [`Tercatat: beli <b>${esc(parsed.symbol)}</b> ${units(qty, market)} @ ${p(parsed.price)}` +
        ` ≈ ${fmtIdr(qty * parsed.price * fx)}.`];
      if (rec) {
        lines.push(`Alert mengikuti level rekomendasi: TP1 ${p(tp1Val)} · TP2 ${p(tp2Val)} · SL ${p(slVal)}.`);
      } else if (slVal != null || tp1Val != null) {
        const lv = [slVal != null ? `SL ${p(slVal)}` : null, tp1Val != null ? `TP1 ${p(tp1Val)}` : null,
          tp2Val != null ? `TP2 ${p(tp2Val)}` : null].filter(Boolean).join(" · ");
        lines.push(`Alert manual aktif: ${lv}. Harga terakhir dipantau otomatis.`);
      } else {
        lines.push(`Tidak ada rekomendasi terbuka untuk aset ini, jadi dicatat tanpa alert SL/TP (harga tetap dipantau; pasang SL kapan saja lewat <code>/sl ${esc(parsed.symbol)} HARGA</code>).`);
      }
      const capital = Number(await db.getSetting("capital") ?? 0);
      if (tier === "MICIN") {
        const total = (await db.micinExposure()) + qty * parsed.price * fx;
        if (capital > 0 && total > 0.1 * capital) {
          lines.push(`⚠️ Total paparan micin ${fmtIdr(total)} melebihi 10% modal (${fmtIdr(0.1 * capital)}).`);
        }
      }
      if (capital > 0) {
        const totalRisk = openRiskIdr(await db.openUserPositions());
        if (totalRisk > MAX_TOTAL_RISK_PCT * capital) {
          lines.push(`⚠️ Total risiko terbuka ke SL ${fmtIdr(totalRisk)} melebihi ${fmtNum(MAX_TOTAL_RISK_PCT * 100, 0)}% modal (${fmtIdr(MAX_TOTAL_RISK_PCT * capital)}).`);
        }
      }
      await reply(lines.join("\n"));
      return;
    }

    case "jual": {
      const allOpen = (await db.openUserPositions())
        .filter((p) => p.symbol === parsed.symbol && (!parsed.market || p.market === parsed.market))
        .sort((a, b) => String(a.opened_at ?? "").localeCompare(String(b.opened_at ?? "")));
      if (!allOpen.length) {
        await reply(`Tidak ada posisi terbuka ${esc(parsed.symbol)}.`);
        return;
      }
      const markets = [...new Set(allOpen.map((p) => p.market as string))];
      if (markets.length > 1) {
        await reply(`${esc(parsed.symbol)} yang mana: ${markets.map((m) => MARKET_LABEL[m]).join(" atau ")}? ` +
          `Ulangi dengan menambah pasar, mis. ${markets.map((m) => `<code>/jual ${esc(parsed.symbol)} ${parsed.price} ${MARKET_ARG[m]}</code>`).join(" / ")}`);
        return;
      }
      const open = allOpen;
      const market = open[0].market as string;
      const totalOpen = open.reduce((a, p) => a + Number(p.qty_open), 0);
      let remaining = parsed.qty === null ? totalOpen : (parsed.lots ? parsed.qty * 100 : parsed.qty);
      remaining = Math.min(remaining, totalOpen);
      const sold = remaining;
      let pnl = 0;
      let cost = 0;
      for (const p of open) {
        if (remaining <= 1e-12) break;
        const take = Math.min(remaining, Number(p.qty_open));
        const fx = Number(p.fx_at_entry ?? 1);
        const piece = take * (parsed.price - Number(p.entry_price)) * fx;
        pnl += piece;
        cost += take * Number(p.entry_price) * fx;
        remaining -= take;
        const left = Number(p.qty_open) - take;
        await db.updatePosition(p.id, {
          qty_open: left, realized_pnl: Number(p.realized_pnl ?? 0) + piece, last_price: parsed.price,
          exit_price: parsed.price,
          ...(left <= 1e-12 ? { status: "ditutup", closed_at: new Date().toISOString() } : {}),
        });
      }
      await reply(`Tercatat: jual <b>${esc(parsed.symbol)}</b> ${units(sold, market)} @ ` +
        `${fmtPrice(parsed.price, ccyOf(market))}. Untung/rugi: ${fmtIdr(pnl)} (${pct(cost ? pnl / cost : 0)}).`);
      return;
    }

    case "posisi": {
      const open = await db.openUserPositions();
      if (!open.length) {
        await reply("Belum ada posisi terbuka. Catat dengan <code>/beli</code>.");
        return;
      }
      let total = 0;
      const lines = ["<b>Posisi terbuka</b>"];
      for (const p of open) {
        const fx = Number(p.fx_at_entry ?? 1);
        const last = Number(p.last_price ?? p.entry_price);
        const pnl = Number(p.qty_open) * (last - Number(p.entry_price)) * fx;
        total += pnl;
        const ccy = p.quote_ccy ?? ccyOf(p.market);
        lines.push(`• <b>${esc(p.symbol)}</b> ${units(Number(p.qty_open), p.market)} · beli ${fmtPrice(p.entry_price, ccy)}` +
          ` · terakhir ${fmtPrice(last, ccy)} · ${fmtIdr(pnl)} (${pct(last / Number(p.entry_price) - 1)})`);
      }
      lines.push(`Total belum terealisasi: ${fmtIdr(total)}`);
      await reply(lines.join("\n"));
      return;
    }

    case "sl": {
      const open = (await db.openUserPositions())
        .filter((p) => p.symbol === parsed.symbol && (!parsed.market || p.market === parsed.market));
      if (!open.length) {
        await reply(`Tidak ada posisi terbuka ${esc(parsed.symbol)}.`);
        return;
      }
      const markets = [...new Set(open.map((p) => p.market as string))];
      if (markets.length > 1) {
        await reply(`${esc(parsed.symbol)} yang mana: ${markets.map((m) => MARKET_LABEL[m]).join(" atau ")}? ` +
          `Ulangi dengan menambah pasar, mis. ${markets.map((m) => `<code>/sl ${esc(parsed.symbol)} ${parsed.price} ${MARKET_ARG[m]}</code>`).join(" / ")}`);
        return;
      }
      for (const p of open) {
        await db.updatePosition(p.id, { stop_current: parsed.price, ...(p.alert_status === "sl" ? { alert_status: "aktif" } : {}) });
      }
      await reply(`SL posisi <b>${esc(parsed.symbol)}</b> diperbarui ke ${fmtPrice(parsed.price, ccyOf(markets[0]))}.`);
      return;
    }

    case "batal": {
      if (!db.deletePosition) {
        await reply("Hapus posisi tidak tersedia.");
        return;
      }
      const open = (await db.openUserPositions())
        .filter((p) => !parsed.symbol || p.symbol === parsed.symbol)
        .sort((a, b) => String(b.opened_at ?? "").localeCompare(String(a.opened_at ?? "")));
      if (!open.length) {
        await reply(parsed.symbol ? `Tidak ada posisi terbuka ${esc(parsed.symbol)}.` : "Tidak ada posisi terbuka untuk dibatalkan.");
        return;
      }
      const target = open[0];
      await db.deletePosition(target.id);
      await reply(`🗑️ Posisi terakhir <b>${esc(target.symbol)}</b> (${units(Number(target.qty_open), target.market)} @ ` +
        `${fmtPrice(target.entry_price, target.quote_ccy ?? ccyOf(target.market))}) dibatalkan/dihapus.`);
      return;
    }

    case "pantau": {
      const cur = (Array.isArray(await db.getSetting("watchlist")) ? await db.getSetting("watchlist") : []) as [string, string][];
      if (parsed.action === "daftar") {
        if (!cur.length) {
          await reply("Daftar pantauan kosong. Tambah dengan <code>/pantau BBCA</code>.");
          return;
        }
        const lines = ["<b>👀 Daftar pantauan pribadi</b>",
          ...cur.map(([m, s]) => `• <b>${esc(s)}</b> (${MARKET_LABEL[m] ?? esc(m)})`)];
        await reply(lines.join("\n"));
        return;
      }
      const sym = parsed.symbol!;
      if (parsed.action === "hapus") {
        const next = cur.filter(([m, s]) => !(s === sym && (!parsed.market || m === parsed.market)));
        if (next.length === cur.length) {
          await reply(`${esc(sym)} tidak ada di daftar pantauan.`);
          return;
        }
        await db.setSetting("watchlist", next);
        await reply(`<b>${esc(sym)}</b> dihapus dari daftar pantauan.`);
        return;
      }
      const res = await resolveMarket(deps, sym, parsed.market, []);
      if ("ask" in res) {
        await reply(res.ask!);
        return;
      }
      const market = res.market ?? "IDX";
      if (!cur.some(([m, s]) => m === market && s === sym)) {
        cur.push([market, sym]);
        await db.setSetting("watchlist", cur);
      }
      await reply(`👀 <b>${esc(sym)}</b> (${MARKET_LABEL[market]}) ditambahkan ke daftar pantauan.`);
      return;
    }
  }
}

export async function handleRequest(req: Request, secret: string | undefined, deps: BotDeps): Promise<Response> {
  if (!secret || req.headers.get("X-Telegram-Bot-Api-Secret-Token") !== secret) {
    return new Response("unauthorized", { status: 401 });
  }
  try {
    await handleUpdate(await req.json(), deps);
  } catch (e) {
    console.error("bot gagal", e);
    try {
      await deps.send(deps.chatId, `⚠️ Bot error: ${esc((e as Error).message ?? e)}`);
    } catch (_e) { /* abaikan */ }
  }
  // Selalu 200 supaya Telegram tidak mengulang update yang sama terus-menerus.
  return new Response("ok");
}

// ---------- produksi ----------
async function createBotDb(): Promise<BotDb> {
  const { createClient } = await import("npm:@supabase/supabase-js@2");
  const sb = createClient(Deno.env.get("SUPABASE_URL")!,
    Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? Deno.env.get("SB_SECRET_KEY")!, { auth: { persistSession: false } });
  // deno-lint-ignore no-explicit-any
  const ok = (res: { data: any; error: any }) => {
    if (res.error) throw new Error(res.error.message ?? String(res.error));
    return res.data;
  };
  const openUser = async () => ok(await sb.from("positions").select("*").eq("source", "user").neq("status", "ditutup"));
  return {
    getSetting: async (k) => (ok(await sb.from("settings").select("value").eq("key", k))[0]?.value ?? null),
    setSetting: async (k, v) => void ok(await sb.from("settings").upsert({ key: k, value: v })),
    assetsBySymbol: async (s) => ok(await sb.from("assets").select("symbol,market,tier").eq("symbol", s)),
    openRecs: async () => ok(await sb.from("recommendations").select("*").in("status", ["menunggu", "aktif", "tp1"])),
    recById: async (id) => ok(await sb.from("recommendations").select("*").eq("id", id).maybeSingle()),
    thesesBySymbol: async (s) => ok(await sb.from("theses").select("*").eq("symbol", s)),
    openUserPositions: openUser,
    insertPosition: async (row) => ok(await sb.from("positions").insert(row).select("id").single()).id,
    updatePosition: async (id, patch) => void ok(await sb.from("positions").update(patch).eq("id", id)),
    deletePosition: async (id) => void ok(await sb.from("positions").delete().eq("id", id)),
    decideProposal: async (id, okv) => String(ok(await sb.rpc("decide_proposal", { p_id: id, p_ok: okv }))),
    recentChecks: async (n) => ok(await sb.from("check_history").select("*").order("created_at", { ascending: false }).limit(n)),
    insertRecommendation: async (row) => ok(await sb.from("recommendations").insert(row).select("id").single()).id,
    micinExposure: async () =>
      (await openUser()).filter((p: Row) => p.tier === "MICIN")
        .reduce((a: number, p: Row) => a + p.qty_open * (p.last_price ?? p.entry_price) * (p.fx_at_entry ?? 1), 0),
  };
}

async function dispatchCek(symbol: string, market: string | null, mode = "cek"): Promise<void> {
  const repo = Deno.env.get("GITHUB_REPO"); // "pemilik/nama-repo"
  const token = Deno.env.get("GITHUB_TOKEN");
  if (!repo || !token) throw new Error("GITHUB_REPO/GITHUB_TOKEN belum di-set");
  const r = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/cek.yml/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "User-Agent": "tim-ai-hedge-bot" },
    body: JSON.stringify({ ref: Deno.env.get("GITHUB_REF") ?? "main", inputs: { symbol, market: market ?? "", mode } }),
  });
  if (r.status !== 204) throw new Error(`GitHub dispatch gagal: HTTP ${r.status}`);
}

if (import.meta.main) {
  Deno.serve(async (req) => {
    const { sendTelegram } = await import("../_shared/telegram.ts");
    const { usdIdr } = await import("../_shared/prices.ts");
    const deps: BotDeps = {
      db: await createBotDb(),
      chatId: Deno.env.get("TELEGRAM_CHAT_ID") ?? "",
      send: (chat, text, replyMarkup) => sendTelegram(text, chat, replyMarkup ? { reply_markup: replyMarkup } : {}),
      dispatchCek,
      usdIdr: () => usdIdr(),
      answerCallback: async (callbackId, text) => {
        const token = Deno.env.get("TELEGRAM_BOT_TOKEN");
        await fetch(`https://api.telegram.org/bot${token}/answerCallbackQuery`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ callback_query_id: callbackId, text }),
        });
      },
      clearMarkup: async (chat, messageId) => {
        const token = Deno.env.get("TELEGRAM_BOT_TOKEN");
        await fetch(`https://api.telegram.org/bot${token}/editMessageReplyMarkup`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ chat_id: chat, message_id: messageId, reply_markup: { inline_keyboard: [] } }),
        });
      },
    };
    return handleRequest(req, Deno.env.get("TELEGRAM_WEBHOOK_SECRET"), deps);
  });
}

