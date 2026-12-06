// Edge Function `monitor`: dipanggil pg_cron tiap menit.
// Siklus rekomendasi, alert harga (Telegram), posisi simulasi, posisi user, cek laporan pagi, heartbeat.
import type { Db, Position, Rec } from "../_shared/db.ts";
import { type Bar, type LifeEvent, type RecState, type Status, step } from "../_shared/lifecycle.ts";
import { isOpen, type Market, wibDate, wibHour, wibMidnight } from "../_shared/markethours.ts";
import { applyMicinCap, MAX_TOTAL_RISK_PCT, openRiskIdr, sizePosition } from "../_shared/sizing.ts";
import { esc, fmtNum, fmtPrice } from "../_shared/telegram.ts";
import { type IdxDay, runMarketAlerts } from "./market_alert.ts";
import { runScheduler } from "./scheduler.ts";

export interface MonitorDeps {
  db: Db;
  now: Date;
  send(text: string): Promise<void>;
  fetchBar(symbol: string, market: Market, since: Date): Promise<Bar | null>;
  // Alert darurat pasar (BTC jatuh, ARB) hanya jalan bila sumber harian IDX tersedia.
  fetchIdxDay?(symbol: string): Promise<IdxDay | null>;
  // Backlog #3: pemicu penjelasan AI (workflow GitHub `cek`, mode `alert_explain`) untuk SL/TP/darurat.
  dispatchExplain?(symbol: string, market: string, eventKind: string): Promise<void>;
  // Penjadwal cadangan berbasis pg_cron: memicu workflow GitHub lewat workflow_dispatch.
  dispatchWorkflow?(workflow: string, inputs?: Record<string, string>): Promise<void>;
}

const MARKET_NAME: Record<Market, string> = { IDX: "Saham Indo", US: "Saham US", CRYPTO: "Crypto" };
const FINAL_SIM = new Set(["tp2", "trailing", "sl", "kedaluwarsa"]);
const NEVER = "9999-12-31T00:00:00Z";
const ERROR_ALERT_MS = 3600_000;

// Kursor = candle terakhir yang sudah dinilai (sumber 1 menit bisa tertunda ±15 menit).
// Candle yang belum selesai dibaca ulang pada panggilan berikutnya.
function cursorAfter(bar: Bar, now: Date): string {
  if (bar.last_t == null) return now.toISOString();
  const next = bar.last_t + 60_000;
  return new Date(next <= now.getTime() ? next : bar.last_t).toISOString();
}

function describe(rec: Rec, ev: LifeEvent, entry: number | null | undefined, tp1Hit = false): string {
  const p = (x: number) => fmtPrice(x, rec.quote_ccy);
  const s = `<b>${esc(rec.symbol)}</b> (${MARKET_NAME[rec.market]})`;
  const move = entry && entry > 0 ? ` (${((ev.price / entry - 1) * 100) >= 0 ? "+" : ""}${fmtNum((ev.price / entry - 1) * 100, 2)}% dari masuk ${p(entry)})` : "";
  switch (ev.kind) {
    case "aktif":
      return `🟢 ${s} masuk zona beli di ${p(ev.price)}. TP1 ${p(rec.tp1)} · TP2 ${p(rec.tp2)} · SL ${p(rec.sl)}`;
    case "tp1":
      return `🎯 ${s} kena TP1 di ${p(ev.price)}${move}: alasan — target profit pertama tercapai, ambil sebagian & geser SL ke modal${
        entry ? ` (${p(entry)})` : ""}. TP2 ${p(rec.tp2)}`;
    case "tp2":
      return `🏁 ${s} kena TP2 di ${p(ev.price)}${move}: alasan — target profit maksimal tercapai. Selesai.`;
    case "trailing":
      return `🔒 ${s} kena trailing stop di ${p(ev.price)}${move}: alasan — pengaman profit tersentuh setelah harga berbalik dari puncak.`;
    case "sl": {
      const why = tp1Hit ? "SL titik impas tersentuh setelah TP1" : "batas risiko aturan tersentuh";
      return `🛑 ${s} kena SL di ${p(ev.price)}${move}: alasan — ${why}.`;
    }
    case "kedaluwarsa":
      if (rec.force_exit_reason === "delist") {
        return `🚨 ${s} ditutup (kedaluwarsa): koin delist dari semua aplikasimu, harga terakhir ${p(ev.price)}.`;
      }
      return `⌛ ${s} kedaluwarsa${move}: tenggat waktu rekomendasi habis (${String(rec.expires_at).slice(0, 10)}), harga ${p(ev.price)}.`;
    case "tidak_terisi":
      if (rec.force_exit_reason === "delist") return `⌛ ${s} dibatalkan (tidak terisi): koin delist dari semua aplikasimu.`;
      return `⌛ ${s} tidak terisi: harga tidak menyentuh zona masuk sampai tenggat waktu.`;
  }
}

