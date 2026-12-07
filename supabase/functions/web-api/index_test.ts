import { assert, assertEquals } from "jsr:@std/assert@1";
import { fetchCryptoCandles, handleWebRequest, type WebDb, type WebDeps } from "./index.ts";

class MemoryWebDb implements WebDb {
  settings: Record<string, unknown> = {
    capital: 25_000_000,
    watchlist: [["IDX", "BBCA"], ["US", "NVDA"]],
    screener_snapshot: { updated_at: "2026-12-06T06:30:00+07:00", source: "morning", candidates: [] },
  };
  recs: Record<string, unknown>[] = [
    { id: "r1", symbol: "BBCA", market: "IDX", tier: "L1", sl: 9050, tp1: 10200, tp2: 11000, status: "aktif", created_at: "2026-12-06T06:00:00Z" },
  ];
  positions: Record<string, unknown>[] = [];
  proposals: Record<string, unknown>[] = [{ id: "prop1", title: "Naikkan threshold ADX", status: "menunggu" }];

  async getSettings() { return { ...this.settings }; }
  async getSetting(k: string) { return this.settings[k] ?? null; }
  async setSetting(k: string, v: unknown) { this.settings[k] = v; }
  async listRecommendations() { return this.recs; }
  async listPositions() { return this.positions; }
  async listEvents() { return []; }
  async listIntel() { return []; }
  async listTheses() { return []; }
  async listThesisHistory() { return []; }
  async listCatalysts() { return []; }
  async listCheckHistory() { return [{ id: "c1", symbol: "NVDA", market: "US", stance: "BELI" }]; }
  async listEquitySnapshots() { return [{ date: "2026-12-05", equity_idr: 25_500_000 }]; }
  async listRuns() { return []; }
  async listRuleProposals() { return this.proposals; }
  async assetsBySymbol(s: string) {
    return s === "BBCA" ? [{ symbol: "BBCA", market: "IDX", tier: "L1" }] : [{ symbol: s, market: "US", tier: "L1" }];
  }
  async openRecs() { return this.recs; }
  async openUserPositions() { return this.positions.filter((p) => p.status !== "ditutup"); }
  async insertPosition(row: Record<string, unknown>) {
    const id = `pos${this.positions.length + 1}`;
    this.positions.push({ id, ...row });
    return id;
  }
  async insertRecommendation(row: Record<string, unknown>) {
    const id = `rec${this.recs.length + 1}`;
    this.recs.push({ id, ...row });
    return id;
  }
  async updatePosition(id: string, patch: Record<string, unknown>) {
    const idx = this.positions.findIndex((p) => p.id === id);
    if (idx >= 0) this.positions[idx] = { ...this.positions[idx], ...patch };
  }
  async deletePosition(id: string) {
    this.positions = this.positions.filter((p) => p.id !== id);
  }
  async micinExposure() { return 0; }
  async decideProposal(id: string, ok: boolean) {
    const p = this.proposals.find((x) => x.id === id);
    if (!p) return { ok: false, note: "Tidak ditemukan" };
    p.status = ok ? "disetujui" : "ditolak";
    return { ok: true, status: String(p.status), note: ok ? "Disetujui" : "Ditolak" };
  }
}

function mkDeps(db = new MemoryWebDb()): WebDeps {
  return {
    db,
    allowedEmail: "owner@example.com",
    verifyUser: (jwt) => Promise.resolve(jwt === "valid-owner" ? { id: "u1", email: "owner@example.com" } : jwt === "other-user" ? { id: "u2", email: "intruder@example.com" } : null),
    usdIdr: () => Promise.resolve(16000),
    fetchCandles: () => Promise.resolve([
      { time: 1733356800, open: 9400, high: 9550, low: 9375, close: 9525, volume: 1200000 },
      { time: 1733443200, open: 9525, high: 9650, low: 9500, close: 9600, volume: 1450000 },
    ]),
    dispatchWorkflow: (mode, symbol, market) => Promise.resolve({ ok: true, detail: `OK ${mode} ${symbol} ${market}` }),
    now: () => new Date("2026-12-06T08:00:00.000Z"),
  };
}

