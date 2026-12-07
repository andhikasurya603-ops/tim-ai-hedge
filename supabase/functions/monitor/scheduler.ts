// Penjadwal cadangan berbasis pg_cron Supabase (`monitor` jalan tiap menit).
// Memicu GitHub Actions via `workflow_dispatch` (langsung jalan dalam hitungan detik, tidak terpengaruh
// keterlambatan/drop `schedule:` GitHub di repo gratis/baru). Melewati pemicu bila run sukses baru saja terjadi.
import type { Db } from "../_shared/db.ts";
import { wibDate, wibMidnight } from "../_shared/markethours.ts";

export interface SchedulerDeps {
  db: Db;
  now: Date;
  dispatchWorkflow(workflow: string, inputs?: Record<string, string>): Promise<void>;
}

const STATE_KEY = "cron_dispatched";
const MIN = 60_000;

const INTERVAL_JOBS: { key: string; job: string; workflow: string; everyMin: number }[] = [
  { key: "listing", job: "listing", workflow: "listing.yml", everyMin: 10 },
  { key: "onchain", job: "onchain", workflow: "onchain.yml", everyMin: 15 },
  { key: "intel", job: "intel", workflow: "intel.yml", everyMin: 30 },
];

export async function runScheduler(d: SchedulerDeps): Promise<string[]> {
  const { db, now } = d;
  const raw = await db.getSetting(STATE_KEY);
  const state: Record<string, string> = raw && typeof raw === "object" ? { ...(raw as Record<string, string>) } : {};
  const errors: string[] = [];
  let changed = false;

  const fire = async (key: string, stamp: string, workflow: string, inputs?: Record<string, string>) => {
    try {
      await d.dispatchWorkflow(workflow, inputs);
      state[key] = stamp;
      changed = true;
    } catch (e) {
      errors.push(`jadwal ${workflow}: ${(e as Error).message}`);
    }
  };

  // 1. Job berkala: listing (10m), onchain (15m), intel (30m)
  for (const j of INTERVAL_JOBS) {
    const gap = (j.everyMin - 0.5) * MIN;
    const lastSent = state[j.key] ? new Date(state[j.key]).getTime() : 0;
    if (now.getTime() - lastSent < gap) continue;
    const { lastOk } = await db.lastOkRun(j.job);
    if (lastOk && now.getTime() - lastOk.getTime() < gap) continue;
    await fire(j.key, now.toISOString(), j.workflow);
  }

  // 2. Job harian & mingguan (waktu WIB)
  const wib = new Date(now.getTime() + 7 * 3600_000);
  const today = wibDate(now);
  const dow = wib.getUTCDay(); // 0=Minggu .. 6=Sabtu
  const h = wib.getUTCHours();
  const m = wib.getUTCMinutes();

  // Laporan pagi: 06.30 WIB setiap hari
  if (h === 6 && m >= 30 && state.morning !== today) {
    if (!(await db.morningOkSince(wibMidnight(now)))) {
      await fire("morning", today, "morning.yml");
    } else {
      state.morning = today;
      changed = true;
    }
  }

  const ranSince = async (job: string, sinceMs: number): Promise<boolean> => {
    const { lastOk } = await db.lastOkRun(job);
    return !!lastOk && lastOk.getTime() >= sinceMs;
  };

  // Rangkuman tengah malam: 00.00 WIB setiap hari (makro dunia, US, crypto, IDX)
  if (h === 0 && state.evening_tengah_malam !== today) {
    if (await ranSince("evening", wibMidnight(now).getTime())) {
      state.evening_tengah_malam = today;
      changed = true;
    } else {
      await fire("evening_tengah_malam", today, "evening.yml", { mode: "tengah_malam" });
    }
  }

  // Briefing malam ringkas: 20.00 WIB setiap hari (agenda besok + status rekomendasi)
  if (h === 20 && state.evening_malam !== today) {
    if (await ranSince("evening", wibMidnight(now).getTime() + 19.5 * 3600_000)) {
      state.evening_malam = today;
      changed = true;
    } else {
      await fire("evening_malam", today, "evening.yml", { mode: "malam" });
    }
  }

  // Scan tambahan sesi sore IDX: 15.15 WIB Senin–Jumat
  if (dow >= 1 && dow <= 5 && h === 15 && m >= 15 && state.session_idx_sore !== today) {
    if (await ranSince("session_idx_sore", wibMidnight(now).getTime() + 15 * 3600_000)) {
      state.session_idx_sore = today;
      changed = true;
    } else {
      await fire("session_idx_sore", today, "morning.yml", { session: "idx_sore" });
    }
  }

  // Scan tambahan sesi malam US & Crypto: 20.15 WIB setiap hari
  if (h === 20 && m >= 15 && state.session_us_malam !== today) {
    if (await ranSince("session_us_malam", wibMidnight(now).getTime() + 20 * 3600_000)) {
      state.session_us_malam = today;
      changed = true;
    } else {
      await fire("session_us_malam", today, "morning.yml", { session: "us_malam" });
    }
  }

  // Rapor mingguan: 19.00 WIB Minggu
  if (dow === 0 && h === 19 && state.weekly !== today) {
    if (await ranSince("weekly", wibMidnight(now).getTime() + 18.5 * 3600_000)) {
      state.weekly = today;
      changed = true;
    } else {
      await fire("weekly", today, "weekly.yml");
    }
  }

  // IDX Momentum Hunter: terus-menerus tiap ~5 menit khusus selama jam bursa IDX buka (Senin-Jumat 08.55-16.20 WIB)
  const mins = h * 60 + m;
  if (dow >= 1 && dow <= 5 && mins >= 8 * 60 + 55 && mins <= 16 * 60 + 20) {
    const hunterGap = 4.5 * MIN;
    const lastHunterSent = state.hunter ? new Date(state.hunter).getTime() : 0;
    if (now.getTime() - lastHunterSent >= hunterGap && !(await ranSince("hunter", now.getTime() - hunterGap))) {
      await fire("hunter", now.toISOString(), "hunter.yml");
    }
  }

  if (changed) await db.setSetting(STATE_KEY, state);
  return errors;
}