function recState(rec: Rec): RecState {
  return {
    status: rec.status, entry_low: rec.entry_low, entry_high: rec.entry_high, sl: rec.sl, tp1: rec.tp1,
    tp2: rec.tp2, atr: rec.atr, trail_mult: rec.trail_mult, high_since: rec.high_since,
    stop_current: rec.stop_current, expires_at: rec.expires_at, entry_price: rec.fill_price ?? null,
    fill_price: rec.fill_price, filled_at: rec.filled_at, last_price: rec.last_price,
    force_exit_reason: rec.force_exit_reason ?? null,
  };
}

const EXPLAIN_KINDS = new Set(["sl", "tp1", "tp2", "trailing"]);
const EXPLAIN_COOLDOWN_MS = 30 * 60_000;

async function maybeExplain(d: MonitorDeps, symbol: string, market: string, kind: string): Promise<void> {
  if (!d.dispatchExplain) return;
  try {
    const raw = (await d.db.getSetting("explain_cooldown")) as Record<string, string> | null;
    const map = raw && typeof raw === "object" ? { ...raw } : {};
    const key = `${market}:${symbol}:${kind}`;
    const last = map[key] ? new Date(map[key]).getTime() : 0;
    if (d.now.getTime() - last < EXPLAIN_COOLDOWN_MS) return;
    await d.dispatchExplain(symbol, market, kind);
    map[key] = d.now.toISOString();
    await d.db.setSetting("explain_cooldown", map);
  } catch (e) {
    console.warn("dispatchExplain gagal", symbol, (e as Error).message);
  }
}

