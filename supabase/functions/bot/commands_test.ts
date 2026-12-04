import { assert, assertEquals } from "jsr:@std/assert@1";
import { parseCommand, parseNumber } from "./commands.ts";
import { type BotDb, handleRequest, handleUpdate } from "./index.ts";

Deno.test("parseNumber format Indonesia", () => {
  assertEquals(parseNumber("9.500"), 9500);
  assertEquals(parseNumber("2,5"), 2.5);
  assertEquals(parseNumber("10jt"), 10_000_000);
  assertEquals(parseNumber("10 juta"), 10_000_000);
  assertEquals(parseNumber("1,5m"), 1_500_000_000);
  assertEquals(parseNumber("1,5 miliar"), 1_500_000_000);
  assertEquals(parseNumber("2,5 juta"), 2_500_000);
  assertEquals(parseNumber("0.000123"), 0.000123);
  assertEquals(parseNumber("1.234.567,89"), 1234567.89);
  assertEquals(parseNumber("abc"), null);
  assertEquals(parseNumber(""), null);
});

Deno.test("parseCommand dasar", () => {
  assertEquals(parseCommand("/modal 10jt"), { cmd: "modal", amount: 10_000_000 });
  assertEquals(parseCommand("/beli bbca 9.500 10lot"),
    { cmd: "beli", symbol: "BBCA", price: 9500, qty: 10, lots: true, market: null, sl: null, tp1: null, tp2: null });
  assertEquals(parseCommand("/beli NVDA 120,5 0,25 us"),
    { cmd: "beli", symbol: "NVDA", price: 120.5, qty: 0.25, lots: false, market: "US", sl: null, tp1: null, tp2: null });
  assertEquals(parseCommand("/jual BBCA 9.600"), { cmd: "jual", symbol: "BBCA", price: 9600, qty: null, lots: false, market: null });
  assertEquals(parseCommand("/cek sol crypto"), { cmd: "cek", symbol: "SOL", market: "CRYPTO" });
  assertEquals(parseCommand("/cek@TimAiBot bbca"), { cmd: "cek", symbol: "BBCA", market: null });
  assertEquals(parseCommand("/posisi"), { cmd: "posisi" });
});

Deno.test("/beli tanpa harga → error dengan contoh pemakaian", () => {
  const r = parseCommand("/beli BBCA");
  assert("error" in r);
  assert(r.usage.includes("/beli BBCA 9.500 1lot"));
});

Deno.test("perintah tanpa argumen tidak crash", () => {
  for (const t of ["/modal", "/jual", "/cek", "/beli", "/modal abc", "/apaini", "halo"]) {
    const r = parseCommand(t);
    assert("error" in r || "cmd" in r);
  }
});

class FakeDb implements BotDb {
  settings: Record<string, unknown> = { capital: 10_000_000 };
  assets: { symbol: string; market: string; tier: string }[] = [];
  recs: Record<string, unknown>[] = [];
  positions: Record<string, unknown>[] = [];
  async getSetting(k: string) { return this.settings[k] ?? null; }
  async setSetting(k: string, v: unknown) { this.settings[k] = v; }
  async assetsBySymbol(s: string) { return this.assets.filter((a) => a.symbol === s); }
  // deno-lint-ignore no-explicit-any
  async openRecs(): Promise<any[]> { return this.recs; }
  // deno-lint-ignore no-explicit-any
  async openUserPositions(): Promise<any[]> { return this.positions.filter((p) => p.status !== "ditutup"); }
  // deno-lint-ignore no-explicit-any
  async insertPosition(row: any) { this.positions.push({ id: `p${this.positions.length}`, ...row }); return "p"; }
  // deno-lint-ignore no-explicit-any
  async updatePosition(id: string, patch: any) { Object.assign(this.positions.find((p) => p.id === id)!, patch); }
  async micinExposure() { return 0; }
  theses: Record<string, unknown>[] = [];
  // deno-lint-ignore no-explicit-any
  async thesesBySymbol(sym: string): Promise<any[]> { return this.theses.filter((t) => t.symbol === sym); }
}

function mk(db = new FakeDb()) {
  const sent: string[] = [];
  const dispatched: unknown[] = [];
  return {
    db, sent, dispatched,
    deps: {
      db, chatId: "42",
      send: async (_chat: string, text: string) => { sent.push(text); },
      dispatchCek: async (symbol: string, market: string | null) => { dispatched.push([symbol, market]); },
      usdIdr: async () => 16000,
    },
  };
}

const msg = (text: string, chat = 42) => ({ message: { chat: { id: chat }, text } });

