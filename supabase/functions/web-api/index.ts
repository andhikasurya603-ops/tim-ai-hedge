// Edge Function pendamping Web Dashboard (`web/`).
// Terlindungi fail-closed oleh Supabase Auth JWT + pengecekan pemilik tunggal (WEB_ALLOWED_USER_ID / WEB_ALLOWED_EMAIL).
// Semua tabel Supabase tetap terkunci untuk service_role (lihat 0005_grants.sql).
import { createClient } from "npm:@supabase/supabase-js@2";
import { usdIdr, yahooTicker } from "../_shared/prices.ts";
import { promoteToRecommendation } from "../_shared/promote.ts";
import { MAX_TOTAL_RISK_PCT, type Market, openRiskIdr, type Tier } from "../_shared/sizing.ts";

export interface AuthUser {
  id: string;
  email?: string | null;
}

export interface CandlePoint {
  time: number; // unix seconds (UTC) untuk TradingView lightweight-charts
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface WebDb {
  getSettings(): Promise<Record<string, unknown>>;
  getSetting(key: string): Promise<unknown>;
  setSetting(key: string, value: unknown): Promise<void>;
  listRecommendations(limit: number): Promise<Record<string, unknown>[]>;
  listPositions(limit: number): Promise<Record<string, unknown>[]>;
  listEvents(limit: number): Promise<Record<string, unknown>[]>;
  listIntel(limit: number): Promise<Record<string, unknown>[]>;
  listTheses(limit: number): Promise<Record<string, unknown>[]>;
  listThesisHistory(limit: number): Promise<Record<string, unknown>[]>;
  listCatalysts(limit: number): Promise<Record<string, unknown>[]>;
  listCheckHistory(limit: number): Promise<Record<string, unknown>[]>;
  listEquitySnapshots(limit: number): Promise<Record<string, unknown>[]>;
  listRuns(limit: number): Promise<Record<string, unknown>[]>;
  listRuleProposals(limit: number): Promise<Record<string, unknown>[]>;
  assetsBySymbol(symbol: string): Promise<Record<string, unknown>[]>;
  openRecs(): Promise<Record<string, unknown>[]>;
  openUserPositions(): Promise<Record<string, unknown>[]>;
  insertRecommendation?(row: Record<string, unknown>): Promise<string>;
  insertPosition(row: Record<string, unknown>): Promise<string>;
  updatePosition(id: string, patch: Record<string, unknown>): Promise<void>;
  deletePosition(id: string): Promise<void>;
  micinExposure(): Promise<number>;
  decideProposal(id: string, ok: boolean): Promise<{ ok: boolean; status?: string; note?: string }>;
}

export interface WebDeps {
  db: WebDb;
  verifyUser: (jwt: string) => Promise<AuthUser | null>;
  allowedUserId?: string;
  allowedEmail?: string;
  allowedOrigin?: string;
  fetchCandles?: (symbol: string, market: Market, range: string, interval: string) => Promise<CandlePoint[]>;
  usdIdr?: () => Promise<number>;
  dispatchWorkflow?: (mode: "cek" | "screen" | "hunter", symbol: string, market: Market) => Promise<{ ok: boolean; detail: string }>;
  now?: () => Date;
}

const SYMBOL_RE = /^[A-Z0-9._-]{1,20}$/;
const VALID_MARKETS = new Set<Market>(["IDX", "US", "CRYPTO"]);
const VALID_RANGES = new Set(["5d", "1mo", "3mo", "6mo", "1y"]);
const VALID_INTERVALS = new Set(["15m", "1h", "1d"]);
const VALID_RULE_OPS = new Set([">", ">=", "<", "<=", "=="]);

function resolveCorsOrigin(req: Request, allowed?: string): string {
  const raw = (allowed ?? "").trim();
  if (!raw || raw === "*") return "*";
  const list = raw.split(",").map((s) => s.trim()).filter(Boolean);
  const reqOrigin = (req.headers.get("origin") ?? "").trim();
  if (reqOrigin && list.includes(reqOrigin)) return reqOrigin;
  return list[0] ?? "*";
}

function corsHeaders(origin?: string): Record<string, string> {
  return {
    "Access-Control-Allow-Origin": origin && origin.trim() ? origin.trim() : "*",
    "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Vary": "Origin",
  };
}

function jsonResponse(body: unknown, status = 200, origin?: string): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", ...corsHeaders(origin) },
  });
}

function ccyOf(market: Market): "IDR" | "USD" {
  return market === "US" ? "USD" : "IDR";
}

function computeEmaSeries(candles: CandlePoint[], period: number): { time: number; value: number }[] {
  if (!candles.length) return [];
  const k = 2 / (period + 1);
  let ema = candles[0].close;
  return candles.map((c, idx) => {
    ema = idx === 0 ? c.close : c.close * k + ema * (1 - k);
    return { time: c.time, value: Math.round(ema * 10000) / 10000 };
  });
}

