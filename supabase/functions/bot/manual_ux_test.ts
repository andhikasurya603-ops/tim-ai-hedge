import { assert, assertEquals } from "jsr:@std/assert@1";
import { parseCommand } from "./commands.ts";
import { type BotDb, handleUpdate } from "./index.ts";

class FakeDb implements BotDb {
  settings: Record<string, unknown> = { capital: 10_000_000 };
  assets: { symbol: string; market: string; tier: string }[] = [
    { symbol: "BBCA", market: "IDX", tier: "L1" },
    { symbol: "NVDA", market: "US", tier: "L1" },
    { symbol: "BTC", market: "CRYPTO", tier: "MAJOR" },
  ];
  recs: Record<string, unknown>[] = [];
  positions: Record<string, unknown>[] = [];
  theses: Record<string, unknown>[] = [];
  async getSetting(k: string) { return this.settings[k] ?? null; }
  async setSetting(k: string, v: unknown) { this.settings[k] = v; }
  async assetsBySymbol(s: string) { return this.assets.filter((a) => a.symbol === s); }
  // deno-lint-ignore no-explicit-any
  async openRecs(): Promise<any[]> { return this.recs; }
  // deno-lint-ignore no-explicit-any
  async recById(id: string): Promise<any | null> { return this.recs.find((r) => r.id === id) ?? null; }
  // deno-lint-ignore no-explicit-any
  async openUserPositions(): Promise<any[]> { return this.positions.filter((p) => p.status !== "ditutup"); }
  // deno-lint-ignore no-explicit-any
  async insertPosition(row: any) {
    const id = `p${this.positions.length + 1}`;
    this.positions.push({ id, ...row });
    return id;
  }
  // deno-lint-ignore no-explicit-any
  async updatePosition(id: string, patch: any) { Object.assign(this.positions.find((p) => p.id === id)!, patch); }
  async deletePosition(id: string) {
    this.positions = this.positions.filter((p) => p.id !== id);
  }
  async micinExposure() { return 0; }
  // deno-lint-ignore no-explicit-any
  async thesesBySymbol(sym: string): Promise<any[]> { return this.theses.filter((t) => t.symbol === sym); }
}

function mk(db = new FakeDb()) {
  const sent: string[] = [];
  const dispatched: [string, string | null, string | undefined][] = [];
  const answered: [string, string][] = [];
  return {
    db, sent, dispatched, answered,
    deps: {
      db, chatId: "42",
      send: async (_chat: string, text: string) => { sent.push(text); },
      dispatchCek: async (symbol: string, market: string | null, mode?: string) => { dispatched.push([symbol, market, mode]); },
      usdIdr: async () => 16000,
      answerCallback: async (id: string, text: string) => { answered.push([id, text]); },
    },
  };
}

const msg = (text: string) => ({ message: { chat: { id: 42 }, text } });

Deno.test("/beli manual dengan sl dan tp tersimpan dan dipantau", async () => {
  const p = parseCommand("/beli BBCA 9.500 1lot sl 9.100 tp 10.300");
  assertEquals(p, { cmd: "beli", symbol: "BBCA", price: 9500, qty: 1, lots: true, market: null, sl: 9100, tp1: 10300, tp2: null });
  const x = mk();
  await handleUpdate(msg("/beli BBCA 9.500 1lot sl 9.100 tp 10.300"), x.deps);
  assertEquals(x.db.positions[0].stop_current, 9100);
  assertEquals(x.db.positions[0].tp1_target, 10300);
  assert(x.sent[0].includes("SL Rp9.100") && x.sent[0].includes("TP1 Rp10.300"), x.sent[0]);
});

Deno.test("/sl menggeser stop_current posisi terbuka", async () => {
  const x = mk();
  x.db.positions = [{ id: "p1", source: "user", symbol: "BBCA", market: "IDX", qty: 100, qty_open: 100,
    entry_price: 9500, stop_current: 9000, quote_ccy: "IDR", fx_at_entry: 1, status: "aktif" }];
  await handleUpdate(msg("/sl BBCA 9.600"), x.deps);
  assertEquals(x.db.positions[0].stop_current, 9600);
  assert(x.sent[0].includes("Rp9.600"), x.sent[0]);
});

