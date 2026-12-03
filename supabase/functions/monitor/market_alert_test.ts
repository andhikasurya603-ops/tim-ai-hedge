import { assert, assertEquals } from "jsr:@std/assert@1";
import type { Bar } from "../_shared/lifecycle.ts";
import type { Position, Rec } from "../_shared/db.ts";
import { type IdxDay, runMarketAlerts } from "./market_alert.ts";

const MON_10_WIB = new Date("2026-12-07T03:00:00Z");

class Settings {
  settings: Record<string, unknown> = {};
  async getSetting(key: string) { return this.settings[key] ?? null; }
  async setSetting(key: string, value: unknown) { this.settings[key] = value; }
}

function deps(st: Settings, now: Date, btc: Bar | null, days: Record<string, IdxDay> = {}) {
  const sent: string[] = [];
  const asked: string[] = [];
  return {
    sent, asked,
    d: {
      db: st, now,
      send: async (t: string) => { sent.push(t); },
      fetchBar: async (symbol: string, market: string, _since: Date) => {
        asked.push(`${market}:${symbol}`);
        return market === "CRYPTO" && symbol === "BTC" ? btc : null;
      },
      fetchIdxDay: async (symbol: string) => {
        asked.push(`IDXDAY:${symbol}`);
        return days[symbol] ?? null;
      },
    },
  };
}

const rec = (symbol: string, status: Rec["status"], market: Rec["market"] = "IDX") =>
  ({ id: symbol, symbol, market, status } as Rec);
const pos = (symbol: string, source: "user" | "sim" = "user") =>
  ({ id: `p${symbol}`, symbol, market: "IDX", source, status: "aktif" } as Position);

Deno.test("btc drop alert respects cooldown", async () => {
  const st = new Settings();
  const drop: Bar = { open: 1_600_000_000, high: 1_600_000_000, low: 1_500_000_000, close: 1_510_000_000 };
  const x = deps(st, MON_10_WIB, drop);
  await runMarketAlerts(x.d, [], []);
  assertEquals(x.sent.length, 1);
  assert(x.sent[0].startsWith("🚨 BTC turun 5,6% dalam 1 jam"), x.sent[0]);
  // 2 jam kemudian masih dalam cooldown 6 jam
  await runMarketAlerts({ ...x.d, now: new Date(MON_10_WIB.getTime() + 2 * 3600_000) }, [], []);
  assertEquals(x.sent.length, 1);
  // lewat cooldown → boleh lagi
  await runMarketAlerts({ ...x.d, now: new Date(MON_10_WIB.getTime() + 6 * 3600_000) }, [], []);
  assertEquals(x.sent.length, 2);
  // turun kecil tidak memicu alert
  const st2 = new Settings();
  const y = deps(st2, MON_10_WIB, { open: 100, high: 100, low: 97, close: 97 });
  await runMarketAlerts(y.d, [], []);
  assertEquals(y.sent.length, 0);
  // ambang dibaca dari settings.market_alert
  st2.settings.market_alert = { btc_drop_1h: -0.02, cooldown_h: 6 };
  await runMarketAlerts(y.d, [], []);
  assertEquals(y.sent.length, 1);
});

Deno.test("arb alert only for open or held", async () => {
  const st = new Settings();
  // ARB sementara 7% sampai 31 Des 2026: 9.000 → 8.370, dibulatkan ke fraksi Rp25 → 8.375
  const days: Record<string, IdxDay> = {
    BBCA: { prevClose: 9000, low: 8375 }, // rekomendasi terbuka
    GOTO: { prevClose: 100, low: 93 }, // dipegang user
    TLKM: { prevClose: 3000, low: 2790 }, // rekomendasi sudah selesai → tidak dicek
    ASII: { prevClose: 5000, low: 4700 }, // posisi simulasi saja → tidak dicek
    BMRI: { prevClose: 6000, low: 5800 }, // turun tapi belum ARB
  };
  const x = deps(st, MON_10_WIB, null, days);
  const recs = [rec("BBCA", "aktif"), rec("TLKM", "sl"), rec("BMRI", "menunggu"), rec("BTC", "aktif", "CRYPTO")];
  const positions = [pos("GOTO"), pos("ASII", "sim")];
  await runMarketAlerts(x.d, recs, positions);
  const arb = x.sent.filter((t) => t.includes("ARB"));
  assertEquals(arb.length, 2, arb.join("\n"));
  assert(arb.some((t) => t.includes("<b>BBCA</b>") && t.includes("Rp8.375")), arb.join("\n"));
  assert(arb.some((t) => t.includes("<b>GOTO</b>") && t.includes("kamu memegang")), arb.join("\n"));
  assertEquals(x.asked.filter((a) => a.startsWith("IDXDAY")).sort(), ["IDXDAY:BBCA", "IDXDAY:BMRI", "IDXDAY:GOTO"]);
  // sekali per hari per saham
  await runMarketAlerts({ ...x.d, now: new Date(MON_10_WIB.getTime() + 5 * 60_000) }, recs, positions);
  assertEquals(x.sent.filter((t) => t.includes("ARB")).length, 2);
  // pasar tutup → tidak dicek
  const y = deps(new Settings(), new Date("2026-12-05T03:00:00Z"), null, days);
  await runMarketAlerts(y.d, recs, positions);
  assertEquals(y.asked.filter((a) => a.startsWith("IDXDAY")), []);
});
