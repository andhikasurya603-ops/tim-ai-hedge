// Vercel Serverless Function publik read-only untuk grafik harga saham (IDX/US) & Crypto real-time.
// Nol rahasia & nol akses database Supabase (hanya mengambil data OHLCV publik pasar).

interface CandlePoint {
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

type Market = "IDX" | "US" | "CRYPTO";

const SYMBOL_RE = /^[A-Z0-9._-]{1,20}$/;
const VALID_RANGES = new Set(["1mo", "3mo", "6mo", "1y"]);
const VALID_INTERVALS = new Set(["1d", "1h"]);
const UA = { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36" };

function pickStr(v: string | string[] | undefined, fallback: string): string {
  if (Array.isArray(v)) return (v[0] ?? fallback).trim();
  return (v ?? fallback).trim();
}

function computeEma(candles: CandlePoint[], period: number): { time: number; value: number }[] {
  if (!candles.length) return [];
  const k = 2 / (period + 1);
  let ema = candles[0].close;
  return candles.map((c, idx) => {
    ema = idx === 0 ? c.close : c.close * k + ema * (1 - k);
    return { time: c.time, value: Math.round(ema * 10000) / 10000 };
  });
}

async function fetchYahooChart(ticker: string, range: string, interval: string): Promise<CandlePoint[]> {
  // Yahoo membatasi 1h hingga sekitar 730 hari; semua range 1mo..1y aman
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?interval=${encodeURIComponent(interval)}&range=${encodeURIComponent(range)}`;
  const res = await fetch(url, { headers: UA });
  if (!res.ok) throw new Error(`Yahoo HTTP ${res.status}`);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const data: any = await res.json();
  const r0 = data?.chart?.result?.[0];
  const ts: number[] | undefined = r0?.timestamp;
  const q0 = r0?.indicators?.quote?.[0];
  if (!ts?.length || !q0) return [];
  const seen = new Set<number>();
  const out: CandlePoint[] = [];
  for (let i = 0; i < ts.length; i++) {
    const t = Number(ts[i]);
    const o = Number(q0.open?.[i]);
    const h = Number(q0.high?.[i]);
    const l = Number(q0.low?.[i]);
    const c = Number(q0.close?.[i]);
    const v = Number(q0.volume?.[i] ?? 0);
    if (!Number.isFinite(t) || ![o, h, l, c].every((x) => Number.isFinite(x) && x > 0)) continue;
    if (seen.has(t)) continue;
    seen.add(t);
    out.push({ time: t, open: o, high: h, low: l, close: c, volume: Number.isFinite(v) && v >= 0 ? v : 0 });
  }
  out.sort((a, b) => a.time - b.time);
  return out;
}

async function fetchUsdIdr(): Promise<number> {
  try {
    const cs = await fetchYahooChart("IDR=X", "5d", "1d");
    const last = cs.length ? cs[cs.length - 1].close : undefined;
    if (last && Number.isFinite(last) && last > 5000) return last;
  } catch {
    // pakai fallback kurs wajar jika Yahoo USD/IDR lambat
  }
  return 16200;
}

function roundIdr(v: number): number {
  return v >= 100 ? Math.round(v) : Number(v.toPrecision(6));
}

function cryptoLimit(range: string, interval: string): number {
  const days = range === "1mo" ? 30 : range === "3mo" ? 90 : range === "6mo" ? 180 : 365;
  if (interval === "1d") return days;
  return Math.min(days * 24, 1000);
}

function normalizeCandles(raw: CandlePoint[]): CandlePoint[] {
  const seen = new Set<number>();
  const out: CandlePoint[] = [];
  for (const c of raw) {
    if (!Number.isFinite(c.time) || ![c.open, c.high, c.low, c.close].every((x) => Number.isFinite(x) && x > 0)) continue;
    if (seen.has(c.time)) continue;
    seen.add(c.time);
    out.push({ ...c, volume: Number.isFinite(c.volume) && c.volume >= 0 ? c.volume : 0 });
  }
  out.sort((a, b) => a.time - b.time);
  return out;
}

async function fetchBinanceCrypto(symbol: string, range: string, interval: string, fx: number): Promise<CandlePoint[]> {
  const limit = cryptoLimit(range, interval);
  const iv = interval === "1h" ? "1h" : "1d";
  const url = `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(symbol)}USDT&interval=${iv}&limit=${limit}`;
  const res = await fetch(url, { headers: UA });
  if (!res.ok) return [];
  const rows: unknown[][] = await res.json();
  if (!Array.isArray(rows)) return [];
  // Binance format: [openTimeMs, open, high, low, close, volume, ...]
  return normalizeCandles(
    rows.map((r) => ({
      time: Math.floor(Number(r[0]) / 1000),
      open: roundIdr(Number(r[1]) * fx),
      high: roundIdr(Number(r[2]) * fx),
      low: roundIdr(Number(r[3]) * fx),
      close: roundIdr(Number(r[4]) * fx),
      volume: Number(r[5]) || 0,
    })),
  );
}

async function fetchGateCrypto(symbol: string, range: string, interval: string, fx: number): Promise<CandlePoint[]> {
  const limit = cryptoLimit(range, interval);
  const iv = interval === "1h" ? "1h" : "1d";
  const url = `https://api.gateio.ws/api/v4/spot/candlesticks?currency_pair=${encodeURIComponent(symbol)}_USDT&interval=${iv}&limit=${limit}`;
  const res = await fetch(url, { headers: UA });
  if (!res.ok) return [];
  const rows: string[][] = await res.json();
  if (!Array.isArray(rows)) return [];
  // Gate format: [t, volume_quote, close, high, low, open, volume_base, closed]
  return normalizeCandles(
    rows.map((r) => ({
      time: Number(r[0]),
      open: roundIdr(Number(r[5]) * fx),
      high: roundIdr(Number(r[3]) * fx),
      low: roundIdr(Number(r[4]) * fx),
      close: roundIdr(Number(r[2]) * fx),
      volume: Number(r[6]) || 0,
    })),
  );
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export default async function handler(req: any, res: any) {
  const symbol = pickStr(req.query?.symbol, "BBCA").toUpperCase().replace(/\.JK$/i, "");
  const market = pickStr(req.query?.market, "IDX").toUpperCase() as Market;
  const range = pickStr(req.query?.range, "6mo");
  const interval = pickStr(req.query?.interval, "1d");

  if (!SYMBOL_RE.test(symbol) || !["IDX", "US", "CRYPTO"].includes(market)) {
    return res.status(400).json({ error: "Simbol atau pasar tidak valid." });
  }
  if (!VALID_RANGES.has(range) || !VALID_INTERVALS.has(interval)) {
    return res.status(400).json({ error: "Rentang atau interval tidak valid." });
  }

  try {
    let candles: CandlePoint[] = [];
    let source = "Yahoo Finance";
    if (market === "CRYPTO") {
      const fx = await fetchUsdIdr();
      try {
        candles = await fetchBinanceCrypto(symbol, range, interval, fx);
        if (candles.length) source = "Binance Spot";
      } catch {
        candles = [];
      }
      if (!candles.length) {
        try {
          candles = await fetchGateCrypto(symbol, range, interval, fx);
          if (candles.length) source = "Gate.io Spot";
        } catch {
          candles = [];
        }
      }
      if (!candles.length) {
        try {
          const usdCandles = await fetchYahooChart(`${symbol}-USD`, range, interval);
          candles = usdCandles.map((c) => ({
            ...c,
            open: roundIdr(c.open * fx),
            high: roundIdr(c.high * fx),
            low: roundIdr(c.low * fx),
            close: roundIdr(c.close * fx),
          }));
          if (candles.length) source = "Yahoo Finance";
        } catch {
          candles = [];
        }
      }
    } else {
      const ticker = market === "IDX" ? `${symbol}.JK` : symbol;
      candles = await fetchYahooChart(ticker, range, interval);
    }

    if (!candles.length) {
      return res.status(404).json({ error: `Data candle untuk ${symbol} (${market}) tidak ditemukan.` });
    }

    res.setHeader("Cache-Control", "s-maxage=60, stale-while-revalidate=300");
    return res.status(200).json({
      symbol,
      market,
      range,
      interval,
      live: true,
      source,
      candles,
      ema20: computeEma(candles, 20),
      ema50: computeEma(candles, 50),
    });
  } catch (e) {
    return res.status(502).json({ error: e instanceof Error ? e.message : "Gagal mengambil data pasar." });
  }
}