async function fetchYahooCandles(
  symbol: string,
  market: Market,
  range: string,
  interval: string,
  f: typeof fetch = fetch,
  getUsdIdr: () => Promise<number> = () => usdIdr(f),
): Promise<CandlePoint[]> {
  const ticker = market === "CRYPTO" ? `${symbol}-USD` : yahooTicker(symbol, market);
  const url = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?interval=${encodeURIComponent(interval)}&range=${encodeURIComponent(range)}`;
  const res = await f(url, { headers: { "User-Agent": "Mozilla/5.0 Chrome/130" } });
  if (!res.ok) {
    await res.body?.cancel();
    throw new Error(`Yahoo chart HTTP ${res.status}`);
  }
  // deno-lint-ignore no-explicit-any
  const data: any = await res.json();
  const r0 = data?.chart?.result?.[0];
  const ts: number[] | undefined = r0?.timestamp;
  const q0 = r0?.indicators?.quote?.[0];
  if (!ts?.length || !q0) return [];
  let fx = 1;
  if (market === "CRYPTO") {
    try { fx = await getUsdIdr(); } catch { fx = 16200; }
  }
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
    out.push({
      time: t,
      open: o * fx,
      high: h * fx,
      low: l * fx,
      close: c * fx,
      volume: Number.isFinite(v) && v >= 0 ? v : 0,
    });
  }
  out.sort((a, b) => a.time - b.time);
  return out;
}

function cryptoLimit(range: string, interval: string): number {
  const days = range === "5d" ? 5 : range === "1mo" ? 30 : range === "3mo" ? 90 : range === "6mo" ? 180 : 365;
  if (interval === "1d") return days;
  const mult = interval === "15m" ? 96 : 24;
  return Math.min(days * mult, 1000);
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

export async function fetchCryptoCandles(
  symbol: string,
  range: string,
  interval: string,
  f: typeof fetch = fetch,
  getUsdIdr: () => Promise<number> = () => usdIdr(f),
): Promise<{ candles: CandlePoint[]; source: string }> {
  let fx = 16200;
  try {
    const rate = await getUsdIdr();
    if (Number.isFinite(rate) && rate > 5000) fx = rate;
  } catch {
    // pakai fallback kurs wajar jika Yahoo USD/IDR gagal
  }
  const limit = cryptoLimit(range, interval);
  const headers = { "User-Agent": "Mozilla/5.0 Chrome/130" };

  try {
    const url = `https://data-api.binance.vision/api/v3/klines?symbol=${encodeURIComponent(symbol)}USDT&interval=${encodeURIComponent(interval)}&limit=${limit}`;
    const res = await f(url, { headers });
    if (res.ok) {
      // deno-lint-ignore no-explicit-any
      const rows: any = await res.json();
      if (Array.isArray(rows) && rows.length) {
        const candles = normalizeCandles(rows.map((r: unknown[]) => ({
          time: Math.floor(Number(r[0]) / 1000),
          open: Number(r[1]) * fx,
          high: Number(r[2]) * fx,
          low: Number(r[3]) * fx,
          close: Number(r[4]) * fx,
          volume: Number(r[5]) || 0,
        })));
        if (candles.length) return { candles, source: "Binance Spot" };
      }
    } else {
      await res.body?.cancel();
    }
  } catch {
    // lanjut ke Gate.io Spot
  }

  try {
    const url = `https://api.gateio.ws/api/v4/spot/candlesticks?currency_pair=${encodeURIComponent(symbol)}_USDT&interval=${encodeURIComponent(interval)}&limit=${limit}`;
    const res = await f(url, { headers });
    if (res.ok) {
      // deno-lint-ignore no-explicit-any
      const rows: any = await res.json();
      if (Array.isArray(rows) && rows.length) {
        const candles = normalizeCandles(rows.map((r: unknown[]) => ({
          time: Number(r[0]),
          open: Number(r[5]) * fx,
          high: Number(r[3]) * fx,
          low: Number(r[4]) * fx,
          close: Number(r[2]) * fx,
          volume: Number(r[6]) || 0,
        })));
        if (candles.length) return { candles, source: "Gate.io Spot" };
      }
    } else {
      await res.body?.cancel();
    }
  } catch {
    // lanjut ke cadangan Yahoo Finance
  }

  const candles = await fetchYahooCandles(symbol, "CRYPTO", range, interval, f, () => Promise.resolve(fx));
  return { candles, source: "Yahoo Finance" };
}

function summarizePortfolio(
  capitalIdr: number,
  positions: Record<string, unknown>[],
) {
  const open = positions.filter((p) => p.status !== "ditutup");
  const closed = positions.filter((p) => p.status === "ditutup");
  let openExposureIdr = 0;
  let unrealizedPnlIdr = 0;
  let micinExposureIdr = 0;
  for (const p of open) {
    const qty = Number(p.qty_open ?? 0);
    const entry = Number(p.entry_price ?? 0);
    const last = Number(p.last_price ?? entry);
    const fx = Number(p.fx_at_entry ?? 1);
    openExposureIdr += qty * entry * fx;
    unrealizedPnlIdr += qty * (last - entry) * fx;
    if (p.tier === "MICIN") micinExposureIdr += qty * entry * fx;
  }
  const openRisk = openRiskIdr(open as { entry_price?: number; stop_current?: number; qty_open?: number; fx_at_entry?: number }[]);
  const realizedPnlIdr = closed.reduce((acc, p) => acc + Number(p.realized_pnl ?? 0), 0);
  return {
    capital_idr: capitalIdr,
    open_count: open.length,
    closed_count: closed.length,
    open_exposure_idr: Math.round(openExposureIdr),
    open_risk_idr: Math.round(openRisk),
    open_risk_pct: capitalIdr > 0 ? openRisk / capitalIdr : 0,
    max_risk_pct: MAX_TOTAL_RISK_PCT,
    micin_exposure_idr: Math.round(micinExposureIdr),
    unrealized_pnl_idr: Math.round(unrealizedPnlIdr),
    realized_pnl_idr: Math.round(realizedPnlIdr),
  };
}

