import { assert, assertEquals } from "jsr:@std/assert@1";
import { parseCommand } from "./commands.ts";
import { type BotDb, handleUpdate } from "./index.ts";

class Db implements BotDb {
  settings: Record<string, unknown> = {};
  assets: { symbol: string; market: string; tier: string }[] = [];
  async getSetting(k: string) { return this.settings[k] ?? null; }
  async setSetting(k: string, v: unknown) { this.settings[k] = v; }
  async assetsBySymbol(s: string) { return this.assets.filter((a) => a.symbol === s); }
  async openRecs() { return []; }
  async openUserPositions() { return []; }
  async insertPosition() { return "p"; }
  async updatePosition() {}
  async micinExposure() { return 0; }
  async thesesBySymbol() { return []; }
}

// Kamis 3 Des 2026 09.00 WIB = 02.00 UTC (jam sibuk DeepSeek)
const PEAK = new Date("2026-12-03T02:00:00Z");
const OFF = new Date("2026-12-05T02:00:00Z"); // Sabtu

function mk(now = PEAK) {
  const db = new Db();
  const sent: string[] = [];
  const dispatched: unknown[] = [];
  return {
    db, sent, dispatched,
    deps: {
      db, chatId: "42", now: () => now,
      send: async (_c: string, t: string) => { sent.push(t); },
      dispatchCek: async (s: string, m: string | null, mode?: string) => { dispatched.push([s, m, mode ?? "cek"]); },
      usdIdr: async () => 16000,
    },
  };
}
const msg = (text: string) => ({ message: { chat: { id: 42 }, text } });

Deno.test("parse perintah tugas", () => {
  assertEquals(parseCommand("/whale bbca"), { cmd: "tugas", mode: "whale", symbol: "BBCA", market: null });
  assertEquals(parseCommand("/berita sol crypto"), { cmd: "tugas", mode: "berita", symbol: "SOL", market: "CRYPTO" });
  assertEquals(parseCommand("/whitepaper sol"), { cmd: "tugas", mode: "whitepaper", symbol: "SOL", market: "CRYPTO" });
  assertEquals(parseCommand("/bandingkan bbca bbri"),
    { cmd: "tugas", mode: "bandingkan", symbol: "BBCA,BBRI", market: null });
  assertEquals(parseCommand("/bandingkan btc eth crypto"),
    { cmd: "tugas", mode: "bandingkan", symbol: "BTC,ETH", market: "CRYPTO" });
  assertEquals(parseCommand("/biaya"), { cmd: "biaya" });
  for (const t of ["/whale", "/bandingkan bbca", "/bandingkan bbca bbca", "/berita a b"]) {
    assert("error" in parseCommand(t), t);
  }
});

Deno.test("/whale mengirim tugas whale ke workflow", async () => {
  const x = mk();
  x.db.assets = [{ symbol: "BBCA", market: "IDX", tier: "BLUECHIP" }];
  await handleUpdate(msg("/whale BBCA"), x.deps);
  assertEquals(x.dispatched, [["BBCA", "IDX", "whale"]]);
  assert(x.sent[0].includes("BBCA"), x.sent[0]);
});

Deno.test("/bandingkan mengirim dua simbol", async () => {
  const x = mk();
  await handleUpdate(msg("/bandingkan BBCA BBRI"), x.deps);
  assertEquals(x.dispatched, [["BBCA,BBRI", null, "bandingkan"]]);
});

Deno.test("/biaya bulan ini, jam sibuk", async () => {
  const x = mk();
  x.db.settings.deepseek_spend = { bulan: "2026-12", rp: 12345.6, usd: 0.7 };
  await handleUpdate(msg("/biaya"), x.deps);
  const t = x.sent[0];
  assert(t.includes("Rp12.346") && t.includes("Rp75.000") && t.includes("Rp100.000"), t);
  assert(t.includes("jam sibuk"), t);
  assert(t.includes("DeepSeek dipakai lebih dulu"), t);
});