export async function runMonitor(d: MonitorDeps): Promise<{ errors: string[] }> {
  const { db, now } = d;
  const nowIso = now.toISOString();
  await db.setSetting("monitor_heartbeat", nowIso);
  const errors: string[] = [];

  const recs = await db.openRecs();
  const positions = await db.openPositions();
  const userPos = positions.filter((p) => p.source === "user");
  const simPos = positions.filter((p) => p.source === "sim");
  const silenced = new Set(userPos.map((p) => p.rec_id).filter(Boolean));

  const bars = new Map<string, Promise<Bar | null>>();
  const getBar = (market: Market, symbol: string, since: Date) => {
    const key = `${market}:${symbol}:${Math.floor(since.getTime() / 60_000)}`;
    if (!bars.has(key)) bars.set(key, d.fetchBar(symbol, market, since));
    return bars.get(key)!;
  };
  const trySend = async (msg: string) => {
    try {
      await d.send(msg);
    } catch (e) {
      errors.push(`telegram: ${(e as Error).message}`);
      console.error("kirim Telegram gagal", e);
    }
  };
  const safeBar = async (market: Market, symbol: string, since: Date): Promise<Bar | null> => {
    try {
      return await getBar(market, symbol, since);
    } catch (e) {
      errors.push(`${market}:${symbol}: ${(e as Error).message}`);
      console.warn("harga gagal", market, symbol, (e as Error).message);
      return null;
    }
  };

  // ---------- rekomendasi + posisi simulasi ----------
  for (const rec of recs) {
    try {
      const open = isOpen(rec.market, now);
      const bar = open ? await safeBar(rec.market, rec.symbol, new Date(rec.last_checked_at ?? rec.created_at)) : null;
      const res = step(recState(rec), bar, now);
      const ns = res.rec;
      const patch: Partial<Rec> = {
        status: ns.status, high_since: ns.high_since, stop_current: ns.stop_current, fill_price: ns.fill_price ?? null,
        filled_at: ns.filled_at ?? null,
      };
      if (ns.status !== rec.status) patch.status_at = nowIso;
      if (bar) Object.assign(patch, { last_checked_at: cursorAfter(bar, now), last_price: bar.close, last_price_at: nowIso });
      const wasTp1 = rec.status === "tp1";
      await db.updateRec(rec.id, patch);
      Object.assign(rec, patch);

      for (const ev of res.events) {
        const msg = describe(rec, ev, ns.entry_price, wasTp1);
        await db.insertEvent({ rec_id: rec.id, kind: ev.kind, price: ev.price, at: nowIso, message: msg });
        await simOnEvent(db, rec, ev, simPos, nowIso);
        // Posisi nyata tetap dikabari saat tenggat rekomendasi habis (`kedaluwarsa`), walau alert harga SL/TP diambil alih oleh blok posisi user.
        if (!silenced.has(rec.id) || ev.kind === "kedaluwarsa") {
          await trySend(msg);
          if (EXPLAIN_KINDS.has(ev.kind)) await maybeExplain(d, rec.symbol, rec.market, ev.kind);
        }
      }
      if (bar) {
        for (const p of simPos.filter((x) => x.rec_id === rec.id && x.status !== "ditutup")) {
          await db.updatePosition(p.id, { last_price: bar.close, last_price_at: nowIso, last_checked_at: cursorAfter(bar, now) });
        }
      }
    } catch (e) {
      errors.push(`${rec.market}:${rec.symbol}: ${(e as Error).message}`);
      console.error("rekomendasi gagal diproses", rec.symbol, e);
    }
  }

  // ---------- posisi user (alert saja; qty_open tidak pernah diubah) ----------
  const known = new Map(recs.map((r) => [r.id, r]));
  const missing = [...new Set(userPos.map((p) => p.rec_id).filter((id): id is string => !!id && !known.has(id)))];
  for (const r of await db.recsByIds(missing)) known.set(r.id, r);
  for (const pos of userPos) {
    const rec = pos.rec_id ? known.get(pos.rec_id) : undefined;
    try {
      const open = isOpen(pos.market, now);
      const bar = open
        ? await safeBar(pos.market, pos.symbol, new Date(pos.last_checked_at ?? rec?.last_checked_at ?? pos.opened_at))
        : null;
      if (!rec) {
        // Posisi manual tanpa rekomendasi: tetap perbarui harga terakhir & pantau SL/TP manual bila ada.
        const patch: Partial<Position> = {};
        if (bar) {
          Object.assign(patch, { last_price: bar.close, last_price_at: nowIso, last_checked_at: cursorAfter(bar, now) });
        }
        const hasManualLevels = pos.stop_current != null || pos.tp1_target != null;
        if (hasManualLevels && pos.alert_status !== "sl" && pos.alert_status !== "tp2" && pos.alert_status !== "trailing") {
          const slVal = pos.stop_current ?? 0;
          const tp1Val = pos.tp1_target ?? Number.MAX_SAFE_INTEGER;
          const tp2Val = pos.tp2_target ?? (pos.tp1_target ? pos.tp1_target * 1.1 : Number.MAX_SAFE_INTEGER);
          const syntheticRec: Rec = {
            id: pos.id, market: pos.market, symbol: pos.symbol, tier: (pos.tier ?? "L1"), style: "swing",
            quote_ccy: pos.quote_ccy, fx_at_entry: pos.fx_at_entry, entry_low: pos.entry_price,
            entry_high: pos.entry_price, sl: slVal, tp1: tp1Val, tp2: tp2Val, rr: 2,
            atr: Math.max(pos.entry_price * 0.02, Math.abs(pos.entry_price - slVal) / 1.5),
            trail_mult: 1.5, conviction: 7, status: (pos.alert_status ?? (pos.tp1_hit ? "tp1" : "aktif")) as Status,
            expires_at: NEVER, high_since: pos.high_since ?? pos.entry_price, stop_current: slVal,
            last_checked_at: pos.last_checked_at ?? null, created_at: pos.opened_at,
            entry_price: pos.entry_price, fill_price: pos.entry_price, filled_at: pos.opened_at,
            last_price: pos.last_price,
          };
          const res = step(recState(syntheticRec), bar, now);
          patch.alert_status = res.rec.status;
          patch.high_since = res.rec.high_since;
          if (pos.stop_current != null) patch.stop_current = res.rec.stop_current;
          if (res.events.some((e) => e.kind === "tp1")) patch.tp1_hit = true;
          await db.updatePosition(pos.id, patch);
          for (const ev of res.events) {
            const msg = `📍 Posisimu (beli ${fmtPrice(pos.entry_price, pos.quote_ccy)}): ${describe(syntheticRec, ev, pos.entry_price, !!pos.tp1_hit)}`;
            await db.insertEvent({ position_id: pos.id, kind: ev.kind, price: ev.price, at: nowIso, message: msg });
            await trySend(msg);
            if (EXPLAIN_KINDS.has(ev.kind)) await maybeExplain(d, pos.symbol, pos.market, ev.kind);
          }
        } else if (Object.keys(patch).length) {
          await db.updatePosition(pos.id, patch);
        }
        continue;
      }
      const state: RecState = {
        ...recState(rec),
        expires_at: NEVER, // posisi nyata tidak kedaluwarsa: alert mengikuti posisi sampai dijual
        force_exit_reason: null, // delist menutup rekomendasi, bukan pemantauan koin yang masih kamu pegang
        status: (pos.alert_status ?? (pos.tp1_hit ? "tp1" : "aktif")) as Status,
        entry_price: pos.entry_price,
        stop_current: pos.stop_current ?? rec.sl,
        high_since: pos.high_since ?? pos.entry_price,
        last_price: pos.last_price,
      };
      const res = step(state, bar, now);
      const patch: Partial<Position> = {
        alert_status: res.rec.status, stop_current: res.rec.stop_current, high_since: res.rec.high_since,
      };
      if (res.events.some((e) => e.kind === "tp1")) patch.tp1_hit = true;
      if (bar) Object.assign(patch, { last_price: bar.close, last_price_at: nowIso, last_checked_at: cursorAfter(bar, now) });
      await db.updatePosition(pos.id, patch);
      for (const ev of res.events) {
        const msg = `📍 Posisimu (beli ${fmtPrice(pos.entry_price, rec.quote_ccy)}): ${describe(rec, ev, pos.entry_price, !!pos.tp1_hit)}`;
        await db.insertEvent({ position_id: pos.id, rec_id: rec.id, kind: ev.kind, price: ev.price, at: nowIso, message: msg });
        await trySend(msg);
        if (EXPLAIN_KINDS.has(ev.kind)) await maybeExplain(d, pos.symbol, pos.market, ev.kind);
      }
    } catch (e) {
      errors.push(`posisi ${pos.symbol}: ${(e as Error).message}`);
      console.error("posisi user gagal diproses", pos.symbol, e);
    }
  }

  // ---------- alert darurat pasar ----------
  if (d.fetchIdxDay) {
    const fetchIdxDay = d.fetchIdxDay;
    try {
      const sendMarketAlert = async (msg: string) => {
        await trySend(msg);
        if (msg.startsWith("🚨 BTC turun")) await maybeExplain(d, "BTC", "CRYPTO", "btc_drop");
        const arb = /ARB:\s*<b>([A-Z0-9._-]+)<\/b>/.exec(msg);
        if (arb) await maybeExplain(d, arb[1], "IDX", "arb");
      };
      errors.push(...await runMarketAlerts({ db, now, send: sendMarketAlert, fetchBar: (s, m, since) => d.fetchBar(s, m, since),
        fetchIdxDay }, recs, positions));
    } catch (e) {
      errors.push(`alert darurat pasar: ${(e as Error).message}`);
    }
  }

  // ---------- penjadwal cadangan workflow GitHub (berbasis pg_cron tiap menit) ----------
  if (d.dispatchWorkflow) {
    try {
      errors.push(...await runScheduler({ db, now, dispatchWorkflow: d.dispatchWorkflow }));
    } catch (e) {
      errors.push(`penjadwal workflow: ${(e as Error).message}`);
    }
  }

  // ---------- laporan pagi hilang (sekali per hari, mulai 08.00 WIB) ----------
  if (wibHour(now) >= 8) {
    const today = wibDate(now);
    if ((await db.getSetting("last_missing_morning_alert")) !== today) {
      if (!(await db.morningOkSince(wibMidnight(now)))) {
        await trySend("⚠️ Laporan pagi belum terkirim hari ini. Cek GitHub Actions workflow morning (lihat runbook).");
        await db.setSetting("last_missing_morning_alert", today);
      }
    }
  }

  // ---------- job terjadwal basi (cek tiap 10 menit) ----------
  if (now.getUTCMinutes() % 10 === 0) {
    try {
      await checkStaleJobs(db, now, trySend);
    } catch (e) {
      errors.push(`cek job basi: ${(e as Error).message}`);
    }
  }

  // ---------- kegagalan tidak boleh diam (maks. sekali per jam) ----------
  if (errors.length) {
    try {
      const last = await db.getSetting("last_monitor_partial_alert");
      if (!last || now.getTime() - new Date(String(last)).getTime() >= ERROR_ALERT_MS) {
        const list = errors.slice(0, 5).map((e) => `• ${esc(e.slice(0, 150))}`).join("\n");
        const more = errors.length > 5 ? `\n… dan ${errors.length - 5} lainnya` : "";
        await d.send(`⚠️ Monitor: ${errors.length} harga/aksi gagal diambil atau diproses:\n${list}${more}`);
        await db.setSetting("last_monitor_partial_alert", nowIso);
      }
    } catch (e) {
      console.error("notifikasi kegagalan monitor gagal", e);
    }
  }
  return { errors };
}

