// Bar OHLC gabungan candle 1 menit sejak `since`, dalam quote_ccy rekomendasi.
// IDX/US: Yahoo chart interval=1m. Crypto (IDR): Tokocrypto /IDR kalau segar, lalu Gate → KuCoin /USDT × USD/IDR.
import type { Bar } from "./lifecycle.ts";
import type { Market } from "./markethours.ts";

type FetchFn = typeof fetch;
const UA = { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36" };
const TOKO_STALE_MS = 10 * 60_000;
const YAHOO_1M_MAX_MS = 7 * 86400_000 - 10 * 60_000; // Yahoo menolak data 1 menit lebih dari 7 hari

interface Candle {
  t: number; // ms, awal candle
  open: number;
  high: number;
  low: number;
  close: number;
}

export function aggregate(candles: Candle[], since: Date): Bar | null {
  const from = Math.floor(since.getTime() / 60_000) * 60_000;
  const xs = candles.filter((c) => c.t >= from && [c.open, c.high, c.low, c.close].every(Number.isFinite))
    .sort((a, b) => a.t - b.t);
  if (!xs.length) return null;
  return {
    open: xs[0].open,
    high: Math.max(...xs.map((c) => c.high)),
    low: Math.min(...xs.map((c) => c.low)),
    close: xs[xs.length - 1].close,
    last_t: xs[xs.length - 1].t,
  };
}

async function getJson(f: FetchFn, url: string): Promise<unknown> {
  const r = await f(url, { headers: UA });
  if (!r.ok) {
    await r.body?.cancel();
    throw new Error(`HTTP ${r.status} ${new URL(url).host}`);
  }
  return await r.json();
}

// deno-lint-ignore no-explicit-any
async function yahooCandles(f: FetchFn, ticker: string, since: Date, interval = "1m", range?: string): Promise<Candle[]> {
  const q = range
    ? `interval=${interval}&range=${range}`
    : `interval=${interval}&period1=${Math.floor(Math.max(since.getTime() - 60_000, Date.now() - YAHOO_1M_MAX_MS) / 1000)}&period2=${Math.floor(Date.now() / 1000)}`;
  // deno-lint-ignore no-explicit-any
  const j: any = await getJson(f, `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?${q}`);
  const res = j?.chart?.result?.[0];
  if (!res?.timestamp) return [];
  const q0 = res.indicators.quote[0];
  return res.timestamp.map((t: number, i: number) => ({
    t: t * 1000, open: q0.open[i], high: q0.high[i], low: q0.low[i], close: q0.close[i],
  }));
}

let fxCache: { at: number; rate: number } | null = null;

export async function usdIdr(f: FetchFn = fetch): Promise<number> {
  if (fxCache && Date.now() - fxCache.at < 10 * 60_000) return fxCache.rate;
  const cs = await yahooCandles(f, "IDR=X", new Date(), "1d", "5d");
  const last = cs.filter((c) => Number.isFinite(c.close)).at(-1);
  if (!last) throw new Error("kurs USD/IDR tidak tersedia");
  fxCache = { at: Date.now(), rate: last.close };
  return last.close;
}

async function tokoCandles(f: FetchFn, base: string, since: Date): Promise<Candle[] | null> {
  // deno-lint-ignore no-explicit-any
  const rows: any = await getJson(f,
    `https://cloudme-toko.2meta.app/api/v1/klines?symbol=${base}IDR&interval=1m&limit=1000&startTime=${since.getTime() - 60_000}`);
  if (!Array.isArray(rows) || !rows.length) return null;
  const cs = rows.map((r: string[]) => ({ t: Number(r[0]), open: +r[1], high: +r[2], low: +r[3], close: +r[4] }));
  if (Date.now() - cs[cs.length - 1].t > TOKO_STALE_MS) return null;
  return cs;
}

async function gateCandles(f: FetchFn, base: string, since: Date): Promise<Candle[] | null> {
  // Gate maks 1000 titik per permintaan: jendela dibatasi ±16 jam terakhir.
  const from = Math.max(Math.floor(since.getTime() / 1000) - 60, Math.floor(Date.now() / 1000) - 990 * 60);
  // deno-lint-ignore no-explicit-any
  const rows: any = await getJson(f,
    `https://api.gateio.ws/api/v4/spot/candlesticks?currency_pair=${base}_USDT&interval=1m&from=${from}&to=${Math.floor(Date.now() / 1000)}`);
  if (!Array.isArray(rows) || !rows.length) return null;
  // [t, volume_quote, close, high, low, open, volume_base, closed]
  return rows.map((r: string[]) => ({ t: Number(r[0]) * 1000, open: +r[5], high: +r[3], low: +r[4], close: +r[2] }));
}

async function kucoinCandles(f: FetchFn, base: string, since: Date): Promise<Candle[] | null> {
  const from = Math.floor(since.getTime() / 1000) - 60;
  // deno-lint-ignore no-explicit-any
  const j: any = await getJson(f,
    `https://api.kucoin.com/api/v1/market/candles?type=1min&symbol=${base}-USDT&startAt=${from}`);
  const rows = j?.data;
  if (!Array.isArray(rows) || !rows.length) return null;
  // [time, open, close, high, low, volume, turnover]
  return rows.map((r: string[]) => ({ t: Number(r[0]) * 1000, open: +r[1], high: +r[3], low: +r[4], close: +r[2] }));
}

export function yahooTicker(symbol: string, market: Market): string {
  return market === "IDX" ? `${symbol}.JK` : symbol;
}

export async function fetchBar(symbol: string, market: Market, since: Date, f: FetchFn = fetch): Promise<Bar | null> {
  if (market !== "CRYPTO") return aggregate(await yahooCandles(f, yahooTicker(symbol, market), since), since);

  const base = symbol.toUpperCase();
  try {
    const toko = await tokoCandles(f, base, since);
    if (toko) {
      const bar = aggregate(toko, since);
      if (bar) return bar;
    }
  } catch (_e) { /* lanjut ke harga global */ }
  for (const src of [gateCandles, kucoinCandles]) {
    try {
      const cs = await src(f, base, since);
      const bar = cs ? aggregate(cs, since) : null;
      if (!bar) continue;
      const fx = await usdIdr(f);
      return { open: bar.open * fx, high: bar.high * fx, low: bar.low * fx, close: bar.close * fx, last_t: bar.last_t };
    } catch (_e) { /* coba sumber berikutnya */ }
  }
  throw new Error(`harga ${base} tidak tersedia di Tokocrypto/Gate/KuCoin`);
}

// Penutupan kemarin dan harga terendah hari ini untuk saham IDX (alert ARB). Yahoo chart range=1d.
export async function fetchIdxDay(symbol: string, f: FetchFn = fetch): Promise<{ prevClose: number; low: number } | null> {
  // deno-lint-ignore no-explicit-any
  const j: any = await getJson(f, `https://query1.finance.yahoo.com/v8/finance/chart/${
    encodeURIComponent(yahooTicker(symbol, "IDX"))}?interval=1d&range=1d`);
  const m = j?.chart?.result?.[0]?.meta;
  const prevClose = Number(m?.chartPreviousClose);
  const low = Number(m?.regularMarketDayLow);
  return Number.isFinite(prevClose) && Number.isFinite(low) && prevClose > 0 && low > 0 ? { prevClose, low } : null;
}
