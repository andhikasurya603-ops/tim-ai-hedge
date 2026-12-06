import { assert, assertEquals } from "jsr:@std/assert@1";
import type { Bar } from "../_shared/lifecycle.ts";
import type { Db, Position, Rec } from "../_shared/db.ts";
import { runMonitor } from "./index.ts";

const MON_10_WIB = new Date("2026-12-07T03:00:00Z");
const SAT_10_WIB = new Date("2026-12-05T03:00:00Z");

function rec(over: Partial<Rec> = {}): Rec {
  return {
    id: "r1", market: "IDX", symbol: "BBCA", tier: "L1", style: "swing", quote_ccy: "IDR", fx_at_entry: 1,
    entry_low: 9400, entry_high: 9500, sl: 9000, tp1: 9900, tp2: 10700, rr: 3, atr: 200, trail_mult: 1.5,
    conviction: 8, status: "menunggu", expires_at: "2026-12-20T09:15:00Z", high_since: 9500, stop_current: 9000,
    last_checked_at: "2026-12-07T02:59:00Z", created_at: "2026-12-06T23:30:00Z", entry_price: null,
    fill_price: null, filled_at: null, last_price: null, ...over,
  };
}

class FakeDb implements Db {
  recs: Rec[] = [];
  positions: Position[] = [];
  events: Record<string, unknown>[] = [];
  settings: Record<string, unknown> = { sim_capital: 10_000_000 };
  morningOk = true;
  runs: Record<string, string | null> = {}; // job → waktu run ok terakhir (null = pernah jalan, belum pernah ok)
  async openRecs() { return this.recs.filter((r) => ["menunggu", "aktif", "tp1"].includes(r.status)); }
  async openPositions() { return this.positions.filter((p) => p.status !== "ditutup"); }
  async recsByIds(ids: string[]) { return this.recs.filter((r) => ids.includes(r.id)); }
  async updateRec(id: string, patch: Partial<Rec>) {
    const r = this.recs.find((x) => x.id === id)!;
    Object.assign(r, patch);
  }
  async insertPosition(row: Partial<Position>) {
    const id = `p${this.positions.length + 1}`;
    this.positions.push({ id, ...row } as Position);
    return id;
  }
  async updatePosition(id: string, patch: Partial<Position>) {
    Object.assign(this.positions.find((x) => x.id === id)!, patch);
  }
  async insertEvent(row: Record<string, unknown>) { this.events.push(row); }
  async getSetting(key: string) { return this.settings[key] ?? null; }
  async setSetting(key: string, value: unknown) { this.settings[key] = value; }
  async morningOkSince(_since: Date) { return this.morningOk; }
  async lastOkRun(job: string) {
    if (!(job in this.runs)) return { ever: false, lastOk: null };
    const v = this.runs[job];
    return { ever: true, lastOk: v ? new Date(v) : null };
  }
  async simEquity() { return 10_000_000; }
  async micinExposure(_source: string) { return 0; }
}

function deps(db: FakeDb, bars: Record<string, Bar | Error | null>, now: Date) {
  const sent: string[] = [];
  const fetched: string[] = [];
  return {
    sent, fetched,
    d: {
      db, now,
      send: async (t: string) => { sent.push(t); },
      fetchBar: async (symbol: string, market: string) => {
        fetched.push(`${market}:${symbol}`);
        const b = bars[`${market}:${symbol}`];
        if (b instanceof Error) throw b;
        return b ?? null;
      },
    },
  };
}

Deno.test("monitor melewati pasar tutup", async () => {
  const db = new FakeDb();
  db.recs = [rec()];
  const x = deps(db, { "IDX:BBCA": { open: 9500, high: 9500, low: 9400, close: 9450 } }, SAT_10_WIB);
  await runMonitor(x.d);
  assertEquals(x.fetched, []);
  assertEquals(db.recs[0].status, "menunggu");
});

Deno.test("error satu simbol tidak menghentikan simbol lain", async () => {
  const db = new FakeDb();
  db.recs = [rec({ id: "a", symbol: "GOTO" }), rec({ id: "b", symbol: "BBCA" })];
  const x = deps(db, { "IDX:GOTO": new Error("yahoo down"), "IDX:BBCA": { open: 9500, high: 9550, low: 9450, close: 9500 } },
    MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.recs.find((r) => r.id === "b")!.status, "aktif");
  assert(x.sent.some((t) => t.includes("BBCA")));
});

