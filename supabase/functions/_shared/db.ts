// Akses database dari Edge Function (service key). Interface `Db` dipalsukan di tes.
import type { Status } from "./lifecycle.ts";
import type { Market, Tier } from "./sizing.ts";

export interface Rec {
  id: string;
  market: Market;
  symbol: string;
  tier: Tier;
  style: "harian" | "swing" | "investasi";
  quote_ccy: "IDR" | "USD";
  fx_at_entry: number;
  entry_low: number;
  entry_high: number;
  sl: number;
  tp1: number;
  tp2: number;
  rr: number;
  atr: number;
  trail_mult: number;
  conviction: number;
  status: Status;
  expires_at: string;
  high_since: number;
  stop_current: number;
  last_checked_at: string | null;
  created_at: string;
  entry_price?: number | null;
  fill_price: number | null;
  filled_at: string | null;
  last_price: number | null;
  last_price_at?: string | null;
  status_at?: string;
  force_exit_reason?: string | null;
  rule_version?: number; // versi aturan saat rekomendasi dibuat (Fase 4)
}

export interface Position {
  id: string;
  source: "sim" | "user";
  rec_id: string | null;
  symbol: string;
  market: Market;
  tier: Tier | null;
  qty: number;
  qty_open: number;
  entry_price: number;
  quote_ccy: "IDR" | "USD";
  fx_at_entry: number;
  status: "aktif" | "tp1" | "ditutup";
  stop_current: number | null;
  tp1_target?: number | null;
  tp2_target?: number | null;
  high_since: number | null;
  tp1_hit: boolean;
  alert_status: Status | null;
  realized_pnl: number;
  last_price: number | null;
  last_price_at?: string | null;
  exit_price?: number | null; // harga jual terakhir dari /jual (Fase 4)
  last_checked_at?: string | null;
  opened_at: string;
  closed_at?: string | null;
}

export interface Db {
  openRecs(): Promise<Rec[]>;
  openPositions(): Promise<Position[]>;
  recsByIds(ids: string[]): Promise<Rec[]>;
  updateRec(id: string, patch: Partial<Rec>): Promise<void>;
  insertPosition(row: Partial<Position>): Promise<string>;
  updatePosition(id: string, patch: Partial<Position>): Promise<void>;
  insertEvent(row: Record<string, unknown>): Promise<void>;
  getSetting(key: string): Promise<unknown>;
  setSetting(key: string, value: unknown): Promise<void>;
  morningOkSince(since: Date): Promise<boolean>;
  lastOkRun(job: string): Promise<{ ever: boolean; lastOk: Date | null }>;
  simEquity(): Promise<number>;
  micinExposure(source: "sim" | "user"): Promise<number>;
}

function positionValue(p: Position): number {
  return p.qty_open * (p.last_price ?? p.entry_price) * (p.fx_at_entry ?? 1);
}

export async function createSupabaseDb(): Promise<Db> {
  const { createClient } = await import("npm:@supabase/supabase-js@2");
  const url = Deno.env.get("SUPABASE_URL")!;
  const key = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? Deno.env.get("SB_SECRET_KEY")!;
  const sb = createClient(url, key, { auth: { persistSession: false } });
  // deno-lint-ignore no-explicit-any
  const ok = <T>(res: { data: T | null; error: any }): T => {
    if (res.error) throw new Error(res.error.message ?? String(res.error));
    return res.data as T;
  };
  const openPositions = async (source?: string) => {
    let q = sb.from("positions").select("*").neq("status", "ditutup");
    if (source) q = q.eq("source", source);
    return ok(await q) as Position[];
  };
  return {
    openRecs: async () => ok(await sb.from("recommendations").select("*").in("status", ["menunggu", "aktif", "tp1"])),
    openPositions: () => openPositions(),
    recsByIds: async (ids) => ids.length ? ok(await sb.from("recommendations").select("*").in("id", ids)) : [],
    updateRec: async (id, patch) => void ok(await sb.from("recommendations").update(patch).eq("id", id)),
    insertPosition: async (row) => (ok(await sb.from("positions").insert(row).select("id").single()) as { id: string }).id,
    updatePosition: async (id, patch) => void ok(await sb.from("positions").update(patch).eq("id", id)),
    insertEvent: async (row) => void ok(await sb.from("events").insert(row)),
    getSetting: async (key) => {
      const rows = ok(await sb.from("settings").select("value").eq("key", key)) as { value: unknown }[];
      return rows.length ? rows[0].value : null;
    },
    setSetting: async (key, value) => void ok(await sb.from("settings").upsert({ key, value })),
    morningOkSince: async (since) => {
      const rows = ok(await sb.from("runs").select("id").eq("job", "morning").eq("ok", true)
        .gte("started_at", since.toISOString()).limit(1)) as unknown[];
      return rows.length > 0;
    },
    lastOkRun: async (job) => {
      const okRows = ok(await sb.from("runs").select("started_at").eq("job", job).eq("ok", true)
        .order("started_at", { ascending: false }).limit(1)) as { started_at: string }[];
      if (okRows.length) return { ever: true, lastOk: new Date(okRows[0].started_at) };
      const any = ok(await sb.from("runs").select("id").eq("job", job).limit(1)) as unknown[];
      return { ever: any.length > 0, lastOk: null };
    },
    simEquity: async () => {
      const s = ok(await sb.from("settings").select("value").eq("key", "sim_capital")) as { value: unknown }[];
      const start = Number(s[0]?.value ?? 0);
      const all = ok(await sb.from("positions").select("realized_pnl").eq("source", "sim")) as { realized_pnl: number }[];
      let total = start + all.reduce((a, r) => a + Number(r.realized_pnl ?? 0), 0);
      for (const p of await openPositions("sim")) {
        total += p.qty_open * ((p.last_price ?? p.entry_price) - p.entry_price) * (p.fx_at_entry ?? 1);
      }
      return total;
    },
    micinExposure: async (source) =>
      (await openPositions(source)).filter((p) => p.tier === "MICIN").reduce((a, p) => a + positionValue(p), 0),
  };
}
