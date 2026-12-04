import { assertAlmostEquals, assertEquals } from "jsr:@std/assert@1";
import cases from "../../../tests/fixtures/sizing_cases.json" with { type: "json" };
import { applyMicinCap, drawdownScale, openRiskIdr, sizePosition } from "./sizing.ts";

Deno.test("sizePosition cocok dengan semua kasus sizing_cases.json", () => {
  for (const c of cases) {
    const i = c.input;
    const s = sizePosition(i.capital_idr, i.market as "IDX", i.tier as "L1", i.conviction, i.entry, i.sl, i.fx_to_idr);
    const e = c.expected;
    assertAlmostEquals(s.risk_pct, e.risk_pct, 1e-9, c.name);
    assertAlmostEquals(s.units, e.units, Math.max(1e-6, Math.abs(e.units) * 1e-6), c.name);
    assertEquals(s.lots, e.lots, c.name);
    assertAlmostEquals(s.value, e.value, Math.max(1e-6, Math.abs(e.value) * 1e-6), c.name);
    assertEquals(s.flag, e.flag, c.name);
  }
});

Deno.test("applyMicinCap memangkas pilihan kedua", () => {
  const a = { risk_pct: 0.005, units: 1e6, lots: null, value: 700_000, flag: null };
  const out = applyMicinCap([a, { ...a }], ["MICIN", "MICIN"], 10_000_000, 0);
  assertAlmostEquals(out[1].value, 300_000, 1e-6);
  assertEquals(out[1].flag, "dipangkas_batas_micin");
});

Deno.test("openRiskIdr dan drawdownScale", () => {
  assertEquals(drawdownScale(9_500_000, 10_000_000), 1);
  assertEquals(drawdownScale(8_900_000, 10_000_000), 0.5);
  assertAlmostEquals(openRiskIdr([{ entry_price: 1000, stop_current: 900, qty_open: 500, fx_at_entry: 1 }]), 50_000, 1e-6);
});