function extractPathSuffix(urlStr: string): string {
  const pathname = new URL(urlStr).pathname.replace(/\/+$/, "");
  if (pathname.endsWith("/dashboard")) return "/dashboard";
  if (pathname.endsWith("/candles")) return "/candles";
  if (pathname.endsWith("/action")) return "/action";
  if (pathname.endsWith("/health")) return "/health";
  return pathname;
}

async function authorize(req: Request, deps: WebDeps, origin: string): Promise<{ ok: true; user: AuthUser } | { ok: false; res: Response }> {
  const allowedId = (deps.allowedUserId ?? "").trim();
  const allowedEmail = (deps.allowedEmail ?? "").trim().toLowerCase();
  if (!allowedId && !allowedEmail) {
    return { ok: false, res: jsonResponse({ error: "Akses web belum dikonfigurasi oleh pemilik sistem." }, 503, origin) };
  }
  const auth = req.headers.get("authorization") ?? "";
  const m = auth.match(/^Bearer\s+(.+)$/i);
  if (!m) {
    return { ok: false, res: jsonResponse({ error: "Butuh token Supabase Auth." }, 401, origin) };
  }
  const user = await deps.verifyUser(m[1].trim());
  if (!user) {
    return { ok: false, res: jsonResponse({ error: "Sesi tidak valid atau kedaluwarsa." }, 401, origin) };
  }
  const idMatch = allowedId ? user.id === allowedId : false;
  const emailMatch = allowedEmail ? (user.email ?? "").toLowerCase() === allowedEmail : false;
  if (!idMatch && !emailMatch) {
    return { ok: false, res: jsonResponse({ error: "Akun tidak berwenang mengakses dashboard ini." }, 403, origin) };
  }
  return { ok: true, user };
}