Deno.test("chat asing diabaikan", async () => {
  const x = mk();
  await handleUpdate(msg("/modal 10jt", 999), x.deps);
  assertEquals(x.sent, []);
  assertEquals(x.db.settings.capital, 10_000_000);
});

Deno.test("request tanpa secret ditolak", async () => {
  const x = mk();
  const req = new Request("http://x/bot", { method: "POST", body: JSON.stringify(msg("/posisi")) });
  const res = await handleRequest(req, "rahasia", x.deps);
  assertEquals(res.status, 401);
  const ok = await handleRequest(new Request("http://x/bot", {
    method: "POST", body: JSON.stringify(msg("/posisi")),
    headers: { "X-Telegram-Bot-Api-Secret-Token": "rahasia" },
  }), "rahasia", x.deps);
  assertEquals(ok.status, 200);
});

Deno.test("simbol ambigu meminta pilihan pasar", async () => {
  const x = mk();
  x.db.assets = [{ symbol: "SOL", market: "US", tier: "L3" }, { symbol: "SOL", market: "CRYPTO", tier: "MAJOR" }];
  await handleUpdate(msg("/cek SOL"), x.deps);
  assertEquals(x.dispatched, []);
  assert(x.sent[0].includes("SOL yang mana: saham US atau crypto?"), x.sent[0]);
  await handleUpdate(msg("/cek SOL crypto"), x.deps);
  assertEquals(x.dispatched, [["SOL", "CRYPTO"]]);
  assert(x.sent[1].includes("Tim sedang menganalisis"));
});

Deno.test("/modal menyimpan modal dan membalas porsi rekomendasi terbuka", async () => {
  const x = mk();
  x.db.recs = [{ id: "r", market: "IDX", symbol: "BBCA", tier: "L1", conviction: 8, entry_low: 9400,
    entry_high: 9500, sl: 9000, fx_at_entry: 1, quote_ccy: "IDR", status: "menunggu" }];
  await handleUpdate(msg("/modal 2,5 juta"), x.deps);
  assertEquals(x.db.settings.capital, 2_500_000);
  assert(x.sent[0].includes("Rp2.500.000"));
  assert(x.sent[0].includes("BBCA"));
});

Deno.test("/beli lot disimpan dalam unit dan ikut level rekomendasi", async () => {
  const x = mk();
  x.db.recs = [{ id: "r1", market: "IDX", symbol: "BBCA", tier: "L1", conviction: 8, entry_low: 9400,
    entry_high: 9500, sl: 9000, tp1: 9900, tp2: 10700, fx_at_entry: 1, quote_ccy: "IDR", status: "aktif" }];
  await handleUpdate(msg("/beli bbca 9.500 10lot"), x.deps);
  const p = x.db.positions[0];
  assertEquals(p.qty, 1000);
  assertEquals(p.qty_open, 1000);
  assertEquals(p.rec_id, "r1");
  assertEquals(p.source, "user");
  assert(x.sent[0].includes("10 lot"));
});

Deno.test("/beli tanpa rekomendasi dicatat tanpa alert", async () => {
  const x = mk();
  x.db.assets = [{ symbol: "TLKM", market: "IDX", tier: "L1" }];
  await handleUpdate(msg("/beli TLKM 3.000 1lot"), x.deps);
  assertEquals(x.db.positions[0].rec_id, null);
  assert(x.sent[0].includes("tanpa alert"));
});

Deno.test("/jual menutup posisi dan menghitung PnL", async () => {
  const x = mk();
  x.db.positions = [{ id: "u1", source: "user", symbol: "BBCA", market: "IDX", qty: 100, qty_open: 100,
    entry_price: 9500, fx_at_entry: 1, quote_ccy: "IDR", status: "aktif", realized_pnl: 0 }];
  await handleUpdate(msg("/jual BBCA 9.600"), x.deps);
  assertEquals(x.db.positions[0].status, "ditutup");
  assertEquals(x.db.positions[0].realized_pnl, 10_000);
  assertEquals(x.db.positions[0].exit_price, 9600); // Fase 4: dipakai evaluasi disiplin jurnal
  assert(x.sent[0].includes("Rp10.000"), x.sent[0]);
});

Deno.test("/posisi menampilkan untung/rugi", async () => {
  const x = mk();
  x.db.positions = [{ id: "u1", source: "user", symbol: "BBCA", market: "IDX", qty: 100, qty_open: 100,
    entry_price: 9500, fx_at_entry: 1, quote_ccy: "IDR", status: "aktif", realized_pnl: 0, last_price: 9700 }];
  await handleUpdate(msg("/posisi"), x.deps);
  assert(x.sent[0].includes("BBCA"));
  assert(x.sent[0].includes("Rp20.000"), x.sent[0]);
});