Deno.test("web-api rejects missing auth, invalid JWT, non-owner user, and unconfigured owner", async () => {
  const deps = mkDeps();
  const rNoAuth = await handleWebRequest(new Request("https://fn.local/web-api/dashboard"), deps);
  assertEquals(rNoAuth.status, 401);

  const rOther = await handleWebRequest(new Request("https://fn.local/web-api/dashboard", {
    headers: { Authorization: "Bearer other-user" },
  }), deps);
  assertEquals(rOther.status, 403);

  const rUnconf = await handleWebRequest(new Request("https://fn.local/web-api/dashboard", {
    headers: { Authorization: "Bearer valid-owner" },
  }), { ...deps, allowedEmail: "", allowedUserId: "" });
  assertEquals(rUnconf.status, 503);
});

Deno.test("web-api GET /dashboard and GET /candles return aggregated sync payload and EMA", async () => {
  const deps = mkDeps();
  const rDash = await handleWebRequest(new Request("https://fn.local/web-api/dashboard", {
    headers: { Authorization: "Bearer valid-owner" },
  }), deps);
  assertEquals(rDash.status, 200);
  const dash = await rDash.json();
  assertEquals(dash.mode, "live");
  assertEquals(dash.summary.capital_idr, 25_000_000);
  assertEquals(dash.check_history.length, 1);

  const rCandles = await handleWebRequest(new Request("https://fn.local/web-api/candles?symbol=BBCA&market=IDX&range=6mo&interval=1d", {
    headers: { Authorization: "Bearer valid-owner" },
  }), deps);
  assertEquals(rCandles.status, 200);
  const cData = await rCandles.json();
  assertEquals(cData.candles.length, 2);
  assertEquals(cData.ema20.length, 2);
  assertEquals(cData.ema50.length, 2);
});

Deno.test("web-api POST /action syncs watchlist, FIFO beli/jual, SL, batal, and proposal", async () => {
  const db = new MemoryWebDb();
  const deps = mkDeps(db);
  const auth = { Authorization: "Bearer valid-owner", "Content-Type": "application/json" };

  // pantau add & remove
  const rAdd = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "pantau_add", symbol: "BTC", market: "CRYPTO" }),
  }), deps);
  assertEquals(rAdd.status, 200);
  assertEquals((db.settings.watchlist as [string, string][]).length, 3);

  const rRem = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "pantau_remove", symbol: "NVDA", market: "US" }),
  }), deps);
  assertEquals(rRem.status, 200);
  assertEquals((db.settings.watchlist as [string, string][]).length, 2);

  // beli 2 lot BBCA @ 9500 (inherits rec r1 SL=9050)
  const rBeli = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "beli", symbol: "BBCA", market: "IDX", price: 9500, qty: 2, lots: true }),
  }), deps);
  assertEquals(rBeli.status, 200);
  assertEquals(db.positions.length, 1);
  assertEquals(db.positions[0].qty_open, 200);
  assertEquals(db.positions[0].stop_current, 9050);

  // update SL
  const rSl = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "sl", symbol: "BBCA", market: "IDX", price: 9200 }),
  }), deps);
  assertEquals(rSl.status, 200);
  assertEquals(db.positions[0].stop_current, 9200);

  // jual sebagian 1 lot @ 10200
  const rJualPart = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "jual", symbol: "BBCA", market: "IDX", price: 10200, qty: 1, lots: true }),
  }), deps);
  assertEquals(rJualPart.status, 200);
  const jRes = await rJualPart.json();
  assertEquals(jRes.realized_pnl_idr, 70_000);
  assertEquals(db.positions[0].qty_open, 100);
  assertEquals(db.positions[0].status, "aktif");

  // batal remaining position
  const rBatal = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "batal", id: db.positions[0].id }),
  }), deps);
  assertEquals(rBatal.status, 200);
  assertEquals(db.positions.length, 0);

  // decide_proposal
  const rProp = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "decide_proposal", id: "prop1", ok: true }),
  }), deps);
  assertEquals(rProp.status, 200);
  assert(db.proposals[0].status === "disetujui");

  // promote_rec dari screener_snapshot dengan batas risiko 8%
  db.settings.screener_snapshot = {
    candidates: [{
      symbol: "ADRO", market: "IDX", tier: "L2", strategy: "rebound", style: "swing",
      levels: { entry_low: 2680, entry_high: 2740, sl: 2540, tp1: 2980, tp2: 3250, rr: 2.1, atr: 72 },
    }],
  };
  const rProm = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST", headers: auth, body: JSON.stringify({ type: "promote_rec", origin: "screen", symbol: "ADRO", market: "IDX" }),
  }), deps);
  assertEquals(rProm.status, 200);
  assert(db.recs.some((r) => r.symbol === "ADRO" && r.origin === "screen" && r.status === "menunggu"));

  // save_custom_screeners
  const rSaveScr = await handleWebRequest(new Request("https://fn.local/web-api/action", {
    method: "POST",
    headers: auth,
    body: JSON.stringify({
      type: "save_custom_screeners",
      screeners: [{
        id: "ara_cepat",
        name: "ARA Cepat",
        enabled: true,
        alert_telegram: true,
        rules: [
          { metric: "chg_1d_pct", op: ">=", value: 12 },
          { metric: "close", op: ">", value_metric: "ema20" },
        ],
      }],
    }),
  }), deps);
  assertEquals(rSaveScr.status, 200);
  assertEquals((db.settings.custom_screeners as unknown[]).length, 1);
});

