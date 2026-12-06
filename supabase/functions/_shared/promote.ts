// Promosi terpadu hasil /cek atau /screen ke tabel `recommendations` (dipakai oleh bot Telegram & Web API).
// Menjaga batas risiko total <= 8% modal dan anti-duplikat aset yang sudah terbuka.
import { MAX_TOTAL_RISK_PCT, MICIN_MAX_EXPOSURE, type Market, openRiskIdr, sizePosition, type Tier } from "./sizing.ts";

// deno-lint-ignore no-explicit-any
type Row = Record<string, any>;

export interface PromoteDb {
  getSetting(key: string): Promise<unknown>;
  openRecs(): Promise<Row[]>;
  openUserPositions(): Promise<Row[]>;
  recentChecks?(limit: number): Promise<Row[]>;
  insertRecommendation?(row: Row): Promise<string>;
  micinExposure?(): Promise<number>;
}

export interface PromoteResult {
  ok: boolean;
  status: number;
  id?: string;
  message: string;
}

const TRAIL_MULT: Record<string, number> = { harian: 1.0, swing: 1.5, investasi: 2.5 };

function computeExpiresAt(style: string, now: Date): string {
  const days = style === "investasi" ? 90 : style === "harian" ? 1 : 14;
  return new Date(now.getTime() + days * 86400_000).toISOString();
}

export async function promoteToRecommendation(
  db: PromoteDb,
  opts: {
    origin: "cek" | "screen";
    symbol: string;
    market: Market;
    usdIdr: () => Promise<number>;
    now?: Date;
  },
): Promise<PromoteResult> {
  if (!db.insertRecommendation) {
    return { ok: false, status: 501, message: "Promosi rekomendasi belum tersedia di adapter database ini." };
  }
  const symbol = opts.symbol.trim().toUpperCase().replace(/\.JK$/i, "");
  const market = opts.market;
  const now = opts.now ?? new Date();

  const openRecs = await db.openRecs();
  if (openRecs.some((r) => r.symbol === symbol && r.market === market)) {
    return { ok: false, status: 409, message: `${symbol} (${market}) sudah punya rekomendasi aktif/menunggu.` };
  }

  let candidate: Row | null = null;
  let resolvedOrigin = opts.origin;

  const findInCheck = async () => {
    if (!db.recentChecks) return null;
    const checks = await db.recentChecks(60);
    return checks.find((c) => c.symbol === symbol && c.market === market && c.levels) ?? null;
  };
  const findInScreen = async () => {
    const snap = (await db.getSetting("screener_snapshot")) as Row | null;
    const list = Array.isArray(snap?.candidates) ? (snap!.candidates as Row[]) : [];
    return list.find((c) => c.symbol === symbol && c.market === market && c.levels) ?? null;
  };

  if (opts.origin === "cek") {
    candidate = await findInCheck();
    if (!candidate) {
      candidate = await findInScreen();
      if (candidate) resolvedOrigin = "screen";
    }
  } else {
    candidate = await findInScreen();
    if (!candidate) {
      candidate = await findInCheck();
      if (candidate) resolvedOrigin = "cek";
    }
  }

  if (!candidate || !candidate.levels) {
    return { ok: false, status: 404, message: `Data level ${symbol} (${market}) belum ditemukan di hasil /cek atau /screen.` };
  }

  const lv = candidate.levels as Row;
  const entryLow = Number(lv.entry_low);
  const entryHigh = Number(lv.entry_high);
  const sl = Number(lv.sl);
  const tp1 = Number(lv.tp1);
  const tp2 = Number(lv.tp2);
  const rr = Number(lv.rr ?? 0);
  const atr = Number(lv.atr ?? 0);

  if (![entryLow, entryHigh, sl, tp1, tp2].every((x) => Number.isFinite(x) && x > 0) || sl >= entryLow || tp2 <= tp1) {
    return { ok: false, status: 400, message: `Level harga ${symbol} tidak valid untuk dijadikan rekomendasi.` };
  }

  const tier = (candidate.tier ?? (market === "CRYPTO" ? "MAJOR" : "L2")) as Tier;
  const style = String(candidate.style ?? (candidate.strategy === "harian" ? "harian" : candidate.strategy === "investasi" ? "investasi" : "swing"));
  const conviction = Math.max(5, Math.min(10, Number(candidate.conviction ?? 7)));
  const quoteCcy = String(candidate.quote_ccy ?? (market === "US" ? "USD" : "IDR")) as "IDR" | "USD";
  const fx = quoteCcy === "USD" ? await opts.usdIdr() : 1;
  const capital = Number(await db.getSetting("capital") ?? 0);

  let riskPct = 0.015;
  if (capital > 0) {
    const entryMid = (entryLow + entryHigh) / 2;
    const sz = sizePosition(capital, market, tier, conviction, entryMid, sl, fx);
    riskPct = sz.risk_pct;
    const openPos = await db.openUserPositions();
    const curRisk = openRiskIdr(openPos as { entry_price?: number; stop_current?: number; qty_open?: number; fx_at_entry?: number }[]);
    const newRisk = Math.max(0, (entryMid - sl) * sz.units * fx);
    if (curRisk + newRisk > MAX_TOTAL_RISK_PCT * capital + 1e-6) {
      return {
        ok: false,
        status: 400,
        message: `Promosi ${symbol} ditolak: total risiko terbuka ke SL akan melewati batas 8% modal.`,
      };
    }
    if (tier === "MICIN" && db.micinExposure) {
      const micin = (await db.micinExposure()) + sz.value;
      if (micin > MICIN_MAX_EXPOSURE * capital + 1e-6) {
        return { ok: false, status: 400, message: `Promosi ${symbol} ditolak: paparan micin melewati batas 10% modal.` };
      }
    }
  }

  const row: Row = {
    market,
    symbol,
    tier,
    style,
    origin: resolvedOrigin,
    venues: Array.isArray(candidate.venues) ? candidate.venues : [market],
    quote_ccy: quoteCcy,
    fx_at_entry: fx,
    entry_low: entryLow,
    entry_high: entryHigh,
    sl,
    tp1,
    tp2,
    rr,
    atr,
    trail_mult: TRAIL_MULT[style] ?? 1.5,
    rule_version: 1,
    conviction,
    risk_pct: riskPct,
    thesis: String(candidate.thesis ?? `Setup ${candidate.strategy ?? style} dari /${resolvedOrigin}.`),
    bull: String(candidate.bull ?? "-"),
    bear: String(candidate.bear ?? "-"),
    sources: Array.isArray(candidate.sources) ? candidate.sources : [`Promosi /${resolvedOrigin}`],
    price_source: String(candidate.price_source ?? resolvedOrigin),
    status: "menunggu",
    status_at: now.toISOString(),
    expires_at: computeExpiresAt(style, now),
    high_since: entryHigh,
    stop_current: sl,
  };

  const id = await db.insertRecommendation(row);
  return {
    ok: true,
    status: 200,
    id,
    message: `${symbol} (${market}) masuk ke Rekomendasi Aktif (status menunggu zona) dan mulai diawasi monitor otomatis.`,
  };
}