export async function handleWebRequest(req: Request, deps: WebDeps): Promise<Response> {
  const origin = resolveCorsOrigin(req, deps.allowedOrigin);
  if (req.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: corsHeaders(origin) });
  }
  const route = extractPathSuffix(req.url);
  if (req.method === "GET" && route === "/health") {
    return jsonResponse({ ok: true, service: "tim-ai-hedge-web-api" }, 200, origin);
  }

  const gate = await authorize(req, deps, origin);
  if (!gate.ok) return gate.res;

  try {
    if (req.method === "GET" && route === "/dashboard") {
      const [
        settings,
        recommendations,
        positions,
        events,
        intel_items,
        theses,
        thesis_history,
        catalysts,
        check_history,
        equity_snapshots,
        runs,
        rule_proposals,
        fxRate,
      ] = await Promise.all([
        deps.db.getSettings(),
        deps.db.listRecommendations(150),
        deps.db.listPositions(120),
        deps.db.listEvents(60),
        deps.db.listIntel(50),
        deps.db.listTheses(40),
        deps.db.listThesisHistory(50),
        deps.db.listCatalysts(40),
        deps.db.listCheckHistory(50),
        deps.db.listEquitySnapshots(120),
        deps.db.listRuns(30),
        deps.db.listRuleProposals(30),
        (deps.usdIdr ? deps.usdIdr() : usdIdr()).catch(() => 16200),
      ]);
      const capital = Number(settings.capital ?? 0);
      const summary = summarizePortfolio(capital, positions);
      return jsonResponse({
        mode: "live",
        generated_at: (deps.now ? deps.now() : new Date()).toISOString(),
        usd_idr: fxRate,
        user: { email: gate.user.email ?? null },
        summary,
        settings,
        recommendations,
        positions,
        events,
        intel_items,
        theses,
        thesis_history,
        catalysts,
        check_history,
        equity_snapshots,
        runs,
        rule_proposals,
      }, 200, origin);
    }

    if (req.method === "GET" && route === "/candles") {
      const u = new URL(req.url);
      const symbol = (u.searchParams.get("symbol") ?? "").trim().toUpperCase().replace(/\.JK$/i, "");
      const market = (u.searchParams.get("market") ?? "IDX").trim().toUpperCase() as Market;
      const range = (u.searchParams.get("range") ?? "6mo").trim();
      const interval = (u.searchParams.get("interval") ?? "1d").trim();
      if (!SYMBOL_RE.test(symbol)) return jsonResponse({ error: "Simbol tidak valid." }, 400, origin);
      if (!VALID_MARKETS.has(market)) return jsonResponse({ error: "Pasar tidak valid." }, 400, origin);
      if (!VALID_RANGES.has(range) || !VALID_INTERVALS.has(interval)) {
        return jsonResponse({ error: "Rentang atau interval candle tidak valid." }, 400, origin);
      }
      let candles: CandlePoint[];
      let source: string | undefined;
      if (deps.fetchCandles) {
        candles = await deps.fetchCandles(symbol, market, range, interval);
      } else if (market === "CRYPTO") {
        const res = await fetchCryptoCandles(symbol, range, interval, fetch, deps.usdIdr ?? (() => usdIdr(fetch)));
        candles = res.candles;
        source = res.source;
      } else {
        candles = await fetchYahooCandles(symbol, market, range, interval, fetch, deps.usdIdr ?? (() => usdIdr(fetch)));
        source = "Yahoo Finance";
      }
      return jsonResponse({
        symbol,
        market,
        range,
        interval,
        ...(source ? { source } : {}),
        candles,
        ema20: computeEmaSeries(candles, 20),
        ema50: computeEmaSeries(candles, 50),
      }, 200, origin);
    }

    if (req.method === "POST" && route === "/action") {
      // deno-lint-ignore no-explicit-any
      const body: any = await req.json().catch(() => null);
      if (!body || typeof body.type !== "string") {
        return jsonResponse({ error: "Payload aksi harus JSON dengan field `type`." }, 400, origin);
      }
      const actionType = body.type;

      if (actionType === "pantau_add" || actionType === "pantau_remove") {
        const symbol = String(body.symbol ?? "").trim().toUpperCase().replace(/\.JK$/i, "");
        const market = String(body.market ?? "IDX").trim().toUpperCase() as Market;
        if (!SYMBOL_RE.test(symbol) || !VALID_MARKETS.has(market)) {
          return jsonResponse({ error: "Simbol atau pasar pantauan tidak valid." }, 400, origin);
        }
        const curRaw = await deps.db.getSetting("watchlist");
        const cur: [string, string][] = Array.isArray(curRaw) ? curRaw : [];
        let next: [string, string][];
        if (actionType === "pantau_add") {
          const exists = cur.some(([m, s]) => m === market && s === symbol);
          next = exists ? cur : [...cur, [market, symbol]];
          await deps.db.setSetting("watchlist", next);
          return jsonResponse({ ok: true, message: `${symbol} (${market}) ditambahkan ke pantauan.`, watchlist: next }, 200, origin);
        } else {
          next = cur.filter(([m, s]) => !(m === market && s === symbol));
          await deps.db.setSetting("watchlist", next);
          return jsonResponse({ ok: true, message: `${symbol} (${market}) dihapus dari pantauan.`, watchlist: next }, 200, origin);
        }
      }

      if (actionType === "beli") {
        const symbol = String(body.symbol ?? "").trim().toUpperCase().replace(/\.JK$/i, "");
        const market = String(body.market ?? "IDX").trim().toUpperCase() as Market;
        const price = Number(body.price);
        const rawQty = Number(body.qty);
        const lots = Boolean(body.lots);
        if (!SYMBOL_RE.test(symbol) || !VALID_MARKETS.has(market) || !Number.isFinite(price) || price <= 0 || !Number.isFinite(rawQty) || rawQty <= 0) {
          return jsonResponse({ error: "Input beli tidak valid (cek simbol, harga > 0, jumlah > 0)." }, 400, origin);
        }
        if (lots && market !== "IDX") {
          return jsonResponse({ error: "Satuan lot hanya berlaku untuk pasar IDX." }, 400, origin);
        }
        const qty = lots ? Math.round(rawQty) * 100 : rawQty;
        if (qty <= 0) return jsonResponse({ error: "Jumlah unit/lot harus lebih dari nol." }, 400, origin);

        const recs = await deps.db.openRecs();
        const rec = recs.find((r) => r.symbol === symbol && r.market === market) ?? null;
        const assetRows = await deps.db.assetsBySymbol(symbol);
        const asset = assetRows.find((a) => a.market === market);
        const tier = (rec?.tier ?? asset?.tier ?? null) as Tier | null;
        const fx = market === "US" ? Number(rec?.fx_at_entry ?? await (deps.usdIdr ?? (() => usdIdr()))()) : 1;
        const slVal = body.sl != null && Number.isFinite(Number(body.sl)) && Number(body.sl) > 0
          ? Number(body.sl)
          : (rec?.sl != null ? Number(rec.sl) : null);
        const tp1Val = body.tp1 != null && Number.isFinite(Number(body.tp1)) && Number(body.tp1) > 0 ? Number(body.tp1) : null;
        const tp2Val = body.tp2 != null && Number.isFinite(Number(body.tp2)) && Number(body.tp2) > 0 ? Number(body.tp2) : null;

        const id = await deps.db.insertPosition({
          source: "user",
          rec_id: rec?.id ?? null,
          symbol,
          market,
          tier,
          qty,
          qty_open: qty,
          entry_price: price,
          quote_ccy: ccyOf(market),
          fx_at_entry: fx,
          status: "aktif",
          stop_current: slVal,
          ...(tp1Val != null ? { tp1_target: tp1Val } : {}),
          ...(tp2Val != null ? { tp2_target: tp2Val } : {}),
          high_since: price,
          tp1_hit: false,
          realized_pnl: 0,
          last_price: price,
          opened_at: (deps.now ? deps.now() : new Date()).toISOString(),
        });
        const warnings: string[] = [];
        const capital = Number(await deps.db.getSetting("capital") ?? 0);
        if (capital > 0) {
          if (tier === "MICIN") {
            const micin = (await deps.db.micinExposure()) + qty * price * fx;
            if (micin > 0.1 * capital) warnings.push("Paparan tier MICIN melebihi batas 10% modal.");
          }
          const risk = openRiskIdr(await deps.db.openUserPositions() as { entry_price?: number; stop_current?: number; qty_open?: number; fx_at_entry?: number }[]);
          if (risk > MAX_TOTAL_RISK_PCT * capital) {
            warnings.push("Total risiko terbuka ke SL melebihi batas 8% modal.");
          }
        }
        return jsonResponse({ ok: true, id, message: `Posisi beli ${symbol} (${market}) tercatat.`, warnings }, 200, origin);
      }

      if (actionType === "jual") {
        const symbol = String(body.symbol ?? "").trim().toUpperCase().replace(/\.JK$/i, "");
        const market = String(body.market ?? "IDX").trim().toUpperCase() as Market;
        const price = Number(body.price);
        const lots = Boolean(body.lots);
        if (!SYMBOL_RE.test(symbol) || !VALID_MARKETS.has(market) || !Number.isFinite(price) || price <= 0) {
          return jsonResponse({ error: "Input jual tidak valid." }, 400, origin);
        }
        const open = (await deps.db.openUserPositions())
          .filter((p) => p.symbol === symbol && p.market === market)
          .sort((a, b) => String(a.opened_at ?? "").localeCompare(String(b.opened_at ?? "")));
        if (!open.length) {
          return jsonResponse({ error: `Tidak ada posisi terbuka ${symbol} (${market}).` }, 404, origin);
        }
        const totalOpen = open.reduce((a, p) => a + Number(p.qty_open ?? 0), 0);
        const reqQty = body.qty == null ? totalOpen : (lots ? Math.round(Number(body.qty)) * 100 : Number(body.qty));
        if (!Number.isFinite(reqQty) || reqQty <= 0) {
          return jsonResponse({ error: "Jumlah jual harus lebih dari nol." }, 400, origin);
        }
        let remaining = Math.min(reqQty, totalOpen);
        let pnl = 0;
        const closedAt = (deps.now ? deps.now() : new Date()).toISOString();
        for (const p of open) {
          if (remaining <= 1e-12) break;
          const take = Math.min(remaining, Number(p.qty_open));
          const fx = Number(p.fx_at_entry ?? 1);
          const piece = take * (price - Number(p.entry_price)) * fx;
          pnl += piece;
          remaining -= take;
          const left = Number(p.qty_open) - take;
          await deps.db.updatePosition(String(p.id), {
            qty_open: left,
            realized_pnl: Number(p.realized_pnl ?? 0) + piece,
            last_price: price,
            exit_price: price,
            ...(left <= 1e-12 ? { status: "ditutup", closed_at: closedAt } : {}),
          });
        }
        return jsonResponse({ ok: true, realized_pnl_idr: Math.round(pnl), message: `Penjualan ${symbol} (${market}) tercatat.` }, 200, origin);
      }

      if (actionType === "sl") {
        const symbol = String(body.symbol ?? "").trim().toUpperCase().replace(/\.JK$/i, "");
        const market = String(body.market ?? "IDX").trim().toUpperCase() as Market;
        const price = Number(body.price);
        if (!SYMBOL_RE.test(symbol) || !VALID_MARKETS.has(market) || !Number.isFinite(price) || price <= 0) {
          return jsonResponse({ error: "Harga SL baru tidak valid." }, 400, origin);
        }
        const open = (await deps.db.openUserPositions()).filter((p) => p.symbol === symbol && p.market === market);
        if (!open.length) return jsonResponse({ error: `Tidak ada posisi terbuka ${symbol} (${market}).` }, 404, origin);
        for (const p of open) {
          await deps.db.updatePosition(String(p.id), {
            stop_current: price,
            ...(p.alert_status === "sl" ? { alert_status: "aktif" } : {}),
          });
        }
        return jsonResponse({ ok: true, message: `SL ${symbol} (${market}) diperbarui.` }, 200, origin);
      }

      if (actionType === "batal") {
        const open = await deps.db.openUserPositions();
        let target = body.id ? open.find((p) => String(p.id) === String(body.id)) : undefined;
        if (!target && body.symbol) {
          const sym = String(body.symbol).trim().toUpperCase().replace(/\.JK$/i, "");
          const mkt = body.market ? String(body.market).trim().toUpperCase() : null;
          target = open
            .filter((p) => p.symbol === sym && (!mkt || p.market === mkt))
            .sort((a, b) => String(b.opened_at ?? "").localeCompare(String(a.opened_at ?? "")))[0];
        }
        if (!target) return jsonResponse({ error: "Posisi terbuka yang dibatalkan tidak ditemukan." }, 404, origin);
        await deps.db.deletePosition(String(target.id));
        return jsonResponse({ ok: true, message: `Posisi ${target.symbol} dihapus.` }, 200, origin);
      }

      if (actionType === "decide_proposal") {
        const id = String(body.id ?? "").trim();
        const ok = Boolean(body.ok);
        if (!id) return jsonResponse({ error: "ID proposal wajib diisi." }, 400, origin);
        const res = await deps.db.decideProposal(id, ok);
        return jsonResponse({ ok: res.ok, status: res.status, message: res.note ?? (ok ? "Usulan disetujui." : "Usulan ditolak.") }, res.ok ? 200 : 400, origin);
      }

      if (actionType === "promote_rec") {
        const originSrc = body.origin === "cek" ? "cek" : "screen";
        const symbol = String(body.symbol ?? "").trim().toUpperCase().replace(/\.JK$/i, "");
        const market = String(body.market ?? "IDX").trim().toUpperCase() as Market;
        if (!SYMBOL_RE.test(symbol) || !VALID_MARKETS.has(market)) {
          return jsonResponse({ error: "Simbol atau pasar promosi tidak valid." }, 400, origin);
        }
        const res = await promoteToRecommendation(
          {
            getSetting: (k) => deps.db.getSetting(k),
            openRecs: () => deps.db.openRecs(),
            openUserPositions: () => deps.db.openUserPositions(),
            recentChecks: (n) => deps.db.listCheckHistory(n),
            insertRecommendation: deps.db.insertRecommendation
              ? (row) => deps.db.insertRecommendation!(row)
              : undefined,
            micinExposure: () => deps.db.micinExposure(),
          },
          {
            origin: originSrc,
            symbol,
            market,
            usdIdr: deps.usdIdr ?? (() => usdIdr()),
            now: deps.now ? deps.now() : new Date(),
          },
        );
        return jsonResponse({ ok: res.ok, id: res.id, message: res.message, ...(res.ok ? {} : { error: res.message }) }, res.status, origin);
      }

      if (actionType === "trigger_cek" || actionType === "trigger_screen") {
        const mode = actionType === "trigger_cek" ? "cek" : "screen";
        const symbol = String(body.symbol ?? (mode === "screen" ? "swing" : "")).trim().toUpperCase().replace(/\.JK$/i, "");
        const market = String(body.market ?? "IDX").trim().toUpperCase() as Market;
        if (!VALID_MARKETS.has(market) || (!symbol && mode === "cek")) {
          return jsonResponse({ error: "Simbol/pasar tidak valid untuk pemicu analisis." }, 400, origin);
        }
        if (!deps.dispatchWorkflow) {
          return jsonResponse({ error: "Pemicu GitHub Actions belum dihubungkan (butuh GITHUB_TOKEN)." }, 501, origin);
        }
        const res = await deps.dispatchWorkflow(mode, symbol, market);
        return jsonResponse({ ok: res.ok, message: res.detail }, res.ok ? 200 : 502, origin);
      }

      if (actionType === "trigger_hunter") {
        if (!deps.dispatchWorkflow) {
          return jsonResponse({ error: "Pemicu GitHub Actions belum dihubungkan (butuh GITHUB_TOKEN)." }, 501, origin);
        }
        const res = await deps.dispatchWorkflow("hunter", "IDX", "IDX");
        return jsonResponse({ ok: res.ok, message: res.detail }, res.ok ? 200 : 502, origin);
      }

      if (actionType === "save_custom_screeners") {
        const rawList = body.screeners;
        if (!Array.isArray(rawList)) {
          return jsonResponse({ error: "Field `screeners` harus berupa array." }, 400, origin);
        }
        const cleaned = [];
        for (const item of rawList.slice(0, 20)) {
          if (!item || typeof item !== "object") {
            return jsonResponse({ error: "Item screener tidak valid." }, 400, origin);
          }
          const id = String(item.id ?? "").trim().slice(0, 48);
          const name = String(item.name ?? "").trim().slice(0, 64);
          if (!id || !name || !Array.isArray(item.rules) || !item.rules.length) {
            return jsonResponse({ error: "Setiap screener wajib punya id, name, dan minimal 1 rule." }, 400, origin);
          }
          const rules = [];
          for (const r of item.rules.slice(0, 15)) {
            const metric = String(r?.metric ?? "").trim();
            const op = String(r?.op ?? "").trim();
            if (!metric || !VALID_RULE_OPS.has(op)) {
              return jsonResponse({ error: `Aturan screener tidak valid: ${metric} ${op}` }, 400, origin);
            }
            const vm = r?.value_metric ? String(r.value_metric).trim() : "";
            if (vm) {
              const scaleRaw = r?.scale != null ? Number(r.scale) : 1;
              if (!Number.isFinite(scaleRaw) || scaleRaw <= 0) {
                return jsonResponse({ error: `Pengali scale untuk ${metric} tidak valid.` }, 400, origin);
              }
              rules.push({ metric, op, value_metric: vm, ...(Math.abs(scaleRaw - 1) > 1e-9 ? { scale: scaleRaw } : {}) });
            } else {
              const val = Number(r?.value);
              if (!Number.isFinite(val)) {
                return jsonResponse({ error: `Nilai angka untuk ${metric} tidak valid.` }, 400, origin);
              }
              rules.push({ metric, op, value: val });
            }
          }
          const sched = item.schedule === "market_open" ? "market_open" : "24h";
          cleaned.push({
            id,
            name,
            enabled: item.enabled !== false,
            alert_telegram: item.alert_telegram !== false,
            schedule: sched,
            rules,
          });
        }
        await deps.db.setSetting("custom_screeners", cleaned);
        return jsonResponse({ ok: true, message: `${cleaned.length} screener kustom tersimpan.` }, 200, origin);
      }

      return jsonResponse({ error: `Tipe aksi tidak dikenal: ${actionType}` }, 400, origin);
    }

    return jsonResponse({ error: "Rute tidak ditemukan." }, 404, origin);
  } catch (e) {
    return jsonResponse({ error: e instanceof Error ? e.message : "Kesalahan internal server" }, 500, origin);
  }
}