Deno.test("/biaya bulan lalu dihitung nol, batas dari settings, di luar jam sibuk", async () => {
  const x = mk(OFF);
  x.db.settings.deepseek_spend = { bulan: "2026-11", rp: 99999 };
  x.db.settings.deepseek_cap = { target_rp: 50000, maks_rp: 80000 };
  await handleUpdate(msg("/biaya"), x.deps);
  const t = x.sent[0];
  assert(t.includes("Rp0") && t.includes("Rp50.000") && t.includes("Rp80.000"), t);
  assert(t.includes("tarif separuh"), t);
});

Deno.test("/biaya lewat target dan maks", async () => {
  const x = mk();
  x.db.settings.deepseek_spend = { bulan: "2026-12", rp: 80000 };
  await handleUpdate(msg("/biaya"), x.deps);
  assert(x.sent[0].includes("Gemini/Groq"), x.sent[0]);
  x.db.settings.deepseek_spend = { bulan: "2026-12", rp: 100000 };
  await handleUpdate(msg("/biaya"), x.deps);
  assert(x.sent[1].includes("berhenti"), x.sent[1]);
});

Deno.test("/portofolio dan /tanya mengirim tugas ke workflow cek", async () => {
  const x = mk();
  await handleUpdate(msg("/portofolio"), x.deps);
  await handleUpdate(msg("/tanya kenapa BBCA turun minggu ini?"), x.deps);
  await handleUpdate(msg("/rapor"), x.deps);
  assertEquals(x.dispatched, [
    ["ALL", null, "portofolio"],
    ["kenapa BBCA turun minggu ini?", null, "tanya"],
    ["ALL", null, "rapor"],
  ]);
  assert("error" in parseCommand("/tanya"));
});

Deno.test("/menu menampilkan seluruh perintah beserta perkiraan biayanya dan terpakai bulan ini", async () => {
  assertEquals(parseCommand("/menu"), { cmd: "menu" });
  assertEquals(parseCommand("/daftar"), { cmd: "menu" });
  const x = mk(OFF);
  x.db.settings.deepseek_spend = { bulan: "2026-12", rp: 15_000 };
  await handleUpdate(msg("/menu"), x.deps);
  const t = x.sent[0];
  for (const k of ["Gratis (Rp0", "Rp50–170", "Rp150–280", "/cek", "/portofolio", "/tanya", "/pantau", "/sl", "/batal", "Rp15.000", "Rp75.000", "tarif separuh"]) {
    assert(t.includes(k), `kurang ${k}: ${t}`);
  }
});

Deno.test("/screen parse, menu tombol, dan dispatch workflow", async () => {
  assertEquals(parseCommand("/screen"), { cmd: "screen_menu" });
  assertEquals(parseCommand("/screener"), { cmd: "screen_menu" });
  assertEquals(parseCommand("/screen idx pullback"), { cmd: "tugas", mode: "screen", symbol: "pullback", market: "IDX" });
  assertEquals(parseCommand("/screen pullback idx"), { cmd: "tugas", mode: "screen", symbol: "pullback", market: "IDX" });
  assertEquals(parseCommand("/screen crypto harian"), { cmd: "tugas", mode: "screen", symbol: "harian", market: "CRYPTO" });
  assertEquals(parseCommand("/screen us"), { cmd: "tugas", mode: "screen", symbol: "swing", market: "US" });
  assertEquals(parseCommand("/screen investasi"), { cmd: "tugas", mode: "screen", symbol: "investasi", market: "IDX" });
  assertEquals(parseCommand("/screen crypto micin"), { cmd: "tugas", mode: "screen", symbol: "micin", market: "CRYPTO" });

  const x = mk();
  await handleUpdate(msg("/screen idx pullback"), x.deps);
  assertEquals(x.dispatched, [["pullback", "IDX", "screen"]]);

  await handleUpdate({
    callback_query: { id: "cb1", from: { id: 42 }, message: { chat: { id: 42 }, message_id: 10 }, data: "scr:CRYPTO:harian" },
  }, x.deps);
  assertEquals(x.dispatched[1], ["harian", "CRYPTO", "screen"]);
});
