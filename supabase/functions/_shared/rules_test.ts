import { assertEquals, assertRejects } from "jsr:@std/assert@1";
import { loadRules, type RulesRow } from "./rules.ts";

const V1 = {
  SL_ATR_MULT: { harian: 1.0, swing: 1.5, investasi: 2.5 },
  MIN_RR: { default: 2.0, MICIN: 3.0 },
};

function fetcher(rows: RulesRow[]) {
  const calls: (number | null)[] = [];
  const fetch = (version: number | null) => {
    calls.push(version);
    const r = version === null ? rows.reduce((a, b) => (b.version > a.version ? b : a)) : rows.find((x) => x.version === version);
    return Promise.resolve(r ?? null);
  };
  return { fetch, calls };
}

Deno.test("loadRules: rekomendasi lama memakai versinya sendiri, tanpa versi = terbaru", async () => {
  const { fetch, calls } = fetcher([
    { version: 1, params: V1 },
    { version: 2, params: { ...V1, SL_ATR_MULT: { ...V1.SL_ATR_MULT, swing: 2.0 } } },
  ]);
  const cache = new Map();
  const own = await loadRules(fetch, 1, cache);
  const latest = await loadRules(fetch, null, cache);
  assertEquals([own.version, own.slAtrMult("swing"), own.minRr("MICIN"), own.minRr("L1")], [1, 1.5, 3, 2]);
  assertEquals([latest.version, latest.slAtrMult("swing")], [2, 2.0]);
  await loadRules(fetch, 1, cache);
  assertEquals(calls, [1, null]); // versi yang sama dibaca sekali
});

Deno.test("loadRules: versi yang tidak ada ditolak", async () => {
  const { fetch } = fetcher([{ version: 1, params: V1 }]);
  await assertRejects(() => loadRules(fetch, 7, new Map()), Error, "versi 7");
});
