import { assertEquals } from "jsr:@std/assert@1";
import { type RecState, step } from "./lifecycle.ts";

const T0 = new Date("2026-12-03T03:00:00Z");
const LATER = new Date("2026-12-03T04:00:00Z");
const EXP = new Date("2026-12-10T09:15:00Z");

function rec(over: Partial<RecState> = {}): RecState {
  return {
    status: "menunggu",
    entry_low: 95,
    entry_high: 100,
    sl: 90,
    tp1: 107.5,
    tp2: 125,
    atr: 5,
    trail_mult: 1.5,
    high_since: 100,
    stop_current: 90,
    expires_at: EXP.toISOString(),
    entry_price: null,
    fill_price: null,
    filled_at: null,
    ...over,
  };
}

const active = (over: Partial<RecState> = {}) =>
  rec({ status: "aktif", entry_price: 97.5, fill_price: 97.5, filled_at: T0.toISOString(), ...over });

Deno.test("menunggu → aktif saat low menyentuh zona", () => {
  const r = step(rec(), { open: 103, high: 104, low: 99, close: 101 }, T0);
  assertEquals(r.rec.status, "aktif");
  assertEquals(r.events.map((e) => [e.kind, e.price]), [["aktif", 100]]);
  assertEquals(r.rec.fill_price, 100);
  assertEquals(r.rec.entry_price, 100);
  assertEquals(r.rec.filled_at, T0.toISOString());
});

Deno.test("menunggu: buka di bawah zona → aktif di open", () => {
  const r = step(rec(), { open: 98, high: 99, low: 97, close: 98 }, T0);
  assertEquals(r.events[0].price, 98);
});

Deno.test("menunggu tidak tersentuh tetap menunggu", () => {
  const r = step(rec(), { open: 103, high: 105, low: 101, close: 104 }, T0);
  assertEquals(r.rec.status, "menunggu");
  assertEquals(r.events, []);
});

Deno.test("gap down melewati SL: keluar di open, bukan di SL", () => {
  const r = step(active(), { open: 85, high: 86, low: 80, close: 82 }, LATER);
  assertEquals(r.rec.status, "sl");
  assertEquals(r.events.map((e) => [e.kind, e.price]), [["sl", 85]]);
});

Deno.test("bar menyentuh TP1 dan SL bersamaan → sl", () => {
  const r = step(active(), { open: 97, high: 110, low: 89, close: 100 }, LATER);
  assertEquals(r.rec.status, "sl");
  assertEquals(r.events.map((e) => [e.kind, e.price]), [["sl", 90]]);
});

Deno.test("TP1 lalu SL ke harga modal", () => {
  const r1 = step(active(), { open: 100, high: 108, low: 99, close: 107 }, LATER);
  assertEquals(r1.rec.status, "tp1");
  assertEquals(r1.events.map((e) => [e.kind, e.price]), [["tp1", 107.5]]);
  assertEquals(r1.rec.stop_current >= 97.5, true);
  const r2 = step(r1.rec, { open: 99, high: 99, low: 96, close: 97 }, LATER);
  assertEquals(r2.rec.status, "trailing");
  assertEquals(r2.events.map((e) => [e.kind, e.price]), [["trailing", 97.5]]);
});

Deno.test("tp1 lalu tp2", () => {
  const r1 = step(active(), { open: 100, high: 108, low: 99, close: 107 }, LATER);
  const r2 = step(r1.rec, { open: 110, high: 126, low: 109, close: 124 }, LATER);
  assertEquals(r2.rec.status, "tp2");
  assertEquals(r2.events.map((e) => [e.kind, e.price]), [["tp2", 125]]);
});

Deno.test("trailing naik mengikuti high dan tidak pernah turun", () => {
  let s = step(active(), { open: 100, high: 108, low: 99, close: 107 }, LATER).rec;
  s = step(s, { open: 108, high: 118, low: 108, close: 117 }, LATER).rec;
  assertEquals(s.high_since, 118);
  assertEquals(s.stop_current, 118 - 1.5 * 5);
  const before = s.stop_current;
  s = step(s, { open: 116, high: 116, low: 111, close: 112 }, LATER).rec;
  assertEquals(s.stop_current, before);
  assertEquals(s.status, "tp1");
});

Deno.test("kedaluwarsa tanpa aktif → tidak_terisi", () => {
  const after = new Date(EXP.getTime() + 60_000);
  const r = step(rec(), { open: 99, high: 100, low: 98, close: 99 }, after);
  assertEquals(r.rec.status, "tidak_terisi");
  assertEquals(r.events.map((e) => e.kind), ["tidak_terisi"]);
});

Deno.test("aktif lewat batas waktu → kedaluwarsa di close", () => {
  const after = new Date(EXP.getTime() + 60_000);
  const r = step(active(), { open: 99, high: 130, low: 80, close: 101 }, after);
  assertEquals(r.rec.status, "kedaluwarsa");
  assertEquals(r.events.map((e) => [e.kind, e.price]), [["kedaluwarsa", 101]]);
});

Deno.test("kedaluwarsa tanpa bar (pasar tutup) memakai harga terakhir", () => {
  const after = new Date(EXP.getTime() + 60_000);
  const r = step(active({ last_price: 99 }), null, after);
  assertEquals(r.rec.status, "kedaluwarsa");
  assertEquals(r.events[0].price, 99);
});

Deno.test("status final tidak berubah lagi", () => {
  const r = step(rec({ status: "sl" }), { open: 1, high: 1000, low: 0.5, close: 2 }, LATER);
  assertEquals(r.rec.status, "sl");
  assertEquals(r.events, []);
});

Deno.test("gap di bawah SL pada bar pengisian: aktif dan sl di harga open", () => {
  const { rec: r, events } = step(rec(), { open: 85, high: 86, low: 80, close: 82 }, T0);
  assertEquals(events, [{ kind: "aktif", price: 85 }, { kind: "sl", price: 85 }]);
  assertEquals(r.status, "sl");
});

Deno.test("force_exit delist: aktif ditutup kedaluwarsa di harga terakhir, menunggu jadi tidak terisi", () => {
  const a = step(active({ force_exit_reason: "delist", last_price: 80 }), null, T0);
  assertEquals(a.rec.status, "kedaluwarsa");
  assertEquals(a.events, [{ kind: "kedaluwarsa", price: 80 }]);
  const m = step(rec({ force_exit_reason: "delist", last_price: 99 }), null, T0);
  assertEquals(m.rec.status, "tidak_terisi");
  assertEquals(m.events.map((e) => e.kind), ["tidak_terisi"]);
});

// Paritas dengan hedge/risk/lifecycle.py: fixture yang sama dipakai pytest (tests/test_lifecycle_parity.py).
import cases from "../../../tests/fixtures/lifecycle_cases.json" with { type: "json" };

Deno.test("lifecycle cocok dengan lifecycle_cases.json", () => {
  for (const c of cases) {
    let r = c.rec as RecState;
    const events: [string, number][] = [];
    for (const s of c.steps) {
      const out = step(r, s.bar, new Date(s.now));
      r = out.rec;
      events.push(...out.events.map((e) => [e.kind, e.price] as [string, number]));
    }
    const e = c.expected;
    assertEquals(events, e.events, c.name);
    assertEquals([r.status, r.stop_current, r.high_since, r.entry_price], [e.status, e.stop_current, e.high_since, e.entry_price], c.name);
  }
});
