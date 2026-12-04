import { assertEquals } from "jsr:@std/assert@1";
import { allowedTarget, handleRelay } from "./index.ts";

const ok = (async () => new Response('{"ResultCount":0}', { status: 200 })) as unknown as typeof fetch;

function req(url: string, secret = "s") {
  return new Request(`https://x.supabase.co/functions/v1/idx-relay?url=${encodeURIComponent(url)}`,
    { headers: { "x-relay-secret": secret } });
}

Deno.test("relai menolak domain di luar daftar putih", async () => {
  const seen: string[] = [];
  const f = (async (u: string) => (seen.push(String(u)), new Response("x"))) as unknown as typeof fetch;
  for (const u of ["https://evil.example.com/a", "https://idx.co.id.evil.com/a", "http://www.idx.co.id/a",
    "https://user@evil.com/a", "file:///etc/passwd"]) {
    assertEquals((await handleRelay(req(u), "s", f)).status, 400, u);
  }
  assertEquals(seen, []);
});

Deno.test("relai butuh header rahasia", async () => {
  assertEquals((await handleRelay(req("https://www.idx.id/primary/x", "salah"), "s", ok)).status, 401);
  assertEquals((await handleRelay(req("https://www.idx.id/primary/x", "s"), "", ok)).status, 401);
});

Deno.test("relai meneruskan ke domain BEI", async () => {
  const seen: string[] = [];
  const f = (async (u: string) => (seen.push(String(u)), new Response('{"a":1}', { status: 200 }))) as unknown as typeof fetch;
  const r = await handleRelay(req("https://www.idx.id/primary/ListedCompany/GetAnnouncement?pageSize=1"), "s", f);
  assertEquals(r.status, 200);
  assertEquals(await r.text(), '{"a":1}');
  assertEquals(seen, ["https://www.idx.id/primary/ListedCompany/GetAnnouncement?pageSize=1"]);
});

Deno.test("relai juga meneruskan ke Tokocrypto (diblokir dari IP AS)", async () => {
  const seen: [string, string | null][] = [];
  const f = (async (u: string, init?: RequestInit) => (
    seen.push([String(u), new Headers(init?.headers).get("Referer")]), new Response("[]", { status: 200 })
  )) as unknown as typeof fetch;
  for (const u of ["https://www.tokocrypto.com/open/v1/common/symbols",
    "https://cloudme-toko.2meta.app/api/v1/klines?symbol=BTCIDR&interval=1d&limit=2"]) {
    assertEquals((await handleRelay(req(u), "s", f)).status, 200, u);
  }
  assertEquals(seen.map((s) => s[0]), ["https://www.tokocrypto.com/open/v1/common/symbols",
    "https://cloudme-toko.2meta.app/api/v1/klines?symbol=BTCIDR&interval=1d&limit=2"]);
  assertEquals(seen.every((s) => s[1]?.startsWith("https://www.tokocrypto.com/")), true); // bukan Referer BEI
  assertEquals((await handleRelay(req("https://tokocrypto.com.evil.com/a"), "s", f)).status, 400);
});

Deno.test("relai meneruskan harga crypto Indodax dan Binance market data", async () => {
  const seen: [string, string | null][] = [];
  const f = (async (u: string, init?: RequestInit) => (
    seen.push([String(u), new Headers(init?.headers).get("Referer")]), new Response("[]", { status: 200 })
  )) as unknown as typeof fetch;
  const urls = ["https://indodax.com/api/pairs",
    "https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1d&limit=2"];
  for (const u of urls) assertEquals((await handleRelay(req(u), "s", f)).status, 200, u);
  assertEquals(seen.map((s) => s[0]), urls);
  assertEquals(seen[0][1]?.startsWith("https://indodax.com/"), true);
  assertEquals(seen[1][1]?.includes("idx.co.id"), false);
  assertEquals((await handleRelay(req("https://api.binance.com/api/v3/time"), "s", f)).status, 400);
});

Deno.test("host prototipe objek tidak lolos daftar izin", () => {
  for (const u of ["https://constructor/x", "https://__proto__/x", "https://hasownproperty/x"]) {
    assertEquals(allowedTarget(u), null, u);
  }
});