const HOUR = 3600_000;
const STALE_REALERT = 6 * HOUR;

// Jadwal terakhir (UTC) yang batas waktunya (+1 jam) sudah lewat: 20.00 WIB (13.00 UTC) dan 00.00 WIB (17.00 UTC).
function lastEveningDue(now: Date): Date | null {
  let best: Date | null = null;
  for (let d = 0; d <= 3; d++) {
    const day = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() - d));
    const slots = [new Date(day.getTime() + 13 * HOUR), new Date(day.getTime() + 17 * HOUR)];
    for (const s of slots) {
      if (s.getTime() + HOUR <= now.getTime() && (!best || s > best)) best = s;
    }
  }
  return best;
}

// Minggu 20.00 WIB (13.00 UTC) terakhir yang sudah lewat.
function lastWeeklyDue(now: Date): Date {
  const day = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  let s = new Date(day.getTime() - day.getUTCDay() * 24 * HOUR + 13 * HOUR);
  if (s > now) s = new Date(s.getTime() - 7 * 24 * HOUR);
  return s;
}

// Peringatan job basi. Hanya untuk job yang pernah jalan (job yang belum dipasang tidak dianggap basi).
async function checkStaleJobs(db: Db, now: Date, send: (t: string) => Promise<void>): Promise<void> {
  const checks: { job: string; due: Date | null; text: string }[] = [
    { job: "intel", due: new Date(now.getTime() - 2 * HOUR), text: "tidak ada run berhasil dalam 2 jam" },
    { job: "onchain", due: new Date(now.getTime() - HOUR), text: "tidak ada run berhasil dalam 1 jam" },
    { job: "listing", due: new Date(now.getTime() - HOUR), text: "tidak ada run berhasil dalam 1 jam" },
    { job: "evening", due: lastEveningDue(now), text: "ringkasan sore/malam terakhir tidak jalan" },
    { job: "weekly", due: (() => { const w = lastWeeklyDue(now); return new Date(w.getTime() - 20 * HOUR); })(),
      text: "laporan mingguan belum jalan sejak Minggu" },
  ];
  // weekly: run ok harus ada sejak Minggu 00.00 WIB (Sabtu 17.00 UTC), dicek setelah Minggu 20.00 WIB.
  const alerts = ((await db.getSetting("stale_job_alert")) ?? {}) as Record<string, string>;
  let changed = false;
  for (const c of checks) {
    if (!c.due) continue;
    const { ever, lastOk } = await db.lastOkRun(c.job);
    if (!ever || (lastOk && lastOk >= c.due)) continue;
    const last = alerts[c.job] ? new Date(alerts[c.job]).getTime() : 0;
    if (now.getTime() - last < STALE_REALERT) continue;
    await send(`⚠️ Job <b>${c.job}</b> basi: ${c.text}. Cek GitHub Actions workflow ${c.job} (lihat runbook).`);
    alerts[c.job] = now.toISOString();
    changed = true;
  }
  if (changed) await db.setSetting("stale_job_alert", alerts);
}

