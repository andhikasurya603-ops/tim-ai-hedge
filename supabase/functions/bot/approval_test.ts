import { assertEquals } from "jsr:@std/assert@1";
import { type BotDb, handleUpdate } from "./index.ts";

const ID = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b";
const DAY = 86_400_000;

// Meniru fungsi Postgres decide_proposal: hanya status 'menunggu' berumur ≤ 7 hari yang diproses, sekali saja.
class FakeDb {
  proposals: Record<string, { status: string; created: number }> = {};
  versions = 1;
  calls = 0;
  now = Date.parse("2026-12-06T12:00:00Z");
  decideProposal(id: string, ok: boolean): Promise<string> {
    this.calls++;
    const p = this.proposals[id];
    if (!p || p.status !== "menunggu" || this.now - p.created > 7 * DAY) return Promise.resolve("sudah_diproses");
    p.status = ok ? "disetujui" : "ditolak";
    if (ok) this.versions++;
    return Promise.resolve(p.status);
  }
}

function mk(db = new FakeDb()) {
  const sent: string[] = [];
  const answered: [string, string][] = [];
  return {
    db, sent, answered,
    deps: {
      db: db as unknown as BotDb, chatId: "42",
      send: async (_c: string, t: string) => { sent.push(t); },
      dispatchCek: async () => {},
      usdIdr: async () => 16000,
      answerCallback: async (id: string, text: string) => { answered.push([id, text]); },
    },
  };
}

const press = (data: string, from = 42, qid = "q1") =>
  ({ callback_query: { id: qid, from: { id: from }, message: { chat: { id: 42 } }, data } });

Deno.test("tombol setuju dua kali hanya menerapkan sekali", async () => {
  const x = mk();
  x.db.proposals[ID] = { status: "menunggu", created: x.db.now - DAY };
  await handleUpdate(press(`rp:${ID}:ok`), x.deps);
  await handleUpdate(press(`rp:${ID}:ok`, 42, "q2"), x.deps);
  assertEquals(x.db.versions, 2);
  assertEquals(x.answered.map((a) => a[0]), ["q1", "q2"]); // selalu answerCallbackQuery
  assertEquals(x.sent.length, 2);
  assertEquals(x.sent[0].includes("disetujui"), true);
  assertEquals(x.sent[1], "Usulan ini sudah diproses atau kedaluwarsa.");
});

Deno.test("usulan kedaluwarsa ditolak", async () => {
  const x = mk();
  x.db.proposals[ID] = { status: "menunggu", created: x.db.now - 8 * DAY };
  await handleUpdate(press(`rp:${ID}:ok`), x.deps);
  assertEquals(x.db.versions, 1);
  assertEquals(x.sent, ["Usulan ini sudah diproses atau kedaluwarsa."]);
  assertEquals(x.answered.length, 1);
});

Deno.test("tombol tolak mengubah status tanpa versi baru", async () => {
  const x = mk();
  x.db.proposals[ID] = { status: "menunggu", created: x.db.now - DAY };
  await handleUpdate(press(`rp:${ID}:no`), x.deps);
  assertEquals([x.db.proposals[ID].status, x.db.versions], ["ditolak", 1]);
  assertEquals(x.sent[0].includes("ditolak"), true);
});

Deno.test("tombol dari pengguna lain atau data aneh tidak memproses apa pun", async () => {
  const x = mk();
  x.db.proposals[ID] = { status: "menunggu", created: x.db.now - DAY };
  await handleUpdate(press(`rp:${ID}:ok`, 999), x.deps);
  await handleUpdate(press("rp:bukan-uuid:ok"), x.deps);
  assertEquals([x.db.calls, x.db.versions, x.sent.length], [0, 1, 0]);
  assertEquals(x.answered.length, 2); // tetap dijawab supaya tombol tidak berputar terus
});

Deno.test("usulan yang dibuat dari aturan lama dibalas aturan sudah berubah", async () => {
  const x = mk();
  x.db.decideProposal = () => Promise.resolve("aturan_berubah");
  await handleUpdate(press(`rp:${ID}:ok`), x.deps);
  assertEquals(x.sent, ["Aturan sudah berubah sejak usulan ini dibuat, jadi usulan ini dibatalkan. Tunggu usulan baru dari Auditor."]);
});

Deno.test("tombol Setuju/Tolak dihapus dari pesan setelah diproses", async () => {
  const x = mk();
  const cleared: [string, number][] = [];
  (x.deps as Record<string, unknown>).clearMarkup = async (c: string, mid: number) => { cleared.push([c, mid]); };
  x.db.proposals[ID] = { status: "menunggu", created: x.db.now - DAY };
  await handleUpdate({ callback_query: { id: "q1", from: { id: 42 }, message: { chat: { id: 42 }, message_id: 777 }, data: `rp:${ID}:ok` } }, x.deps);
  assertEquals(cleared, [["42", 777]]);
});