Deno.test("/batal menghapus posisi terakhir yang salah catat", async () => {
  const x = mk();
  x.db.positions = [
    { id: "p1", source: "user", symbol: "BBCA", market: "IDX", qty: 100, qty_open: 100, entry_price: 9500, status: "aktif", opened_at: "2026-12-01T00:00:00Z" },
    { id: "p2", source: "user", symbol: "NVDA", market: "US", qty: 1, qty_open: 1, entry_price: 120, status: "aktif", opened_at: "2026-12-02T00:00:00Z" },
  ];
  await handleUpdate(msg("/batal"), x.deps);
  assertEquals(x.db.positions.map((p) => p.id), ["p1"]);
  assert(x.sent[0].includes("NVDA"), x.sent[0]);
});

Deno.test("/pantau menambah, melihat, dan menghapus watchlist", async () => {
  const x = mk();
  await handleUpdate(msg("/pantau BBCA"), x.deps);
  assertEquals(x.db.settings.watchlist, [["IDX", "BBCA"]]);
  await handleUpdate(msg("/pantau"), x.deps);
  assert(x.sent[1].includes("BBCA"), x.sent[1]);
  await handleUpdate(msg("/pantau hapus BBCA"), x.deps);
  assertEquals(x.db.settings.watchlist, []);
});

Deno.test("tombol inline aksi cepat memicu workflow cek atau berita", async () => {
  const x = mk();
  await handleUpdate({ callback_query: { id: "q1", from: { id: 42 }, message: { chat: { id: 42 }, message_id: 9 }, data: "act:cek:IDX:BBCA" } }, x.deps);
  await handleUpdate({ callback_query: { id: "q2", from: { id: 42 }, message: { chat: { id: 42 }, message_id: 10 }, data: "act:berita:CRYPTO:BTC" } }, x.deps);
  assertEquals(x.dispatched, [["BBCA", "IDX", "cek"], ["BTC", "CRYPTO", "berita"]]);
  assertEquals(x.answered.length, 2);
});

Deno.test("tombol 📄 Lengkap mengirim detail lengkap rekomendasi tersimpan (Rp0)", async () => {
  const x = mk();
  const id = "11111111-2222-3333-4444-555555555555";
  x.db.recs = [{
    id, symbol: "BBCA", market: "IDX", style: "swing", status: "menunggu", conviction: 8,
    quote_ccy: "IDR", entry_low: 9400, entry_high: 9500, tp1: 10000, tp2: 10800, sl: 9000, rr: 2.5,
    risk_pct: 0.02, expires_at: "2026-12-18T09:15:00Z", venues: ["aplikasi sekuritas"],
    thesis: "Laba tumbuh dan akumulasi asing.", bull: "ROE 20%", bear: "Valuasi premium", sources: ["Yahoo Finance"],
  }];
  await handleUpdate({
    callback_query: { id: "q3", from: { id: 42 }, message: { chat: { id: 42 }, message_id: 11 }, data: `rec:${id}` },
  }, x.deps);
  assert(x.sent[0].includes("Detail Lengkap: BBCA"), x.sent[0]);
  assert(x.sent[0].includes("ROE 20%") && x.sent[0].includes("Valuasi premium"), x.sent[0]);
  assert(x.sent[0].includes("Tenggat: 18 Des 2026"), x.sent[0]);
});

Deno.test("tombol 🚀 Rekomendasi mempromosikan kandidat /screen ke recommendations dengan guard", async () => {
  const x = mk();
  const inserted: Record<string, unknown>[] = [];
  x.db.settings.screener_snapshot = {
    candidates: [{
      symbol: "ADRO", market: "IDX", tier: "L2", strategy: "rebound", style: "swing",
      levels: { entry_low: 2680, entry_high: 2740, sl: 2540, tp1: 2980, tp2: 3250, rr: 2.1, atr: 72 },
    }],
  };
  Object.assign(x.db, {
    insertRecommendation: async (row: Record<string, unknown>) => {
      inserted.push(row);
      x.db.recs.push({ id: "rec-new", ...row });
      return "rec-new";
    },
  });
  await handleUpdate({
    callback_query: { id: "q4", from: { id: 42 }, message: { chat: { id: 42 }, message_id: 12 }, data: "prom:screen:IDX:ADRO" },
  }, x.deps);
  assertEquals(inserted.length, 1);
  assertEquals(inserted[0].origin, "screen");
  assertEquals(inserted[0].status, "menunggu");
  assert(x.sent[0].includes("Rekomendasi Aktif"), x.sent[0]);
});