async function simOnEvent(db: Db, rec: Rec, ev: LifeEvent, simPos: Position[], nowIso: string): Promise<void> {
  const fx = rec.fx_at_entry ?? 1;
  let pos = simPos.find((p) => p.rec_id === rec.id && p.status !== "ditutup");
  if (ev.kind === "aktif") {
    if (pos || ev.price <= rec.sl) return;
    const equity = await db.simEquity();
    let s = sizePosition(equity, rec.market, rec.tier, rec.conviction, ev.price, rec.sl, fx);
    if (rec.tier === "MICIN") s = applyMicinCap([s], ["MICIN"], equity, await db.micinExposure("sim"))[0];
    const openRisk = openRiskIdr(simPos.filter((p) => p.status !== "ditutup"));
    if (openRisk + s.risk_pct * equity > MAX_TOTAL_RISK_PCT * equity + 1e-6) return;
    if (s.units <= 0) return;
    const row: Partial<Position> = {
      source: "sim", rec_id: rec.id, symbol: rec.symbol, market: rec.market, tier: rec.tier, qty: s.units,
      qty_open: s.units, entry_price: ev.price, quote_ccy: rec.quote_ccy, fx_at_entry: fx, status: "aktif",
      stop_current: rec.sl, high_since: ev.price, tp1_hit: false, realized_pnl: 0, last_price: ev.price,
      opened_at: nowIso,
    };
    const id = await db.insertPosition(row);
    simPos.push({ id, ...row } as Position);
    return;
  }
  if (!pos) return;
  if (ev.kind === "tp1") {
    const half = rec.market === "IDX" ? Math.floor(pos.qty_open / 200) * 100 : pos.qty_open / 2;
    const patch: Partial<Position> = {
      status: "tp1", tp1_hit: true, qty_open: pos.qty_open - half,
      realized_pnl: pos.realized_pnl + half * (ev.price - pos.entry_price) * fx,
    };
    await db.updatePosition(pos.id, patch);
    pos = Object.assign(pos, patch);
  } else if (FINAL_SIM.has(ev.kind)) {
    const patch: Partial<Position> = {
      status: "ditutup", closed_at: nowIso, qty_open: 0, last_price: ev.price,
      realized_pnl: pos.realized_pnl + pos.qty_open * (ev.price - pos.entry_price) * fx,
    };
    await db.updatePosition(pos.id, patch);
    Object.assign(pos, patch);
  }
}