function createSupabaseWebDb(url: string, key: string): WebDb {
  const sb = createClient(url, key, { auth: { persistSession: false } });
  const selectRecent = async (table: string, orderCol: string, limit: number, ascending = false) => {
    const { data, error } = await sb.from(table).select("*").order(orderCol, { ascending }).limit(limit);
    if (error) {
      // Tabel opsional (mis. sebelum migrasi 0010 dijalankan) tidak memblokir seluruh dashboard
      if (error.message?.includes("does not exist") || error.code === "42P01") return [];
      throw new Error(`${table}: ${error.message}`);
    }
    return (data ?? []) as Record<string, unknown>[];
  };
  return {
    async getSettings() {
      const { data, error } = await sb.from("settings").select("key,value");
      if (error) throw new Error(error.message);
      const out: Record<string, unknown> = {};
      for (const row of data ?? []) out[row.key] = row.value;
      return out;
    },
    async getSetting(key) {
      const { data, error } = await sb.from("settings").select("value").eq("key", key).maybeSingle();
      if (error) throw new Error(error.message);
      return data?.value ?? null;
    },
    async setSetting(key, value) {
      const { error } = await sb.from("settings").upsert({ key, value, updated_at: new Date().toISOString() }, { onConflict: "key" });
      if (error) throw new Error(error.message);
    },
    listRecommendations: (n) => selectRecent("recommendations", "created_at", n),
    listPositions: (n) => selectRecent("positions", "opened_at", n),
    listEvents: (n) => selectRecent("events", "at", n),
    async listIntel(n) {
      const fetchLimit = Math.min(Math.max(n * 3, n), 180);
      const { data, error } = await sb
        .from("intel_items")
        .select("*")
        .order("fetched_at", { ascending: false })
        .limit(fetchLimit);
      if (error) {
        if (error.message?.includes("does not exist") || error.code === "42P01") return [];
        throw new Error(`intel_items: ${error.message}`);
      }
      const rows = (data ?? []) as Record<string, unknown>[];
      const ids = rows.map((r) => String(r.id ?? "")).filter(Boolean);
      const assetMap = new Map<string, { market: string; symbol: string }[]>();
      if (ids.length) {
        const { data: links, error: linkErr } = await sb
          .from("intel_assets")
          .select("intel_id,market,symbol")
          .in("intel_id", ids);
        if (!linkErr && links) {
          for (const l of links) {
            const key = String(l.intel_id);
            const cur = assetMap.get(key) ?? [];
            cur.push({ market: String(l.market), symbol: String(l.symbol) });
            assetMap.set(key, cur);
          }
        }
      }
      const enriched = rows.map((r) => {
        const assets = assetMap.get(String(r.id ?? "")) ?? [];
        const rawData = (r.data && typeof r.data === "object" ? r.data : null) as Record<string, unknown> | null;
        const ai = (rawData?.ai_analysis && typeof rawData.ai_analysis === "object" ? rawData.ai_analysis : null) as Record<string, unknown> | null;
        const firstAsset = assets[0];
        return {
          ...r,
          market: r.source_market ?? firstAsset?.market ?? "GLOBAL",
          symbol: firstAsset?.symbol ?? null,
          assets,
          sentiment: r.direction ?? "netral",
          ai_analysis: ai,
          published_at: r.published_at ?? r.fetched_at,
        };
      });
      // Kurangi banjir duplikat on-chain per simbol dan singkirkan berita umum non-pasar bila sudah ada berita relevan
      const onchainCount = new Map<string, number>();
      const relevant: typeof enriched = [];
      const fallbackNonMarket: typeof enriched = [];
      for (const item of enriched) {
        const row = item as Record<string, unknown>;
        if (row.kind === "onchain") {
          const k = `${String(row.symbol ?? "")}|${String(row.title ?? "")}`;
          const cnt = onchainCount.get(k) ?? 0;
          if (cnt >= 2) continue;
          onchainCount.set(k, cnt + 1);
        }
        const ai = row.ai_analysis as Record<string, unknown> | null;
        if (ai?.scope === "tidak_berdampak") {
          fallbackNonMarket.push(item);
        } else {
          relevant.push(item);
        }
      }
      return [...relevant, ...fallbackNonMarket].slice(0, n);
    },
    listTheses: (n) => selectRecent("theses", "updated_at", n),
    listThesisHistory: (n) => selectRecent("thesis_history", "at", n),
    listCatalysts: (n) => selectRecent("catalysts", "date", n, true),
    listCheckHistory: (n) => selectRecent("check_history", "created_at", n),
    listEquitySnapshots: (n) => selectRecent("equity_snapshots", "date", n, true),
    listRuns: (n) => selectRecent("runs", "started_at", n),
    listRuleProposals: (n) => selectRecent("rule_proposals", "created_at", n),
    async assetsBySymbol(symbol) {
      const { data, error } = await sb.from("assets").select("*").eq("symbol", symbol);
      if (error) throw new Error(error.message);
      return data ?? [];
    },
    async openRecs() {
      const { data, error } = await sb.from("recommendations").select("*").in("status", ["menunggu", "aktif", "tp1"]);
      if (error) throw new Error(error.message);
      return data ?? [];
    },
    async insertRecommendation(row) {
      const { data, error } = await sb.from("recommendations").insert(row).select("id").single();
      if (error) throw new Error(error.message);
      return String(data.id);
    },
    async openUserPositions() {
      const { data, error } = await sb.from("positions").select("*").eq("source", "user").neq("status", "ditutup");
      if (error) throw new Error(error.message);
      return data ?? [];
    },
    async insertPosition(row) {
      const { data, error } = await sb.from("positions").insert(row).select("id").single();
      if (error) throw new Error(error.message);
      return String(data.id);
    },
    async updatePosition(id, patch) {
      const { error } = await sb.from("positions").update(patch).eq("id", id);
      if (error) throw new Error(error.message);
    },
    async deletePosition(id) {
      const { error } = await sb.from("positions").delete().eq("id", id);
      if (error) throw new Error(error.message);
    },
    async micinExposure() {
      const { data, error } = await sb.from("positions").select("qty_open,entry_price,fx_at_entry")
        .eq("tier", "MICIN").neq("status", "ditutup");
      if (error) throw new Error(error.message);
      return (data ?? []).reduce((a, p) => a + Number(p.qty_open ?? 0) * Number(p.entry_price ?? 0) * Number(p.fx_at_entry ?? 1), 0);
    },
    async decideProposal(id, ok) {
      const { data, error } = await sb.rpc("decide_proposal", { p_id: id, p_ok: ok });
      if (error) return { ok: false, note: error.message };
      const r = Array.isArray(data) ? data[0] : data;
      return { ok: true, status: r?.new_status ?? (ok ? "disetujui" : "ditolak"), note: r?.note };
    },
  };
}

