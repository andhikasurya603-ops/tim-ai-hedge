import { assertEquals } from "jsr:@std/assert@1";
import { sendTelegram } from "./telegram.ts";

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
