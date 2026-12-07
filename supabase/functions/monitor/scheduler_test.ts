import { assertEquals } from "jsr:@std/assert@1";
import type { Db } from "../_shared/db.ts";
import { runScheduler } from "./scheduler.ts";

class FakeDb {
  settings: Record<string, unknown> = {};
  runs: Record<string, Date | null> = {};
  morningOk = false;
  async getSetting(k: string) { return this.settings[k] ?? null; }
  async setSetting(k: string, v: unknown) { this.settings[k] = v; }
  async morningOkSince() { return this.morningOk; }
  async lastOkRun(job: string) {
    const d = this.runs[job] ?? null;
    return { ever: d !== null, lastOk: d };
  }
}

Deno.test("scheduler memicu listing/onchain/intel sesuai interval dan tidak dobel", async () => {
  const db = new FakeDb();
  const dispatched: [string, Record<string, string> | undefined][] = [];
  const t0 = new Date("2026-12-04T11:00:00Z"); // 18.00 WIB
  await runScheduler({
    db: db as unknown as Db,
    now: t0,
    dispatchWorkflow: async (wf, inputs) => { dispatched.push([wf, inputs]); },
  });
  assertEquals(dispatched.map((x) => x[0]), ["listing.yml", "onchain.yml", "intel.yml"]);

  // 5 menit kemudian: tidak ada yang dipicu ulang
  dispatched.length = 0;
  await runScheduler({
    db: db as unknown as Db,
    now: new Date(t0.getTime() + 5 * 60_000),
    dispatchWorkflow: async (wf, inputs) => { dispatched.push([wf, inputs]); },
  });
  assertEquals(dispatched, []);

  // 10 menit kemudian: hanya listing.yml
  await runScheduler({
    db: db as unknown as Db,
    now: new Date(t0.getTime() + 10 * 60_000),
    dispatchWorkflow: async (wf, inputs) => { dispatched.push([wf, inputs]); },
  });
  assertEquals(dispatched.map((x) => x[0]), ["listing.yml"]);

  // 15 menit kemudian: hanya onchain.yml
  dispatched.length = 0;
  await runScheduler({
    db: db as unknown as Db,
    now: new Date(t0.getTime() + 15 * 60_000),
    dispatchWorkflow: async (wf, inputs) => { dispatched.push([wf, inputs]); },
  });
  assertEquals(dispatched.map((x) => x[0]), ["onchain.yml"]);
});

Deno.test("scheduler tidak memicu ulang bila GitHub schedule baru saja sukses", async () => {
  const db = new FakeDb();
  const t0 = new Date("2026-12-04T11:00:00Z");
  db.runs["listing"] = new Date(t0.getTime() - 2 * 60_000);
  db.runs["onchain"] = new Date(t0.getTime() - 3 * 60_000);
  db.runs["intel"] = new Date(t0.getTime() - 5 * 60_000);
  db.runs["hunter"] = new Date(t0.getTime() - 5 * 60_000);
  const dispatched: string[] = [];
  await runScheduler({
    db: db as unknown as Db,
    now: t0,
    dispatchWorkflow: async (wf) => { dispatched.push(wf); },
  });
  assertEquals(dispatched, []);
});

