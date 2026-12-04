import { assert, assertEquals } from "jsr:@std/assert@1";
import { sendTelegram, splitMessage } from "./telegram.ts";

Deno.test("splitMessage tidak memotong tag HTML atau entitas dan menutup tag lintas potongan", () => {
  const link = '<a href="https://example.com/berita-panjang">Judul penting &amp; resmi</a>';
  const text = "A".repeat(40) + link + "B".repeat(30);
  const chunks = splitMessage(text, 55);
  assert(chunks.every((c) => c.length <= 55));
  for (const c of chunks) {
    assertEquals((c.match(/<a /g) ?? []).length, (c.match(/<\/a>/g) ?? []).length);
  }
  const bold = "<b>" + [0, 1, 2, 3, 4].map((i) => `baris ${i} ` + "x".repeat(15)).join("\n") + "</b>";
  const bChunks = splitMessage(bold, 45);
  assert(bChunks.length >= 2);
  for (const c of bChunks) {
    assertEquals((c.match(/<b>/g) ?? []).length, (c.match(/<\/b>/g) ?? []).length, c);
  }
});

Deno.test("sendTelegram mengulang saat 429 sesuai retry_after", async () => {
  Deno.env.set("TELEGRAM_BOT_TOKEN", "t");
  Deno.env.set("TELEGRAM_CHAT_ID", "1");
  const orig = globalThis.fetch;
  let n = 0;
  globalThis.fetch = (async () => {
    n++;
    return n === 1
      ? new Response(JSON.stringify({ ok: false, parameters: { retry_after: 0 } }), { status: 429 })
      : new Response(JSON.stringify({ ok: true }));
  }) as typeof fetch;
  try {
    await sendTelegram("halo");
  } finally {
    globalThis.fetch = orig;
  }
  assertEquals(n, 2);
});