// ---------- handler HTTP ----------
if (import.meta.main) {
  Deno.serve(async (req) => {
    const secret = Deno.env.get("MONITOR_SECRET");
    if (!secret || req.headers.get("Authorization") !== `Bearer ${secret}`) {
      return new Response("unauthorized", { status: 401 });
    }
    const { createSupabaseDb } = await import("../_shared/db.ts");
    const { fetchBar, fetchIdxDay } = await import("../_shared/prices.ts");
    const { sendTelegram } = await import("../_shared/telegram.ts");
    const db = await createSupabaseDb();
    const now = new Date();
    const dispatchWorkflow = async (workflow: string, inputs?: Record<string, string>): Promise<void> => {
      const repo = Deno.env.get("GITHUB_REPO");
      const token = Deno.env.get("GITHUB_TOKEN");
      if (!repo || !token) return;
      const body: Record<string, unknown> = { ref: Deno.env.get("GITHUB_REF") ?? "main" };
      if (inputs && Object.keys(inputs).length) body.inputs = inputs;
      const r = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/${workflow}/dispatches`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "User-Agent": "tim-ai-hedge-monitor" },
        body: JSON.stringify(body),
      });
      await r.body?.cancel();
      if (r.status !== 204) throw new Error(`GitHub dispatch ${workflow} gagal: HTTP ${r.status}`);
    };
    const dispatchExplain = (symbol: string, market: string, kind: string) =>
      dispatchWorkflow("cek.yml", { symbol: `${symbol}|${kind}`, market, mode: "alert_explain" });
    try {
      const { errors } = await runMonitor({
        db, now, send: (t) => sendTelegram(t), fetchBar: (s, m, since) => fetchBar(s, m, since),
        fetchIdxDay: (s) => fetchIdxDay(s), dispatchExplain, dispatchWorkflow,
      });
      return Response.json({ ok: true, errors: errors.length });
    } catch (e) {
      const msg = (e as Error).message ?? String(e);
      console.error("monitor gagal", e);
      try {
        const last = await db.getSetting("last_monitor_error_alert");
        if (!last || now.getTime() - new Date(String(last)).getTime() > 3600_000) {
          await sendTelegram(`⚠️ Monitor harga error: ${esc(msg)}`);
          await db.setSetting("last_monitor_error_alert", now.toISOString());
        }
      } catch (e2) {
        console.error("notifikasi error monitor gagal", e2);
      }
      return Response.json({ ok: false }, { status: 500 });
    }
  });
}