Deno.test("peringatan laporan pagi hilang hanya sekali per hari", async () => {
  const db = new FakeDb();
  db.morningOk = false;
  const at = new Date("2026-12-07T01:05:00Z"); // 08.05 WIB
  const x = deps(db, {}, at);
  await runMonitor(x.d);
  await runMonitor({ ...x.d, now: new Date("2026-12-07T01:06:00Z") });
  assertEquals(x.sent.filter((t) => t.includes("Laporan pagi belum terkirim")).length, 1);
});

Deno.test("sebelum 08.00 WIB tidak ada peringatan laporan pagi", async () => {
  const db = new FakeDb();
  db.morningOk = false;
  const x = deps(db, {}, new Date("2026-12-07T00:30:00Z"));
  await runMonitor(x.d);
  assertEquals(x.sent.length, 0);
});

Deno.test("rekomendasi harian IDX kedaluwarsa walau pasar tutup", async () => {
  const db = new FakeDb();
  db.recs = [rec({ style: "harian", status: "aktif", entry_price: 9500, fill_price: 9500, last_price: 9480,
    expires_at: "2026-12-04T09:15:00Z" })];
  const x = deps(db, {}, SAT_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.recs[0].status, "kedaluwarsa");
  assertEquals(x.fetched, []);
  assert(x.sent.some((t) => t.includes("kedaluwarsa") || t.includes("Kedaluwarsa")));
});