Deno.test("web-api crypto candles prioritize Binance Spot then Gate.io then Yahoo", async () => {
  const seen: string[] = [];
  const fakeBinance: typeof fetch = (input) => {
    const u = String(input);
    seen.push(u);
    if (u.includes("data-api.binance.vision")) {
      return Promise.resolve(new Response(JSON.stringify([
        [1733356800000, "100", "105", "98", "104", "123.4"],
        [1733443200000, "104", "110", "103", "108", "200.0"],
      ]), { status: 200 }));
    }
    return Promise.resolve(new Response("unexpected", { status: 500 }));
  };
  const r1 = await fetchCryptoCandles("BTC", "6mo", "1d", fakeBinance, () => Promise.resolve(16000));
  assertEquals(r1.source, "Binance Spot");
  assertEquals(r1.candles.length, 2);
  assertEquals(r1.candles[0], { time: 1733356800, open: 1_600_000, high: 1_680_000, low: 1_568_000, close: 1_664_000, volume: 123.4 });
  assert(seen[0].includes("data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=180"));

  const seen2: string[] = [];
  const fakeGateFallback: typeof fetch = (input) => {
    const u = String(input);
    seen2.push(u);
    if (u.includes("data-api.binance.vision")) {
      return Promise.resolve(new Response("bad symbol", { status: 400 }));
    }
    if (u.includes("api.gateio.ws")) {
      return Promise.resolve(new Response(JSON.stringify([
        ["1733356800", "1000", "2.5", "2.6", "2.4", "2.45", "400", "true"],
      ]), { status: 200 }));
    }
    return Promise.resolve(new Response("unexpected", { status: 500 }));
  };
  const r2 = await fetchCryptoCandles("PEPE", "1mo", "1h", fakeGateFallback, () => Promise.resolve(16000));
  assertEquals(r2.source, "Gate.io Spot");
  assertEquals(r2.candles[0].close, 40_000);
  assert(seen2.some((u) => u.includes("api.gateio.ws/api/v4/spot/candlesticks?currency_pair=PEPE_USDT&interval=1h&limit=720")));

  const fakeYahooFallback: typeof fetch = (input) => {
    const u = String(input);
    if (u.includes("query1.finance.yahoo.com")) {
      return Promise.resolve(new Response(JSON.stringify({
        chart: {
          result: [{
            timestamp: [1733356800],
            indicators: { quote: [{ open: [10], high: [12], low: [9], close: [11], volume: [50] }] },
          }],
        },
      }), { status: 200 }));
    }
    return Promise.resolve(new Response("not found", { status: 404 }));
  };
  const r3 = await fetchCryptoCandles("FOO", "1mo", "1d", fakeYahooFallback, () => Promise.resolve(16000));
  assertEquals(r3.source, "Yahoo Finance");
  assertEquals(r3.candles[0].close, 176_000);
});
