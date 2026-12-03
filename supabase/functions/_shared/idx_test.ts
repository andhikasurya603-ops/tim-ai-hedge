import { assertAlmostEquals, assertEquals } from "jsr:@std/assert";
import { arbLimit, DEFAULT_ARB } from "./idx.ts";

const before = new Date("2026-12-03T03:00:00Z"); // aturan sementara 7% masih berlaku
const after = new Date("2027-01-04T03:00:00Z"); // aturan sementara berakhir 31 Des 2026

Deno.test("ARB sementara 7% untuk harga di atas Rp10", () => {
  assertAlmostEquals(arbLimit(9000, "utama", DEFAULT_ARB, before), 8370);
  assertAlmostEquals(arbLimit(150, "pengembangan", DEFAULT_ARB, before), 139.5);
});

Deno.test("ARB normal per rentang harga setelah aturan sementara berakhir", () => {
  assertAlmostEquals(arbLimit(150, "utama", DEFAULT_ARB, after), 97.5); // Rp11–200: 35%
  assertAlmostEquals(arbLimit(1000, "utama", DEFAULT_ARB, after), 750); // >200–5.000: 25%
  assertAlmostEquals(arbLimit(9000, "utama", DEFAULT_ARB, after), 7200); // >5.000: 20%
});

Deno.test("ARB harga Rp1–10 nominal Rp1, papan akselerasi 10%", () => {
  assertEquals(arbLimit(8, "utama", DEFAULT_ARB, before), 7);
  assertAlmostEquals(arbLimit(100, "akselerasi", DEFAULT_ARB, after), 90);
});