Deno.test("alert rekomendasi dibungkam bila ada posisi user", async () => {
  const db = new FakeDb();
  db.recs = [rec({ status: "aktif", entry_price: 9500, fill_price: 9500 })];
  db.positions = [{
    id: "u1", source: "user", rec_id: "r1", symbol: "BBCA", market: "IDX", tier: "L1", qty: 100, qty_open: 100,
    entry_price: 9450, quote_ccy: "IDR", fx_at_entry: 1, status: "aktif", stop_current: null, high_since: null,
    tp1_hit: false, alert_status: null, realized_pnl: 0, last_price: null, opened_at: "2026-12-07T02:00:00Z",
  } as Position];
  const x = deps(db, { "IDX:BBCA": { open: 9100, high: 9100, low: 8900, close: 8950 } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.recs[0].status, "sl");
  assertEquals(x.sent.length, 1);
  assert(x.sent[0].includes("Posisimu"), x.sent[0]);
  assertEquals(db.positions[0].qty_open, 100);
});

Deno.test("posisi simulasi dibuat saat aktif dan tidak memicu alert", async () => {
  const db = new FakeDb();
  db.recs = [rec()];
  const x = deps(db, { "IDX:BBCA": { open: 9500, high: 9550, low: 9450, close: 9500 } }, MON_10_WIB);
  await runMonitor(x.d);
  const sim = db.positions.filter((p) => p.source === "sim");
  assertEquals(sim.length, 1);
  assertEquals(sim[0].entry_price, 9500);
  assert(sim[0].qty > 0 && sim[0].qty % 100 === 0);
  assertEquals(x.sent.length, 1); // hanya alert rekomendasi
  // bar berikut: SL → posisi sim ditutup tanpa alert tambahan selain rekomendasi
  const x2 = deps(db, { "IDX:BBCA": { open: 8950, high: 8950, low: 8900, close: 8920 } },
    new Date("2026-12-07T03:01:00Z"));
  await runMonitor(x2.d);
  assertEquals(sim[0].status, "ditutup");
  assert(sim[0].realized_pnl < 0);
  assertEquals(x2.sent.length, 1);
});

Deno.test("heartbeat ditulis tiap panggilan", async () => {
  const db = new FakeDb();
  const x = deps(db, {}, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.settings.monitor_heartbeat, MON_10_WIB.toISOString());
  await runMonitor({ ...x.d, now: new Date("2026-12-07T03:01:00Z") });
  assertEquals(db.settings.monitor_heartbeat, "2026-12-07T03:01:00.000Z");
});

Deno.test("kursor memakai waktu candle terakhir, bukan jam sekarang (data tertunda)", async () => {
  const db = new FakeDb();
  db.recs = [rec()];
  const lastT = Date.parse("2026-12-07T02:45:00Z"); // data tertunda 15 menit
  const x = deps(db, { "IDX:BBCA": { open: 9600, high: 9650, low: 9550, close: 9600, last_t: lastT } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.recs[0].last_checked_at, "2026-12-07T02:46:00.000Z");
});

Deno.test("candle terakhir yang belum selesai dibaca ulang berikutnya", async () => {
  const db = new FakeDb();
  db.recs = [rec()];
  const lastT = Date.parse("2026-12-07T02:59:30Z");
  const x = deps(db, { "IDX:BBCA": { open: 9600, high: 9650, low: 9550, close: 9600, last_t: lastT } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.recs[0].last_checked_at, "2026-12-07T02:59:30.000Z");
});

Deno.test("harga gagal diambil dikabarkan ke Telegram, maksimal sekali per jam", async () => {
  const db = new FakeDb();
  db.recs = [rec({ symbol: "GOTO" })];
  const x = deps(db, { "IDX:GOTO": new Error("yahoo down") }, MON_10_WIB);
  await runMonitor(x.d);
  await runMonitor({ ...x.d, now: new Date("2026-12-07T03:30:00Z") });
  const alerts = x.sent.filter((t) => t.includes("gagal diambil"));
  assertEquals(alerts.length, 1);
  assert(alerts[0].includes("GOTO"), alerts[0]);
  await runMonitor({ ...x.d, now: new Date("2026-12-07T04:01:00Z") });
  assertEquals(x.sent.filter((t) => t.includes("gagal diambil")).length, 2);
});

Deno.test("Telegram gagal: posisi simulasi tetap diproses dan job tidak berhenti", async () => {
  const db = new FakeDb();
  db.recs = [rec(), rec({ id: "r2", symbol: "TLKM" })];
  const x = deps(db, {
    "IDX:BBCA": { open: 9500, high: 9550, low: 9450, close: 9500 },
    "IDX:TLKM": { open: 9500, high: 9550, low: 9450, close: 9500 },
  }, MON_10_WIB);
  x.d.send = async () => { throw new Error("HTTP 429"); };
  const res = await runMonitor(x.d);
  assertEquals(db.positions.filter((p) => p.source === "sim").length, 2);
  assertEquals(db.recs.map((r) => r.status), ["aktif", "aktif"]);
  assert(res.errors.some((e) => e.includes("429")));
});

Deno.test("posisi user tetap diawasi setelah rekomendasinya kedaluwarsa", async () => {
  const db = new FakeDb();
  db.recs = [rec({ status: "kedaluwarsa", entry_price: 9500, fill_price: 9500, expires_at: "2026-12-04T09:15:00Z" })];
  db.positions = [{
    id: "u1", source: "user", rec_id: "r1", symbol: "BBCA", market: "IDX", tier: "L1", qty: 100, qty_open: 100,
    entry_price: 9450, quote_ccy: "IDR", fx_at_entry: 1, status: "aktif", stop_current: null, high_since: null,
    tp1_hit: false, alert_status: "aktif", realized_pnl: 0, last_price: null, opened_at: "2026-12-03T02:00:00Z",
  } as Position];
  const x = deps(db, { "IDX:BBCA": { open: 9100, high: 9100, low: 8900, close: 8950 } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.positions[0].alert_status, "sl");
  assert(x.sent.some((t) => t.includes("Posisimu") && t.includes("SL")), x.sent.join("\n"));
});

Deno.test("job intel basi (>2 jam tanpa run ok) → peringatan, dedup 6 jam", async () => {
  const db = new FakeDb();
  db.runs = { intel: "2026-12-07T00:30:00Z" };
  const x = deps(db, {}, MON_10_WIB);
  await runMonitor(x.d);
  await runMonitor({ ...x.d, now: new Date("2026-12-07T03:10:00Z") });
  assertEquals(x.sent.filter((t) => t.includes("intel")).length, 1);
  await runMonitor({ ...x.d, now: new Date("2026-12-07T09:10:00Z") });
  assertEquals(x.sent.filter((t) => t.includes("intel")).length, 2);
});

Deno.test("job intel segar atau belum pernah dipasang → tidak ada peringatan", async () => {
  const db = new FakeDb();
  db.runs = { intel: "2026-12-07T02:40:00Z" };
  const x = deps(db, {}, MON_10_WIB);
  await runMonitor(x.d);
  const db2 = new FakeDb();
  const x2 = deps(db2, {}, MON_10_WIB);
  await runMonitor(x2.d);
  assertEquals([...x.sent, ...x2.sent].filter((t) => t.includes("basi") || t.includes("tidak jalan")).length, 0);
});

Deno.test("evening basi: tidak ada run ok sejak jadwal 00.00 WIB + 1 jam", async () => {
  const db = new FakeDb();
  db.runs = { evening: "2026-12-06T13:05:00Z" }; // malam Minggu jalan; tengah malam (17.00 UTC) tidak
  const x = deps(db, {}, new Date("2026-12-06T18:10:00Z")); // 01.10 WIB
  await runMonitor(x.d);
  assert(x.sent.some((t) => t.includes("evening")), x.sent.join("|"));
  const db2 = new FakeDb();
  db2.runs = { evening: "2026-12-06T17:05:00Z" };
  const x2 = deps(db2, {}, new Date("2026-12-06T18:10:00Z"));
  await runMonitor(x2.d);
  assertEquals(x2.sent.filter((t) => t.includes("evening")).length, 0);
});

Deno.test("weekly basi setelah Minggu 20.00 WIB", async () => {
  const db = new FakeDb();
  db.runs = { weekly: "2026-11-29T12:00:00Z" }; // Minggu lalu
  const x = deps(db, {}, new Date("2026-12-06T13:10:00Z")); // Minggu 20.10 WIB
  await runMonitor(x.d);
  assert(x.sent.some((t) => t.includes("weekly")), x.sent.join("|"));
  const x2 = deps(db, {}, new Date("2026-12-06T12:50:00Z")); // 19.50 WIB: belum waktunya
  const db3 = new FakeDb();
  db3.runs = { weekly: "2026-11-29T12:00:00Z" };
  await runMonitor({ ...x2.d, db: db3 });
  assertEquals(x2.sent.filter((t) => t.includes("weekly")).length, 0);
});

Deno.test("onchain dan listing basi: tidak ada run ok dalam 1 jam → peringatan", async () => {
  const db = new FakeDb();
  db.runs = { onchain: "2026-12-07T01:50:00Z", listing: "2026-12-07T02:45:00Z" };
  const x = deps(db, {}, MON_10_WIB);
  await runMonitor(x.d);
  assert(x.sent.some((t) => t.includes("onchain") && t.includes("basi")), x.sent.join("|"));
  assertEquals(x.sent.filter((t) => t.includes("listing")).length, 0);
});

Deno.test("monitor menjalankan alert darurat pasar bila sumber harian IDX ada", async () => {
  const db = new FakeDb();
  const x = deps(db, { "CRYPTO:BTC": { open: 1_600_000_000, high: 1_600_000_000, low: 1_500_000_000, close: 1_500_000_000 } },
    MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(x.sent.length, 0); // tanpa fetchIdxDay: alert darurat tidak jalan
  await runMonitor({ ...x.d, fetchIdxDay: async () => null });
  assert(x.sent.some((t) => t.startsWith("🚨 BTC turun")), x.sent.join(" | "));
});

Deno.test("delist tidak menutup alert posisi nyata user", async () => {
  const db = new FakeDb();
  db.recs = [rec({ market: "CRYPTO", symbol: "NEWC", quote_ccy: "IDR", status: "aktif", entry_price: 9500,
    fill_price: 9500, force_exit_reason: "delist" } as Partial<Rec>)];
  db.positions = [{
    id: "u1", source: "user", rec_id: "r1", symbol: "NEWC", market: "CRYPTO", tier: "MICIN", qty: 10, qty_open: 10,
    entry_price: 9450, quote_ccy: "IDR", fx_at_entry: 1, status: "aktif", stop_current: null, high_since: null,
    tp1_hit: false, alert_status: null, realized_pnl: 0, last_price: null, opened_at: "2026-12-07T02:00:00Z",
  } as Position];
  const x = deps(db, { "CRYPTO:NEWC": { open: 9500, high: 9520, low: 9480, close: 9500 } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.recs[0].status, "kedaluwarsa"); // rekomendasi ditutup karena delist
  assertEquals(db.positions[0].alert_status, "aktif"); // posisi nyata tetap dipantau SL/TP
  assert(!x.sent.some((t) => t.includes("Posisimu")), x.sent.join(" | "));
});

Deno.test("posisi manual tanpa rekomendasi tetap memperbarui last_price dan alert SL/TP manual", async () => {
  const db = new FakeDb();
  db.positions = [{
    id: "m1", source: "user", rec_id: null, symbol: "TLKM", market: "IDX", tier: "L1", qty: 100, qty_open: 100,
    entry_price: 3000, quote_ccy: "IDR", fx_at_entry: 1, status: "aktif", stop_current: 2850,
    tp1_target: 3300, tp2_target: 3600, high_since: 3000, tp1_hit: false, alert_status: "aktif",
    realized_pnl: 0, last_price: 3000, opened_at: "2026-12-07T02:00:00Z",
  } as Position];
  const x = deps(db, { "IDX:TLKM": { open: 2900, high: 2920, low: 2800, close: 2820 } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.positions[0].last_price, 2820);
  assertEquals(db.positions[0].alert_status, "sl");
  assert(x.sent.some((t) => t.includes("TLKM") && t.includes("SL")), x.sent.join(" | "));
});

Deno.test("posisi manual tanpa SL tetap memperbarui last_price tanpa alert", async () => {
  const db = new FakeDb();
  db.positions = [{
    id: "m2", source: "user", rec_id: null, symbol: "BBCA", market: "IDX", tier: "L1", qty: 100, qty_open: 100,
    entry_price: 9500, quote_ccy: "IDR", fx_at_entry: 1, status: "aktif", stop_current: null,
    high_since: 9500, tp1_hit: false, alert_status: null, realized_pnl: 0, last_price: 9500,
    opened_at: "2026-12-07T02:00:00Z",
  } as Position];
  const x = deps(db, { "IDX:BBCA": { open: 9600, high: 9700, low: 9550, close: 9650 } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.positions[0].last_price, 9650);
  assertEquals(x.sent.length, 0);
});

Deno.test("monitor memicu dispatchExplain pada alert SL dengan cooldown 30 menit", async () => {
  const db = new FakeDb();
  db.recs = [rec({ status: "aktif", entry_price: 9500, fill_price: 9500, sl: 9000, stop_current: 9000 })];
  const explained: [string, string, string][] = [];
  const x = deps(db, { "IDX:BBCA": { open: 9100, high: 9100, low: 8900, close: 8950 } }, MON_10_WIB);
  await runMonitor({
    ...x.d,
    dispatchExplain: async (s, m, k) => { explained.push([s, m, k]); },
  });
  assertEquals(explained, [["BBCA", "IDX", "sl"]]);
  // Panggilan kedua dalam 30 menit tidak mengulang dispatchExplain (cooldown)
  db.recs = [rec({ id: "r2", status: "aktif", entry_price: 9500, fill_price: 9500, sl: 9000, stop_current: 9000 })];
  await runMonitor({
    ...x.d,
    now: new Date(MON_10_WIB.getTime() + 10 * 60_000),
    dispatchExplain: async (s, m, k) => { explained.push([s, m, k]); },
  });
  assertEquals(explained.length, 1);
});

Deno.test("posisi user tetap mendapat alert tenggat saat rekomendasi kedaluwarsa", async () => {
  const db = new FakeDb();
  db.recs = [rec({
    status: "aktif", entry_price: 9500, fill_price: 9500, last_price: 9550,
    expires_at: "2026-12-07T02:30:00Z",
  })];
  db.positions = [{
    id: "u1", source: "user", rec_id: "r1", symbol: "BBCA", market: "IDX", tier: "L1", qty: 100, qty_open: 100,
    entry_price: 9500, quote_ccy: "IDR", fx_at_entry: 1, status: "aktif", stop_current: 9000, high_since: 9600,
    tp1_hit: false, alert_status: "aktif", realized_pnl: 0, last_price: 9550, opened_at: "2026-12-07T02:00:00Z",
  } as Position];
  const x = deps(db, { "IDX:BBCA": { open: 9550, high: 9600, low: 9500, close: 9550 } }, MON_10_WIB);
  await runMonitor(x.d);
  assertEquals(db.recs[0].status, "kedaluwarsa");
  assert(x.sent.some((t) => t.includes("kedaluwarsa") && t.includes("BBCA")), x.sent.join("|"));
});