Deno.test("scheduler memicu morning 06.30 WIB, malam 20.00, tengah malam 00.00, dan weekly Minggu 19.00", async () => {
  const db = new FakeDb();
  const dispatched: [string, Record<string, string> | undefined][] = [];
  const call = async (iso: string) => {
    dispatched.length = 0;
    const now = new Date(iso);
    // anggap interval jobs sudah segar supaya tes fokus ke jadwal harian/mingguan
    db.runs["listing"] = now;
    db.runs["onchain"] = now;
    db.runs["intel"] = now;
    db.runs["hunter"] = now;
    await runScheduler({
      db: db as unknown as Db,
      now,
      dispatchWorkflow: async (wf, inputs) => { dispatched.push([wf, inputs]); },
    });
  };

  // Jumat 00.01 WIB = Kamis 17.01 UTC
  await call("2026-12-03T17:01:00Z");
  assertEquals(dispatched, [["evening.yml", { mode: "tengah_malam" }]]);
  await call("2026-12-03T17:05:00Z");
  assertEquals(dispatched, []);

  // Jumat 06.31 WIB = Kamis 23.31 UTC
  await call("2026-12-03T23:31:00Z");
  assertEquals(dispatched, [["morning.yml", undefined]]);
  // Panggilan kedua di hari sama tidak dobel
  await call("2026-12-03T23:35:00Z");
  assertEquals(dispatched, []);

  // Jumat 15.16 WIB = Jumat 08.16 UTC -> scan tambahan sesi sore IDX
  await call("2026-12-04T08:16:00Z");
  assertEquals(dispatched, [["morning.yml", { session: "idx_sore" }]]);
  await call("2026-12-04T08:20:00Z");
  assertEquals(dispatched, []);

  // Jumat 20.01 WIB = Jumat 13.01 UTC
  await call("2026-12-04T13:01:00Z");
  assertEquals(dispatched, [["evening.yml", { mode: "malam" }]]);

  // Jumat 20.16 WIB = Jumat 13.16 UTC -> scan tambahan sesi malam US & Crypto
  await call("2026-12-04T13:16:00Z");
  assertEquals(dispatched, [["morning.yml", { session: "us_malam" }]]);
  await call("2026-12-04T13:20:00Z");
  assertEquals(dispatched, []);

  // Minggu 19.01 WIB = Minggu 12.01 UTC (2026-12-06 adalah Minggu)
  await call("2026-12-06T12:01:00Z");
  assertEquals(dispatched, [["weekly.yml", undefined]]);
});

Deno.test("scheduler memicu hunter.yml tiap 5 menit terus-menerus khusus saat jam bursa IDX buka", async () => {
  const db = new FakeDb();
  const dispatched: string[] = [];
  const t0 = new Date("2026-12-07T03:00:00Z"); // Senin 10.00 WIB (bursa buka)
  db.runs["listing"] = t0;
  db.runs["onchain"] = t0;
  db.runs["intel"] = t0;
  await runScheduler({
    db: db as unknown as Db,
    now: t0,
    dispatchWorkflow: async (wf) => { dispatched.push(wf); },
  });
  assertEquals(dispatched, ["hunter.yml"]);

  // 2 menit kemudian belum dipicu lagi
  dispatched.length = 0;
  const t2 = new Date(t0.getTime() + 2 * 60_000);
  db.runs["listing"] = t2;
  db.runs["onchain"] = t2;
  db.runs["intel"] = t2;
  await runScheduler({
    db: db as unknown as Db,
    now: t2,
    dispatchWorkflow: async (wf) => { dispatched.push(wf); },
  });
  assertEquals(dispatched, []);

  // 5 menit kemudian langsung dipicu lagi selama jam bursa IDX buka
  const t5 = new Date(t0.getTime() + 5 * 60_000);
  db.runs["listing"] = t5;
  db.runs["onchain"] = t5;
  db.runs["intel"] = t5;
  await runScheduler({
    db: db as unknown as Db,
    now: t5,
    dispatchWorkflow: async (wf) => { dispatched.push(wf); },
  });
  assertEquals(dispatched, ["hunter.yml"]);

  // Di luar jam bursa (Senin 21.00 WIB = 14.00 UTC): hunter.yml tidak dipicu
  dispatched.length = 0;
  const night = new Date("2026-12-07T14:00:00Z");
  db.runs["listing"] = night;
  db.runs["onchain"] = night;
  db.runs["intel"] = night;
  await runScheduler({
    db: db as unknown as Db,
    now: night,
    dispatchWorkflow: async (wf) => { dispatched.push(wf); },
  });
  assertEquals(dispatched, []);
});
