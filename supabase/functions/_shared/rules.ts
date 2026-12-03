// Aturan berversi (Fase 4): membaca tabel `rules` yang sama dengan hedge/rules.py.
// Level, SL, dan trail_mult tiap rekomendasi sudah dibekukan di barisnya saat dibuat, jadi monitor tidak
// menghitung ulang dengan aturan baru. Kalau butuh angka aturan, baca versi milik rekomendasi (`rule_version`).
import type { Tier } from "./sizing.ts";

type Style = "harian" | "swing" | "investasi";

export interface RulesRow {
  version: number;
  params: Record<string, Record<string, number>>;
}

export type FetchRules = (version: number | null) => Promise<RulesRow | null>;

export interface Rules {
  version: number;
  params: RulesRow["params"];
  slAtrMult(style: Style): number;
  minRr(tier: Tier): number;
}

const DEFAULTS: RulesRow["params"] = {
  SL_ATR_MULT: { harian: 1.0, swing: 1.5, investasi: 2.5 },
  MIN_RR: { default: 2.0, MICIN: 3.0 },
};

function build(row: RulesRow): Rules {
  const group = (g: string) => ({ ...DEFAULTS[g], ...(row.params[g] ?? {}) });
  return {
    version: row.version,
    params: row.params,
    slAtrMult: (style) => group("SL_ATR_MULT")[style],
    minRr: (tier) => (tier === "MICIN" ? group("MIN_RR").MICIN : group("MIN_RR").default),
  };
}

const CACHE = new Map<number | null, Rules>();

/** `version` null = versi terbaru. */
export async function loadRules(
  fetch: FetchRules, version: number | null = null, cache: Map<number | null, Rules> = CACHE,
): Promise<Rules> {
  const hit = cache.get(version);
  if (hit) return hit;
  const row = await fetch(version);
  if (!row) throw new Error(`Aturan versi ${version ?? "terbaru"} tidak ditemukan`);
  const r = build(row);
  cache.set(version, r);
  if (!cache.has(r.version)) cache.set(r.version, r);
  return r;
}

// deno-lint-ignore no-explicit-any
export function supabaseRulesFetcher(sb: any): FetchRules {
  return async (version) => {
    let q = sb.from("rules").select("version,params");
    q = version === null ? q.order("version", { ascending: false }).limit(1) : q.eq("version", version);
    const { data, error } = await q;
    if (error) throw new Error(`Gagal membaca rules: ${error.message}`);
    return (data?.[0] as RulesRow | undefined) ?? null;
  };
}
