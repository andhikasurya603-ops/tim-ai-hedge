import { assertEquals } from "jsr:@std/assert@1";
import { aggregate, fetchBar, fetchIdxDay } from "./prices.ts";

Deno.test("aggregate mengembalikan waktu candle terakhir", () => {
  const t0 = Date.parse("2026-12-07T02:40:00Z");
  const bar = aggregate([
    { t: t0, open: 10, high: 12, low: 9, close: 11 },
    { t: t0 + 60_000, open: 11, high: 13, low: 10, close: 12 },
  ], new Date(t0));
  assertEquals(bar, { open: 10, high: 13, low: 9, close: 12, last_t: t0 + 60_000 });
});

Deno.test("Yahoo 1m: awal jendela dibatasi 7 hari terakhir", async () => {
  const urls: string[] = [];
  const f = (async (u: string) => {
    urls.push(String(u));
    return new Response(JSON.stringify({ chart: { result: [{}] } }));
  }) as unknown as typeof fetch;
  await fetchBar("BBCA", "IDX", new Date(Date.now() - 10 * 86400_000), f);
  const p1 = Number(new URL(urls[0]).searchParams.get("period1"));
  const minAllowed = Math.floor(Date.now() / 1000) - 7 * 86400;
  if (p1 < minAllowed) throw new Error(`period1 ${p1} < ${minAllowed}`);
});

Deno.test("fetchIdxDay membaca penutupan kemarin dan low hari ini", async () => {
  const urls: string[] = [];
  const f = (async (u: string) => {
    urls.push(String(u));
    return new Response(JSON.stringify({ chart: { result: [{ meta: { chartPreviousClose: 6175, regularMarketDayLow: 5925 } }] } }));
  }) as unknown as typeof fetch;
  assertEquals(await fetchIdxDay("BBCA", f), { prevClose: 6175, low: 5925 });
  assertEquals(new URL(urls[0]).pathname.endsWith("/BBCA.JK"), true);
  const empty = (async () => new Response(JSON.stringify({ chart: { result: [{ meta: {} }] } }))) as unknown as typeof fetch;
  assertEquals(await fetchIdxDay("BBCA", empty), null);
});