if (import.meta.main) {
  const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  const githubToken = Deno.env.get("GITHUB_TOKEN") ?? "";
  const githubRepo = Deno.env.get("GITHUB_REPO") ?? "";
  const sbAuth = createClient(supabaseUrl, serviceKey, { auth: { persistSession: false } });
  const db = createSupabaseWebDb(supabaseUrl, serviceKey);

  Deno.serve((req) =>
    handleWebRequest(req, {
      db,
      allowedUserId: Deno.env.get("WEB_ALLOWED_USER_ID") ?? "",
      allowedEmail: Deno.env.get("WEB_ALLOWED_EMAIL") ?? "",
      allowedOrigin: Deno.env.get("WEB_ALLOWED_ORIGIN") ?? "*",
      verifyUser: async (jwt) => {
        const { data, error } = await sbAuth.auth.getUser(jwt);
        if (error || !data?.user) return null;
        return { id: data.user.id, email: data.user.email };
      },
      dispatchWorkflow: githubToken && githubRepo
        ? async (mode, symbol, market) => {
          const wf = mode === "hunter" ? "hunter.yml" : "cek.yml";
          const inputs = mode === "hunter" ? { force: "true" } : { mode, symbol, market };
          const r = await fetch(`https://api.github.com/repos/${githubRepo}/actions/workflows/${wf}/dispatches`, {
            method: "POST",
            headers: {
              Authorization: `Bearer ${githubToken}`,
              Accept: "application/vnd.github+json",
              "Content-Type": "application/json",
            },
            body: JSON.stringify({ ref: "main", inputs }),
          });
          await r.body?.cancel();
          const msg = mode === "hunter"
            ? "Pemindaian IDX Hunter dikirim ke antrean (±1–2 menit)."
            : `Perintah /${mode} ${symbol} (${market}) dikirim ke antrean (±1-3 menit).`;
          return r.ok
            ? { ok: true, detail: msg }
            : { ok: false, detail: `Gagal memicu GitHub Actions (HTTP ${r.status}).` };
        }
        : undefined,
    })
  );
}
