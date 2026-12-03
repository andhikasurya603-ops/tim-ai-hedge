// Alert darurat pasar (dipanggil monitor tiap menit):
// - BTC turun ≤ settings.market_alert.btc_drop_1h dalam 60 menit → sekali per cooldown_h jam;
// - saham IDX yang direkomendasikan (masih terbuka) atau dipegang user menyentuh batas ARB → sekali per hari per saham.
// Alert suspensi tidak dikirim di sini: sudah dikirim job intel (Fase 2), supaya tidak dobel.
import type { Position, Rec } from "../_shared/db.ts";
import { type ArbRules, arbLimit, type Board, DEFAULT_ARB } from "../_shared/idx.ts";
import type { Bar } from "../_shared/lifecycle.ts";
import { isOpen, type Market, wibDate } from "../_shared/markethours.ts";
import { esc, fmtPrice } from "../_shared/telegram.ts";

export interface IdxDay {
  prevClose: number; // penutupan hari bursa sebelumnya
  low: number; // harga terendah hari ini
}

export interface MarketAlertDeps {
  db: { getSetting(key: string): Promise<unknown>; setSetting(key: string, value: unknown): Promise<void> };
  now: Date;
  send(text: string): Promise<void>;
  fetchBar(symbol: string, market: Market, since: Date): Promise<Bar | null>;
  fetchIdxDay(symbol: string): Promise<IdxDay | null>;
}

interface AlertConfig {
  btc_drop_1h?: number;
  cooldown_h?: number;
  arb?: ArbRules;
  boards?: Record<string, Board>; // papan per saham (default "utama")
}

interface AlertState {
  btc_at?: string;
  arb?: { date: string; symbols: string[] };
}

const OPEN = new Set(["menunggu", "aktif", "tp1"]);
const STATE_KEY = "market_alert_state";
const ARB_EVERY_MIN = 5;

const pct = (x: number) => (Math.abs(x) * 100).toFixed(1).replace(".", ",");

// Fraksi harga BEI: batas ARB dibulatkan ke atas ke fraksi terdekat (harga di bawah batas tidak bisa terjadi).
export function idxTick(price: number): number {
  if (price < 200) return 1;
  if (price < 500) return 2;
  if (price < 2000) return 5;
  if (price < 5000) return 10;
  return 25;
}

export function arbPrice(prevClose: number, board: Board, rules: ArbRules, at: Date): number {
  const raw = arbLimit(prevClose, board, rules, at);
  const t = idxTick(raw);
  return Math.ceil(raw / t - 1e-9) * t;
}

export async function runMarketAlerts(d: MarketAlertDeps, recs: Rec[], positions: Position[]): Promise<string[]> {
  const errors: string[] = [];
  const cfg = ((await d.db.getSetting("market_alert")) ?? {}) as AlertConfig;
  const state = ((await d.db.getSetting(STATE_KEY)) ?? {}) as AlertState;
  let changed = false;

  // ---------- BTC jatuh dalam 1 jam ----------
  try {
    const limit = cfg.btc_drop_1h ?? -0.05;
    const cooldown = (cfg.cooldown_h ?? 6) * 3600_000;
    const last = state.btc_at ? new Date(state.btc_at).getTime() : 0;
    if (d.now.getTime() - last >= cooldown) {
      const bar = await d.fetchBar("BTC", "CRYPTO", new Date(d.now.getTime() - 3600_000));
      if (bar && bar.open > 0) {
        const chg = bar.close / bar.open - 1;
        if (chg <= limit) {
          await d.send(`🚨 BTC turun ${pct(chg)}% dalam 1 jam (${fmtPrice(bar.open, "IDR")} → ${
            fmtPrice(bar.close, "IDR")}). Cek posisi crypto-mu.`);
          state.btc_at = d.now.toISOString();
          changed = true;
        }
      }
    }
  } catch (e) {
    errors.push(`alert BTC: ${(e as Error).message}`);
  }

  // ---------- ARB saham IDX (rekomendasi terbuka atau dipegang) ----------
  if (isOpen("IDX", d.now) && d.now.getUTCMinutes() % ARB_EVERY_MIN === 0) {
    const today = wibDate(d.now);
    const done = new Set(state.arb?.date === today ? state.arb.symbols : []);
    const held = new Set(positions.filter((p) => p.source === "user" && p.market === "IDX" && p.status !== "ditutup")
      .map((p) => p.symbol));
    const recSyms = recs.filter((r) => r.market === "IDX" && OPEN.has(r.status)).map((r) => r.symbol);
    const symbols = [...new Set([...recSyms, ...held])].filter((s) => !done.has(s)).sort();
    for (const sym of symbols) {
      try {
        const day = await d.fetchIdxDay(sym);
        if (!day || !(day.prevClose > 0) || !(day.low > 0)) continue;
        const limit = arbPrice(day.prevClose, cfg.boards?.[sym] ?? "utama", cfg.arb ?? DEFAULT_ARB, d.now);
        if (day.low > limit) continue;
        const own = held.has(sym) ? " · kamu memegang saham ini" : "";
        await d.send(`🚨 <b>${esc(sym)}</b> (Saham Indo) menyentuh batas ARB ${fmtPrice(limit, "IDR")} ` +
          `(−${pct(limit / day.prevClose - 1)}% dari penutupan kemarin ${fmtPrice(day.prevClose, "IDR")})${own}.`);
        done.add(sym);
        state.arb = { date: today, symbols: [...done].sort() };
        changed = true;
      } catch (e) {
        errors.push(`ARB ${sym}: ${(e as Error).message}`);
      }
    }
  }

  if (changed) await d.db.setSetting(STATE_KEY, state);
  return errors;
}