Deno.test("parse /tesis", () => {
  assertEquals(parseCommand("/tesis bbca"), { cmd: "tesis", symbol: "BBCA", market: null });
  assertEquals(parseCommand("/tesis SOL crypto"), { cmd: "tesis", symbol: "SOL", market: "CRYPTO" });
  assert("error" in parseCommand("/tesis"));
});

Deno.test("/tesis tanpa data membalas saran /cek", async () => {
  const x = mk();
  await handleUpdate(msg("/tesis BBCA"), x.deps);
  assertEquals(x.sent.length, 1);
  assert(x.sent[0].includes("Belum ada tesis. Coba /cek BBCA dulu."), x.sent[0]);
});

Deno.test("/tesis menampilkan tesis terbaru", async () => {
  const x = mk();
  x.db.theses = [{
    market: "IDX", symbol: "BBCA", version: 3, updated_at: "2026-12-03T02:00:00Z",
    body: { story: "Bank <besar> stabil", catalysts: ["Dividen interim"], risks: ["NIM turun"],
      sources: ["https://idx.co.id/a"] },
    invalidation: [{ kind: "harga_tutup_di_bawah", description: "Tutup di bawah SL", params: { level_from: "sl" } }],
  }];
  await handleUpdate(msg("/tesis BBCA"), x.deps);
  const t = x.sent[0];
  assert(t.includes("Bank &lt;besar&gt; stabil") && t.includes("versi 3") && t.includes("Dividen interim"), t);
  assert(t.includes("Tutup di bawah SL") && t.includes("idx.co.id/a"), t);
});

Deno.test("/tesis simbol di dua pasar meminta pilihan", async () => {
  const x = mk();
  x.db.theses = [
    { market: "US", symbol: "SOL", version: 1, body: { story: "a" }, invalidation: [], updated_at: "2026-12-01T00:00:00Z" },
    { market: "CRYPTO", symbol: "SOL", version: 1, body: { story: "b" }, invalidation: [], updated_at: "2026-12-01T00:00:00Z" },
  ];
  await handleUpdate(msg("/tesis SOL"), x.deps);
  assert(x.sent[0].includes("yang mana"), x.sent[0]);
  await handleUpdate(msg("/tesis SOL crypto"), x.deps);
  assert(x.sent[1].includes("b") && !x.sent[1].includes("Belum ada"), x.sent[1]);
});

Deno.test("/cek AS tidak memakan simbol AS sebagai kata pasar", () => {
  assertEquals(parseCommand("/cek AS"), { cmd: "cek", symbol: "AS", market: null });
  assertEquals(parseCommand("/cek AS us"), { cmd: "cek", symbol: "AS", market: "US" });
});

Deno.test("/beli lot pecahan untuk IDX ditolak", () => {
  const r = parseCommand("/beli BBCA 9.500 1,5lot");
  assert("error" in r);
  assert(r.error.includes("bilangan bulat"));
});

Deno.test("/jual mendukung argumen pasar dan meminta pilihan saat ambigu", async () => {
  assertEquals(parseCommand("/jual SOL 100 crypto"),
    { cmd: "jual", symbol: "SOL", price: 100, qty: null, lots: false, market: "CRYPTO" });
  const x = mk();
  x.db.positions = [
    { id: "u1", source: "user", symbol: "SOL", market: "US", qty: 2, qty_open: 2,
      entry_price: 5, fx_at_entry: 16000, quote_ccy: "USD", status: "aktif", realized_pnl: 0 },
    { id: "u2", source: "user", symbol: "SOL", market: "CRYPTO", qty: 1, qty_open: 1,
      entry_price: 2_000_000, fx_at_entry: 1, quote_ccy: "IDR", status: "aktif", realized_pnl: 0 },
  ];
  await handleUpdate(msg("/jual SOL 2.500.000"), x.deps);
  assert(x.sent[0].includes("yang mana"), x.sent[0]);
  assertEquals(x.db.positions[0].status, "aktif");
  assertEquals(x.db.positions[1].status, "aktif");
  await handleUpdate(msg("/jual SOL 2.500.000 crypto"), x.deps);
  assertEquals(x.db.positions[0].status, "aktif");
  assertEquals(x.db.positions[1].status, "ditutup");
});

Deno.test("/tesis memakai format tanggal Indonesia", async () => {
  const x = mk();
  x.db.theses = [{
    market: "IDX", symbol: "BBCA", version: 1, updated_at: "2026-12-03T02:00:00Z",
    body: { story: "Stabil" }, invalidation: [],
  }];
  await handleUpdate(msg("/tesis BBCA"), x.deps);
  assert(x.sent[0].includes("3 Des 2026"), x.sent[0]);
  assert(!x.sent[0].includes("2026-12-03"), x.sent[0]);
});
